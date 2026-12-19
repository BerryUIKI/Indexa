"""Durable jobs, the worker loop, and recovery of interrupted work.

Jobs are persisted rows: the runner claims one, checkpoints progress, and records
a visible success or failure. The worker loop recovers rows and leases left by a
dead process, drains maintenance outbox rows, and periodically reconciles the
active generation with SQLite.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from pathlib import Path

from indexa.domain.scope import Scope
from indexa.indexing import (
    Chunker,
    HashingEmbedder,
    IndexedPoint,
    IndexingService,
    JobRunner,
    JobService,
    OutboxWorker,
    QdrantVectorStore,
    WorkerLoop,
)
from indexa.indexing.vector_store import point_id
from indexa.ingestion import BlobStore, IngestionService
from indexa.parsing import ParsingService
from indexa.storage.database import Database


def _write(path: Path, content: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def test_import_job_persists_its_result_and_runs_once(
    db: sqlite3.Connection,
    make_kb: Callable[[str], str],
    database_path: Path,
    tmp_path: Path,
) -> None:
    make_kb("kb-a")
    folder = tmp_path / "docs"
    _write(folder / "one.md", "# One")
    _write(folder / "two.txt", "two")
    clock_values = [1_000]
    clock = lambda: clock_values[0]  # noqa: E731 - tiny deterministic clock
    store = QdrantVectorStore(tmp_path / "qdrant")
    try:
        with Database(database_path).session() as session:
            scope = Scope.desktop("kb-a")
            jobs = JobService(session, clock=clock)
            job_id = jobs.create_import_job(scope, path=str(folder))
            assert session.jobs(scope).get(job_id)["state"] == "queued"

            runner = JobRunner(
                session,
                BlobStore(database_path.parent),
                store,
                HashingEmbedder(dimensions=8),
                clock=clock,
            )
            assert runner.run_next(scope) == job_id
            row = session.jobs(scope).get(job_id)
            assert row["state"] == "succeeded"
            assert row["progress"] == 1 and row["total"] == 1
            assert row["error"] is None
            assert row["started_at"] == 1_000 and row["finished_at"] == 1_000
            result = json.loads(row["result"])
            assert result["scanned"] == 2 and result["created"] == 2
            assert result["failed"] == 0 and result["errors"] == []
            assert runner.run_next(scope) is None

            clock_values[0] = 2_000
            second = jobs.create_import_job(scope, path=str(folder))
            assert runner.run_next(scope) == second
            second_result = json.loads(session.jobs(scope).get(second)["result"])
            assert second_result["created"] == 0 and second_result["unchanged"] == 2
    finally:
        store.close()


def test_parse_job_parses_missing_versions_and_reports_failure(
    db: sqlite3.Connection,
    make_kb: Callable[[str], str],
    database_path: Path,
    tmp_path: Path,
) -> None:
    make_kb("kb-a")
    folder = tmp_path / "docs"
    _write(folder / "notes.md", "# Notes\n\nGood text.")
    _write(folder / "notes.docx", "unsupported")
    store = QdrantVectorStore(tmp_path / "qdrant")
    try:
        with Database(database_path).session() as session:
            scope = Scope.desktop("kb-a")
            blobs = BlobStore(database_path.parent)
            IngestionService(session, blobs).import_path(scope, str(folder))
            job_id = JobService(session).create_parse_job(scope)
            runner = JobRunner(session, blobs, store, HashingEmbedder(dimensions=8))
            assert runner.run_next(scope) == job_id

            row = session.jobs(scope).get(job_id)
            assert row["state"] == "failed"
            assert row["attempts"] == 1
            assert "unsupported-format" in row["error"]
            result = json.loads(row["result"])
            assert result["parsed"] == 1 and result["failed"] == 1
            assert result["failures"][0]["reason"] == "unsupported-format"
            assert len(session.extractions(scope).current_indexable()) == 1
            assert runner.run_next(scope) is None
    finally:
        store.close()


def test_explicit_parse_job_reports_a_missing_version(
    db: sqlite3.Connection,
    make_kb: Callable[[str], str],
    database_path: Path,
    tmp_path: Path,
) -> None:
    make_kb("kb-a")
    folder = tmp_path / "docs"
    _write(folder / "notes.txt", "text")
    store = QdrantVectorStore(tmp_path / "qdrant")
    try:
        with Database(database_path).session() as session:
            scope = Scope.desktop("kb-a")
            blobs = BlobStore(database_path.parent)
            IngestionService(session, blobs).import_path(scope, str(folder))
            job_id = JobService(session).create_parse_job(
                scope, content_version_id="absent-version"
            )
            runner = JobRunner(session, blobs, store, HashingEmbedder(dimensions=8))
            assert runner.run_next(scope) == job_id

            row = session.jobs(scope).get(job_id)
            assert row["state"] == "failed"
            result = json.loads(row["result"])
            assert result["failures"] == [
                {
                    "content_version_id": "absent-version",
                    "reason": "content-version-not-found",
                }
            ]
    finally:
        store.close()


def test_parse_job_resumes_from_its_checkpoint_without_reparsing(
    db: sqlite3.Connection,
    make_kb: Callable[[str], str],
    database_path: Path,
    tmp_path: Path,
) -> None:
    make_kb("kb-a")
    folder = tmp_path / "docs"
    for name in ("a.txt", "b.txt", "c.txt"):
        _write(folder / name, f"content of {name}")
    store = QdrantVectorStore(tmp_path / "qdrant")
    try:
        with Database(database_path).session() as session:
            scope = Scope.desktop("kb-a")
            blobs = BlobStore(database_path.parent)
            IngestionService(session, blobs).import_path(scope, str(folder))
            target_ids = [row["id"] for row in session.content(scope).current_versions()]
            assert len(target_ids) == 3

            job_id = JobService(session).create_parse_job(scope)
            with session.transaction():
                claimed = session.jobs(scope).claim_next(1_000)
            assert claimed is not None and claimed["id"] == job_id
            # The dead process parsed and checkpointed exactly one target.
            first = target_ids[0]
            ParsingService(session, blobs).parse_content_version(scope, first)
            with session.transaction():
                session.jobs(scope).set_progress(
                    job_id,
                    progress=1,
                    total=3,
                    checkpoint=json.dumps(
                        {"target_ids": target_ids, "processed": [first], "failures": []}
                    ),
                    updated_at=1_001,
                )

            runner = JobRunner(session, blobs, store, HashingEmbedder(dimensions=8))
            assert runner.recover(scope) == 1
            assert session.jobs(scope).get(job_id)["state"] == "queued"
            assert runner.run_next(scope) == job_id

            row = session.jobs(scope).get(job_id)
            assert row["state"] == "succeeded"
            assert row["progress"] == 3 and row["total"] == 3
            assert json.loads(row["result"]) == {"parsed": 3, "failed": 0, "failures": []}
            current = session.extractions(scope).current_indexable()
            assert {item["content_version_id"] for item in current} == set(target_ids)
            assert len(current) == 3
    finally:
        store.close()


def test_index_job_builds_and_activates_a_generation(
    db: sqlite3.Connection,
    make_kb: Callable[[str], str],
    database_path: Path,
    tmp_path: Path,
) -> None:
    make_kb("kb-a")
    folder = tmp_path / "docs"
    _write(folder / "notes.txt", "Index me. " * 50)
    embedder = HashingEmbedder(dimensions=8)
    chunker = Chunker(max_chars=100, overlap_chars=10)
    store = QdrantVectorStore(tmp_path / "qdrant")
    try:
        with Database(database_path).session() as session:
            scope = Scope.desktop("kb-a")
            blobs = BlobStore(database_path.parent)
            IngestionService(session, blobs).import_path(scope, str(folder))
            for row in session.content(scope).current_versions():
                ParsingService(session, blobs).parse_content_version(scope, row["id"])
            job_id = JobService(session).create_index_job(scope, embedder=embedder, chunker=chunker)
            runner = JobRunner(session, blobs, store, embedder, chunker=chunker)
            assert runner.run_next(scope) == job_id

            row = session.jobs(scope).get(job_id)
            assert row["state"] == "succeeded"
            result = json.loads(row["result"])
            assert result["is_active"] is True and result["state"] == "ready"
            assert result["embedding_model"] == embedder.identity
            assert result["dimensions"] == 8
            assert result["chunker_version"] == chunker.version
            generation_id = result["generation_id"]
            assert row["progress"] == row["total"] == result["chunks"]
            active = session.generations(scope).active()
            assert active["id"] == generation_id
            chunks = session.chunks(scope).for_generation(generation_id)
            assert len(chunks) == result["chunks"] > 0
            points = store.scroll(scope, generation_id)
            assert {point.point_id for point in points} == {
                point_id(generation_id, chunk["id"]) for chunk in chunks
            }
            counts = session.outbox(scope).counts(generation_id)
            assert counts == {"pending": 0, "leased": 0, "applied": result["chunks"], "dead": 0}
    finally:
        store.close()


def test_index_job_with_a_mismatched_embedder_fails_visibly(
    db: sqlite3.Connection,
    make_kb: Callable[[str], str],
    database_path: Path,
    tmp_path: Path,
) -> None:
    make_kb("kb-a")
    folder = tmp_path / "docs"
    _write(folder / "notes.txt", "Index me.")
    store = QdrantVectorStore(tmp_path / "qdrant")
    try:
        with Database(database_path).session() as session:
            scope = Scope.desktop("kb-a")
            blobs = BlobStore(database_path.parent)
            IngestionService(session, blobs).import_path(scope, str(folder))
            for row in session.content(scope).current_versions():
                ParsingService(session, blobs).parse_content_version(scope, row["id"])
            job_id = JobService(session).create_index_job(
                scope, embedder=HashingEmbedder(dimensions=8)
            )
            runner = JobRunner(session, blobs, store, HashingEmbedder(dimensions=16))
            assert runner.run_next(scope) == job_id

            row = session.jobs(scope).get(job_id)
            assert row["state"] == "failed"
            assert "embedder" in row["error"]
            assert session.generations(scope).list() == []
            assert session.outbox(scope).counts()["pending"] == 0
            assert session.chunks(scope).count_for_generation("missing") == 0
    finally:
        store.close()


def test_worker_loop_recovers_a_running_index_job_and_activates(
    db: sqlite3.Connection,
    make_kb: Callable[[str], str],
    database_path: Path,
    tmp_path: Path,
) -> None:
    make_kb("kb-a")
    folder = tmp_path / "docs"
    _write(folder / "notes.txt", "Resume after a dead worker. " * 40)
    embedder = HashingEmbedder(dimensions=8)
    chunker = Chunker(max_chars=80, overlap_chars=0)
    store = QdrantVectorStore(tmp_path / "qdrant")
    try:
        with Database(database_path).session() as session:
            scope = Scope.desktop("kb-a")
            blobs = BlobStore(database_path.parent)
            IngestionService(session, blobs).import_path(scope, str(folder))
            for row in session.content(scope).current_versions():
                ParsingService(session, blobs).parse_content_version(scope, row["id"])

            job_id = JobService(session).create_index_job(scope, embedder=embedder, chunker=chunker)
            # A worker was killed after creating the generation, saving its
            # checkpoint, and applying one outbox row.
            with session.transaction():
                claimed = session.jobs(scope).claim_next(1_000)
            assert claimed is not None and claimed["id"] == job_id
            service = IndexingService(session, store, embedder, chunker=chunker)
            created = service.create_generation(scope)
            assert created.chunks > 1
            with session.transaction():
                session.jobs(scope).set_progress(
                    job_id,
                    progress=0,
                    total=created.chunks,
                    checkpoint=json.dumps(
                        {"generation_id": created.generation_id, "chunks": created.chunks}
                    ),
                    updated_at=1_001,
                )
            partial = OutboxWorker(session, store, embedder, batch_size=1)
            report = partial.run_batch(scope)
            assert report.applied == 1
            counts = session.outbox(scope).counts(created.generation_id)
            assert counts["applied"] == 1
            assert counts["pending"] == created.chunks - 1
            assert session.generations(scope).active() is None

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
            assert session.jobs(scope).get(job_id)["state"] == "queued"
            assert session.outbox(scope).counts(created.generation_id)["leased"] == 0
            assert session.generations(scope).active() is None

        assert loop.tick() is True
        with Database(database_path).session() as session:
            scope = Scope.desktop("kb-a")
            row = session.jobs(scope).get(job_id)
            assert row["state"] == "succeeded"
            assert session.generations(scope).active()["id"] == created.generation_id
            chunks = session.chunks(scope).for_generation(created.generation_id)
            points = store.scroll(scope, created.generation_id)
            assert {point.point_id for point in points} == {
                point_id(created.generation_id, chunk["id"]) for chunk in chunks
            }
            assert session.outbox(scope).counts(created.generation_id) == {
                "pending": 0,
                "leased": 0,
                "applied": created.chunks,
                "dead": 0,
            }

        # Periodic reconciliation deletes an orphan and re-enqueues a missing
        # point; the next worker tick applies the queued upsert.
        with Database(database_path).session() as session:
            scope = Scope.desktop("kb-a")
            missing_pid = point_id(created.generation_id, chunks[0]["id"])
            assert store.delete(scope, [missing_pid]) == 1
            store.upsert(
                scope,
                [
                    IndexedPoint(
                        created.generation_id,
                        "orphan-chunk",
                        "doc-orphan",
                        "orphan-hash",
                        tuple([1.0] + [0.0] * 7),
                        (),
                    )
                ],
            )
        assert loop.reconcile_if_due() is True
        with Database(database_path).session() as session:
            scope = Scope.desktop("kb-a")
            assert session.outbox(scope).counts(created.generation_id)["pending"] == 1
            assert len(store.scroll(scope, created.generation_id)) == created.chunks - 1
        assert loop.tick() is True
        with Database(database_path).session() as session:
            scope = Scope.desktop("kb-a")
            points = store.scroll(scope, created.generation_id)
            assert {point.point_id for point in points} == {
                point_id(created.generation_id, chunk["id"]) for chunk in chunks
            }
            assert session.outbox(scope).counts(created.generation_id)["pending"] == 0
    finally:
        store.close()


def test_worker_loop_returns_leases_and_finishes_pending_work(
    db: sqlite3.Connection,
    make_kb: Callable[[str], str],
    database_path: Path,
    tmp_path: Path,
) -> None:
    make_kb("kb-a")
    folder = tmp_path / "docs"
    _write(folder / "notes.txt", "Lease recovery. " * 30)
    embedder = HashingEmbedder(dimensions=8)
    chunker = Chunker(max_chars=70, overlap_chars=0)
    store = QdrantVectorStore(tmp_path / "qdrant")
    try:
        with Database(database_path).session() as session:
            scope = Scope.desktop("kb-a")
            blobs = BlobStore(database_path.parent)
            IngestionService(session, blobs).import_path(scope, str(folder))
            for row in session.content(scope).current_versions():
                ParsingService(session, blobs).parse_content_version(scope, row["id"])
            job_id = JobService(session).create_index_job(scope, embedder=embedder, chunker=chunker)
            with session.transaction():
                claimed = session.jobs(scope).claim_next(1_000)
            assert claimed is not None and claimed["id"] == job_id
            service = IndexingService(session, store, embedder, chunker=chunker)
            created = service.create_generation(scope)
            with session.transaction():
                session.jobs(scope).set_progress(
                    job_id,
                    progress=0,
                    total=created.chunks,
                    checkpoint=json.dumps(
                        {"generation_id": created.generation_id, "chunks": created.chunks}
                    ),
                    updated_at=1_001,
                )
            # Claim every outbox row with a live lease as if a worker died mid-batch.
            with session.transaction():
                rows = session.outbox(scope).pending(10**15, limit=100)
                session.outbox(scope).lease(
                    [int(row["id"]) for row in rows],
                    owner="dead-worker",
                    lease_until=10**15 + 60_000,
                    now=10**15,
                )
            assert session.outbox(scope).counts(created.generation_id)["leased"] == created.chunks
            assert session.outbox(scope).counts(created.generation_id)["pending"] == 0

        loop = WorkerLoop(Database(database_path), blobs, store, embedder, chunker=chunker)
        loop.recover_startup()
        with Database(database_path).session() as session:
            scope = Scope.desktop("kb-a")
            assert session.outbox(scope).counts(created.generation_id)["leased"] == 0
            assert session.outbox(scope).counts(created.generation_id)["pending"] == created.chunks
            assert session.jobs(scope).get(job_id)["state"] == "queued"
        assert loop.tick() is True
        with Database(database_path).session() as session:
            scope = Scope.desktop("kb-a")
            assert session.jobs(scope).get(job_id)["state"] == "succeeded"
            assert session.generations(scope).active()["id"] == created.generation_id
            assert session.outbox(scope).counts(created.generation_id)["applied"] == created.chunks
            assert len(store.scroll(scope, created.generation_id)) == created.chunks
    finally:
        store.close()
