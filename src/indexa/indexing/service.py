"""Index generation building, generation switching, and reconciliation.

``IndexingService`` owns the write path that turns current Extractions into an
``IndexGeneration``:

1. chunk current extractions and insert ``chunks`` plus ``index_outbox`` rows in
   one transaction, so no Qdrant write can precede the SQLite commit (ADR-008 S1);
2. drain the outbox through :class:`OutboxWorker` with leases and backoff;
3. verify the generation's point set and atomically switch the active pointer.

Reconciliation compares the active generation's expected point IDs with Qdrant,
re-enqueues missing chunks, deletes orphans, and reports the counts. Queries go
through :meth:`IndexingService.search_active`, which resolves the active
generation itself so a non-active generation is never queried.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from indexa.domain.scope import Scope
from indexa.indexing.chunker import Chunker
from indexa.indexing.embedding import Embedder
from indexa.indexing.outbox_worker import OutboxWorker
from indexa.indexing.vector_store import SearchHit, VectorStore, point_id
from indexa.storage.database import DatabaseSession


class IndexingError(RuntimeError):
    """An index generation could not be built, verified, or activated."""


@dataclass(frozen=True, slots=True)
class CreatedGeneration:
    """The result of inserting a building generation's chunks and outbox rows."""

    generation_id: str
    chunks: int


@dataclass(frozen=True, slots=True)
class ReconciliationReport:
    """What reconciliation found and repaired for the active generation."""

    generation_id: str | None
    expected: int
    actual: int
    missing: int
    orphaned: int
    repaired: int


def _now_ms() -> int:
    return int(datetime.now(UTC).timestamp() * 1000)


