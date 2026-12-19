"""In-process worker loop for jobs, outbox maintenance, and reconciliation.

ADR-008 and S6 make the core process the single owner of both SQLite and the
embedded Qdrant store. This loop:

1. runs once at startup: returns running jobs and leases left by a dead process
   to its queues and reconciles each active generation with Qdrant;
2. ticks while the API is up: claims one queued job per Knowledge Base, applies
   one maintenance batch of pending outbox rows for the active generation, and
   periodically reconciles active generations again.

The loop never activates a generation; index jobs do that only after verifying
their point set. A hard kill of this process is recoverable on the next start.
"""

from __future__ import annotations

import contextlib
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime

from indexa.domain.scope import Scope, TenantScope
from indexa.indexing.chunker import Chunker
from indexa.indexing.embedding import Embedder
from indexa.indexing.jobs import JobRunner
from indexa.indexing.outbox_worker import OutboxWorker
from indexa.indexing.service import IndexingService
from indexa.indexing.vector_store import VectorStore
from indexa.ingestion import BlobStore
from indexa.storage.database import Database, DatabaseSession

_TENANT_SCOPE = TenantScope.desktop()
_PAGE_SIZE = 200


def _now_ms() -> int:
    return int(datetime.now(UTC).timestamp() * 1000)


def _kb_ids(session: DatabaseSession) -> list[str]:
    repository = session.knowledge_bases(_TENANT_SCOPE)
    ids: list[str] = []
    offset = 0
    while True:
        rows = repository.list(limit=_PAGE_SIZE, offset=offset)
        if not rows:
            break
        ids.extend(str(row["id"]) for row in rows)
        offset += len(rows)
    return ids


class WorkerLoop:
    """Recover, run queued jobs, and repair the active index."""

    def __init__(
        self,
        database: Database,
        blobs: BlobStore,
        store: VectorStore,
        embedder: Embedder,
        *,
        chunker: Chunker | None = None,
        clock: Callable[[], int] | None = None,
        reconcile_interval_ms: int = 30_000,
        poll_interval_ms: int = 100,
    ) -> None:
        self._database = database
        self._blobs = blobs
        self._store = store
        self._embedder = embedder
        self._chunker = chunker or Chunker()
        self._clock = clock or _now_ms
        self._reconcile_interval_ms = reconcile_interval_ms
        self._poll_interval_seconds = max(0.01, poll_interval_ms / 1000.0)
        self._last_reconcile = 0.0

    def recover_startup(self) -> None:
        """Recover dead jobs/leases and reconcile every active generation."""
        with self._database.session() as session:
            now = self._clock()
            for kb_id in _kb_ids(session):
                scope = Scope.desktop(kb_id)
                session.jobs(scope).recover_running(now)
                session.outbox(scope).release_leases()
                if session.generations(scope).active() is not None:
                    try:
                        IndexingService(
                            session,
                            self._store,
                            self._embedder,
                            chunker=self._chunker,
                            clock=self._clock,
                        ).reconcile(scope)
                    except Exception:
                        continue
        self._last_reconcile = time.monotonic()

    def tick(self) -> bool:
        """Run one pass over every Knowledge Base. Returns whether work was done."""
        worked = False
        with self._database.session() as session:
            for kb_id in _kb_ids(session):
                scope = Scope.desktop(kb_id)
                runner = JobRunner(
                    session,
                    self._blobs,
                    self._store,
                    self._embedder,
                    chunker=self._chunker,
                    clock=self._clock,
                )
                if runner.run_next(scope) is not None:
                    worked = True
                active = session.generations(scope).active()
                if active is not None:
                    worker = OutboxWorker(
                        session,
                        self._store,
                        self._embedder,
                        clock=self._clock,
                        generation_id=active["id"],
                    )
                    try:
                        report = worker.run_batch(scope, owner="maintenance")
                    except Exception:
                        continue
                    if report.claimed:
                        worked = True
        return worked

    def reconcile_if_due(self) -> bool:
        """Reconcile active generations when the periodic interval has elapsed."""
        elapsed_ms = (time.monotonic() - self._last_reconcile) * 1000.0
        if elapsed_ms < self._reconcile_interval_ms:
            return False
        self._last_reconcile = time.monotonic()
        repaired = False
        with self._database.session() as session:
            for kb_id in _kb_ids(session):
                scope = Scope.desktop(kb_id)
                if session.generations(scope).active() is None:
                    continue
                try:
                    report = IndexingService(
                        session,
                        self._store,
                        self._embedder,
                        chunker=self._chunker,
                        clock=self._clock,
                    ).reconcile(scope)
                except Exception:
                    continue
                if report.repaired:
                    repaired = True
        return repaired

    def run_forever(self, stop_event: threading.Event) -> None:
        """Run startup recovery, then tick until the stop event is set."""
        with contextlib.suppress(Exception):
            self.recover_startup()
        while not stop_event.is_set():
            try:
                worked = self.tick()
                repaired = self.reconcile_if_due()
            except Exception:
                worked = False
                repaired = False
            if not worked and not repaired:
                stop_event.wait(self._poll_interval_seconds)
