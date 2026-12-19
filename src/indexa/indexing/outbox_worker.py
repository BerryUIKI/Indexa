"""Lease-based outbox worker (ADR-008 worker protocol).

A batch is claimed inside one short SQLite write transaction, applied to Qdrant
outside that transaction, and marked applied in a second transaction. Replaying
an operation is idempotent because point IDs are deterministic. Repeated
failures back off exponentially and move to ``dead`` after ``max_attempts``.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from indexa.domain.scope import Scope
from indexa.indexing.embedding import Embedder
from indexa.indexing.vector_store import IndexedPoint, VectorStore, point_id
from indexa.storage.database import DatabaseSession


class OutboxWorkerError(RuntimeError):
    """An outbox row could not be applied."""


@dataclass(frozen=True, slots=True)
class WorkerReport:
    """What one claimed batch did."""

    claimed: int
    applied: int
    failed: int
    dead: int


def _now_ms() -> int:
    return int(datetime.now(UTC).timestamp() * 1000)


class OutboxWorker:
    """Apply due outbox rows for one Knowledge Base."""

    def __init__(
        self,
        session: DatabaseSession,
        store: VectorStore,
        embedder: Embedder,
        *,
        clock: Callable[[], int] | None = None,
        lease_ms: int = 60_000,
        max_attempts: int = 3,
        backoff_ms: int = 1_000,
        batch_size: int = 10,
        generation_id: str | None = None,
    ) -> None:
        if lease_ms <= 0 or max_attempts <= 0 or backoff_ms <= 0 or batch_size <= 0:
            raise OutboxWorkerError("worker parameters must be positive")
        self._session = session
        self._store = store
        self._embedder = embedder
        self._clock = clock or _now_ms
        self._lease_ms = lease_ms
        self._max_attempts = max_attempts
        self._backoff_ms = backoff_ms
        self._batch_size = batch_size
        self._generation_id = generation_id

    def recover(self, scope: Scope) -> int:
        """Return every leased row in scope to pending (single-process startup)."""
        with self._session.transaction():
            return self._session.outbox(scope).release_leases()

    def run_batch(self, scope: Scope, *, owner: str = "worker") -> WorkerReport:
        """Claim one due batch, apply it, and record the outcome of every row."""
        now = self._clock()
        with self._session.transaction():
            outbox = self._session.outbox(scope)
            outbox.release_expired(now)
            rows = outbox.pending(now, limit=self._batch_size, generation_id=self._generation_id)
            if rows:
                outbox.lease(
                    [int(row["id"]) for row in rows],
                    owner=owner,
                    lease_until=now + self._lease_ms,
                    now=now,
                )
        if not rows:
            return WorkerReport(claimed=0, applied=0, failed=0, dead=0)

        applied = failed = dead = 0
        for row in rows:
            try:
                self._apply(scope, row)
            except Exception:
                failed += 1
                attempts = int(row["attempts"]) + 1
                now_failed = self._clock()
                if attempts >= self._max_attempts:
                    state = "dead"
                    dead += 1
                    available_at = now_failed
                else:
                    state = "pending"
                    available_at = now_failed + self._backoff_ms * (2 ** (attempts - 1))
                with self._session.transaction():
                    self._session.outbox(scope).mark_failed(
                        int(row["id"]),
                        attempts=attempts,
                        state=state,
                        available_at=available_at,
                    )
            else:
                with self._session.transaction():
                    self._session.outbox(scope).mark_applied(
                        int(row["id"]), applied_at=self._clock()
                    )
                applied += 1
        return WorkerReport(claimed=len(rows), applied=applied, failed=failed, dead=dead)

    def _apply(self, scope: Scope, row: Any) -> None:
        op = row["op"]
        if op == "drop_collection":
            self._store.drop(scope)
            return
        if op == "delete":
            chunk_id = row["chunk_id"]
            self._store.delete(scope, [point_id(row["generation_id"], chunk_id)])
            return
        if op != "upsert":
            raise OutboxWorkerError(f"unknown outbox operation: {op!r}")

        generation_id = row["generation_id"]
        chunk_id = row["chunk_id"]
        generation = self._session.generations(scope).get(generation_id)
        if generation is None:
            raise OutboxWorkerError(f"unknown generation: {generation_id}")
        if self._embedder.identity != generation["embedding_model"]:
            raise OutboxWorkerError(
                "embedder identity does not match the generation: "
                f"{self._embedder.identity!r} != {generation['embedding_model']!r}"
            )
        if self._embedder.dimensions != int(generation["dimensions"]):
            raise OutboxWorkerError(
                "embedder dimensions do not match the generation: "
                f"{self._embedder.dimensions} != {generation['dimensions']}"
            )
        chunk = self._session.chunks(scope).get_indexed(chunk_id)
        if chunk is None:
            raise OutboxWorkerError(f"chunk row is missing: {chunk_id}")
        if chunk["generation_id"] != generation_id:
            raise OutboxWorkerError("chunk does not belong to the outbox generation")
        if chunk["text_hash"] != row["payload_hash"]:
            raise OutboxWorkerError("outbox payload hash does not match the chunk text hash")
        embedding = self._embedder.embed([chunk["text"]])[0]
        if len(embedding.dense) != int(generation["dimensions"]):
            raise OutboxWorkerError("embedder returned a vector of the wrong dimension")
        point = IndexedPoint(
            generation_id=generation_id,
            chunk_id=chunk_id,
            document_id=chunk["document_id"],
            payload_hash=chunk["text_hash"],
            dense=embedding.dense,
            sparse=embedding.sparse,
        )
        self._store.upsert(scope, [point])
