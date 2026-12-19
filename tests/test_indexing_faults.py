"""Hard-kill fault injection for the indexing pipeline (ADR-008, issue #16).

A child process builds an index generation and is killed with ``os._exit`` in
the middle of applying the outbox, simulating kill -9 between SQLite commit and
Qdrant apply, and between Qdrant apply and marking the outbox row applied. The
parent process then performs the startup recovery the single-process core runs
after a crash and resumes the interrupted job. The rebuilt generation must have
exactly the expected deterministic point set and no duplicates.
"""

from __future__ import annotations

import sqlite3
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from indexa.domain.scope import Scope
from indexa.indexing import (
    Chunker,
    HashingEmbedder,
    IndexingService,
    JobService,
    QdrantVectorStore,
    WorkerLoop,
    point_id,
)
from indexa.ingestion import BlobStore, IngestionService
from indexa.parsing import ParsingService
from indexa.storage.database import Database

CHILD_SCRIPT = """\
from __future__ import annotations

import os
import sys
from pathlib import Path

from indexa.domain.scope import Scope
from indexa.indexing import (
    Chunker,
    HashingEmbedder,
    JobRunner,
    QdrantVectorStore,
)
from indexa.ingestion import BlobStore
from indexa.storage.database import Database


class CrashingStore:
    def __init__(self, inner, crash_after, event):
        self._inner = inner
        self._crash_after = crash_after
        self._event = event
        self._calls = 0

    def ensure_collection(self, scope, dimensions):
        return self._inner.ensure_collection(scope, dimensions)

    def upsert(self, scope, points):
        self._calls += 1
        if self._crash_after == 0:
            os._exit(91)
        written = self._inner.upsert(scope, points)
        if self._calls == self._crash_after:
            os._exit(91)
        return written

    def delete(self, scope, point_ids):
        return self._inner.delete(scope, point_ids)

    def drop(self, scope):
        return self._inner.drop(scope)

    def scroll(self, scope, generation_id):
        return self._inner.scroll(scope, generation_id)

    def search(self, scope, generation_id, dense, sparse, *, limit=10):
        return self._inner.search(scope, generation_id, dense, sparse, limit=limit)


database_path = Path(sys.argv[1])
qdrant_path = Path(sys.argv[2])
crash_after = int(sys.argv[3])
store = QdrantVectorStore(qdrant_path)
embedder = HashingEmbedder(dimensions=8)
chunker = Chunker(max_chars=120, overlap_chars=0)
with Database(database_path).session() as session:
    scope = Scope.desktop("kb-a")
    blobs = BlobStore(database_path.parent)
    runner = JobRunner(
        session,
        blobs,
        CrashingStore(store, crash_after, "index"),
        embedder,
        chunker=chunker,
    )
    runner.run_next(scope)
os._exit(0)
"""


def _prepare(
    database_path: Path,
    make_kb: Callable[[str], str],
    tmp_path: Path,
) -> None:
    make_kb("kb-a")
    folder = tmp_path / "docs"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "notes.txt").write_text("Fault injection text. " * 200, encoding="utf-8")
    embedder = HashingEmbedder(dimensions=8)
    chunker = Chunker(max_chars=120, overlap_chars=0)
    with Database(database_path).session() as session:
        scope = Scope.desktop("kb-a")
        blobs = BlobStore(database_path.parent)
        IngestionService(session, blobs).import_path(scope, str(folder))
        for row in session.content(scope).current_versions():
            ParsingService(session, blobs).parse_content_version(scope, row["id"])
        JobService(session).create_index_job(scope, embedder=embedder, chunker=chunker)


@pytest.mark.parametrize("crash_after", [0, 3], ids=["before-apply", "after-apply-before-mark"])
def test_kill_during_indexing_recovers_with_exact_point_set(
    crash_after: int,
    db: sqlite3.Connection,
    make_kb: Callable[[str], str],
    database_path: Path,
    tmp_path: Path,
) -> None:
    _prepare(database_path, make_kb, tmp_path)
    script = tmp_path / "child.py"
    script.write_text(CHILD_SCRIPT, encoding="utf-8")
    qdrant_path = tmp_path / "qdrant"

    completed = subprocess.run(
        [sys.executable, str(script), str(database_path), str(qdrant_path), str(crash_after)],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert completed.returncode == 91, completed.stderr

    embedder = HashingEmbedder(dimensions=8)
    chunker = Chunker(max_chars=120, overlap_chars=0)
    with Database(database_path).session() as session:
        scope = Scope.desktop("kb-a")
        job = session.jobs(scope).list(limit=10, offset=0)[0]
        assert job["state"] == "running"
        assert session.generations(scope).active() is None
        generation = session.generations(scope).list()[0]
        assert generation["state"] == "building" and generation["is_active"] == 0
        chunks = session.chunks(scope).for_generation(generation["id"])
        assert len(chunks) > 10
        counts = session.outbox(scope).counts(generation["id"])
        if crash_after == 0:
            assert counts["applied"] == 0
        else:
            assert counts["applied"] == crash_after - 1
        # The claimed batch is leased; the rest has not been claimed yet.
        assert counts["leased"] > 0
        assert counts["pending"] >= 0

    store = QdrantVectorStore(qdrant_path)
    try:
        loop = WorkerLoop(
            Database(database_path),
            BlobStore(database_path.parent),
            store,
            embedder,
            chunker=chunker,
            reconcile_interval_ms=0,
        )
        loop.recover_startup()
        with Database(database_path).session() as session:
            scope = Scope.desktop("kb-a")
            assert session.jobs(scope).get(job["id"])["state"] == "queued"
            assert session.outbox(scope).counts(generation["id"])["leased"] == 0
            assert session.outbox(scope).counts(generation["id"])["pending"] == len(chunks) - (
                0 if crash_after == 0 else crash_after - 1
            )

        assert loop.tick() is True
        with Database(database_path).session() as session:
            scope = Scope.desktop("kb-a")
            row = session.jobs(scope).get(job["id"])
            assert row["state"] == "succeeded"
            assert row["progress"] == row["total"] == len(chunks)
            active = session.generations(scope).active()
            assert active["id"] == generation["id"]
            assert active["state"] == "ready" and active["is_active"] == 1
            assert session.outbox(scope).counts(generation["id"]) == {
                "pending": 0,
                "leased": 0,
                "applied": len(chunks),
                "dead": 0,
            }
            points = store.scroll(scope, generation["id"])
            expected = {point_id(generation["id"], chunk["id"]) for chunk in chunks}
            assert len(points) == len(chunks)
            assert {point.point_id for point in points} == expected
            assert len({point.point_id for point in points}) == len(points)

            # A second recovery is a no-op: replay is idempotent.
            assert (
                IndexingService(session, store, embedder, chunker=chunker).reconcile(scope).missing
                == 0
            )
        loop.recover_startup()
        assert loop.tick() is False
        with Database(database_path).session() as session:
            scope = Scope.desktop("kb-a")
            assert len(store.scroll(scope, generation["id"])) == len(chunks)
            assert session.jobs(scope).get(job["id"])["state"] == "succeeded"
    finally:
        store.close()