class IndexingService:
    """Build, drain, activate, reconcile, and query index generations."""

    def __init__(
        self,
        session: DatabaseSession,
        store: VectorStore,
        embedder: Embedder,
        *,
        chunker: Chunker | None = None,
        clock: Callable[[], int] | None = None,
    ) -> None:
        self._session = session
        self._store = store
        self._embedder = embedder
        self._chunker = chunker or Chunker()
        self._clock = clock or _now_ms

    @property
    def embedder(self) -> Embedder:
        return self._embedder

    @property
    def chunker(self) -> Chunker:
        return self._chunker

    def create_generation(self, scope: Scope) -> CreatedGeneration:
        """Create a building generation, its chunks, and its upsert outbox rows."""
        now = self._clock()
        generation_id = str(uuid.uuid4())
        extractions = self._session.extractions(scope)
        chunks_repo = self._session.chunks(scope)
        outbox = self._session.outbox(scope)
        chunk_count = 0
        with self._session.transaction():
            self._session.generations(scope).create(
                generation_id=generation_id,
                embedding_model=self._embedder.identity,
                dimensions=self._embedder.dimensions,
                chunker_version=self._chunker.version,
                created_at=now,
            )
            for row in extractions.current_indexable():
                extraction = dict(row)
                for draft in self._chunker.chunk_extraction(generation_id, extraction):
                    chunks_repo.insert_chunk(
                        chunk_id=draft.chunk_id,
                        generation_id=generation_id,
                        extraction_id=draft.extraction_id,
                        char_start=draft.char_start,
                        char_end=draft.char_end,
                        text=draft.text,
                        text_hash=draft.text_hash,
                        page_start=draft.page_start,
                        page_end=draft.page_end,
                        section_path=draft.section_path,
                        created_at=now,
                    )
                    outbox.insert_upsert(
                        generation_id=generation_id,
                        chunk_id=draft.chunk_id,
                        payload_hash=draft.text_hash,
                        created_at=now,
                    )
                    chunk_count += 1
        return CreatedGeneration(generation_id=generation_id, chunks=chunk_count)

    def drain_generation(
        self,
        scope: Scope,
        generation_id: str,
        *,
        owner: str = "index-worker",
        max_batches: int | None = None,
        progress: Callable[[int, int], None] | None = None,
    ) -> int:
        """Apply outbox rows until the generation's outbox is empty.

        Returns the number of applied rows processed by this call. Raises
        :class:`IndexingError` if rows remain pending or dead-lettered after the
        drain. ``max_batches`` bounds one call for tests and cooperative workers;
        an unfinished drain can be resumed by calling it again.
        """
        worker = OutboxWorker(
            self._session,
            self._store,
            self._embedder,
            clock=self._clock,
            generation_id=generation_id,
        )
        worker.recover(scope)
        total_chunks = self._session.chunks(scope).count_for_generation(generation_id)
        applied_total = self._session.outbox(scope).counts(generation_id)["applied"]
        if progress is not None:
            progress(applied_total, total_chunks)
        batches = 0
        applied_now = 0
        while max_batches is None or batches < max_batches:
            report = worker.run_batch(scope, owner=owner)
            batches += 1
            applied_now += report.applied
            counts = self._session.outbox(scope).counts(generation_id)
            if progress is not None:
                progress(counts["applied"], total_chunks)
            if report.claimed == 0 or report.failed:
                break
        counts = self._session.outbox(scope).counts(generation_id)
        if counts["dead"]:
            raise IndexingError(f"{counts['dead']} outbox row(s) are dead-lettered")
        if counts["pending"] or counts["leased"]:
            if max_batches is not None and batches >= max_batches:
                return applied_now
            raise IndexingError(
                f"outbox still has {counts['pending']} pending and {counts['leased']} leased rows"
            )
        return applied_now

    def verify_and_activate(self, scope: Scope, generation_id: str) -> None:
        """Verify the generation's point set and atomically make it active."""
        generations = self._session.generations(scope)
        generation = generations.get(generation_id)
        if generation is None:
            raise IndexingError(f"unknown generation: {generation_id}")
        chunks = self._session.chunks(scope).for_generation(generation_id)
        expected = {point_id(generation_id, chunk["id"]): chunk for chunk in chunks}
        actual = {point.point_id: point for point in self._store.scroll(scope, generation_id)}
        if set(actual) != set(expected):
            raise IndexingError(
                "generation verification failed: "
                f"{len(expected)} expected point(s), {len(actual)} stored"
            )
        for pid, chunk in expected.items():
            if actual[pid].payload_hash != chunk["text_hash"]:
                raise IndexingError(
                    f"generation verification failed: payload mismatch for {chunk['id']}"
                )
        counts = self._session.outbox(scope).counts(generation_id)
        if counts["pending"] or counts["leased"] or counts["dead"]:
            raise IndexingError("generation has unfinished outbox rows")
        now = self._clock()
        with self._session.transaction():
            if not generations.activate(generation_id, activated_at=now):
                raise IndexingError(f"generation is not building: {generation_id}")

    def build_generation(self, scope: Scope) -> CreatedGeneration:
        """Create, drain, verify, and activate one generation."""
        created = self.create_generation(scope)
        self.drain_generation(scope, created.generation_id)
        self.verify_and_activate(scope, created.generation_id)
        return created

    def reconcile(self, scope: Scope) -> ReconciliationReport:
        """Compare SQLite's active generation with Qdrant and repair drift.

        Missing or payload-mismatched points are enqueued as upserts unless an
        upsert is already open; orphan points of the active generation (present
        in Qdrant with no chunk in SQLite) are removed immediately.
        """
        active = self._session.generations(scope).active()
        if active is None:
            return ReconciliationReport(
                generation_id=None, expected=0, actual=0, missing=0, orphaned=0, repaired=0
            )
        generation_id = active["id"]
        chunks = self._session.chunks(scope).for_generation(generation_id)
        expected = {point_id(generation_id, chunk["id"]): chunk for chunk in chunks}
        actual = {point.point_id: point for point in self._store.scroll(scope, generation_id)}
        orphan_ids = sorted(set(actual) - set(expected))
        missing_chunks = [
            chunk
            for pid, chunk in expected.items()
            if pid not in actual or actual[pid].payload_hash != chunk["text_hash"]
        ]
        now = self._clock()
        enqueued = 0
        with self._session.transaction():
            outbox = self._session.outbox(scope)
            for chunk in missing_chunks:
                if not outbox.has_open_upsert(generation_id, chunk["id"]):
                    outbox.insert_upsert(
                        generation_id=generation_id,
                        chunk_id=chunk["id"],
                        payload_hash=chunk["text_hash"],
                        created_at=now,
                    )
                    enqueued += 1
        if orphan_ids:
            self._store.delete(scope, orphan_ids)
        return ReconciliationReport(
            generation_id=generation_id,
            expected=len(chunks),
            actual=len(actual),
            missing=len(missing_chunks),
            orphaned=len(orphan_ids),
            repaired=enqueued + len(orphan_ids),
        )

    def retry_dead_letters(self, scope: Scope) -> int:
        """Return dead-letter outbox rows to pending."""
        with self._session.transaction():
            return self._session.outbox(scope).retry_dead(self._clock())

    def search_active(
        self,
        scope: Scope,
        dense: tuple[float, ...],
        sparse: tuple[tuple[int, float], ...],
        *,
        limit: int = 10,
    ) -> list[SearchHit]:
        """Search only the active generation of one Knowledge Base."""
        active = self._session.generations(scope).active()
        if active is None:
            return []
        return self._store.search(scope, active["id"], dense, sparse, limit=limit)

    def generation_payload(self, scope: Scope, generation_id: str) -> dict[str, object]:
        """A small JSON-friendly summary used by job results."""
        generation = self._session.generations(scope).get(generation_id)
        if generation is None:
            raise IndexingError(f"unknown generation: {generation_id}")
        return {
            "generation_id": generation["id"],
            "embedding_model": generation["embedding_model"],
            "dimensions": generation["dimensions"],
            "chunker_version": generation["chunker_version"],
            "state": generation["state"],
            "is_active": bool(generation["is_active"]),
        }
