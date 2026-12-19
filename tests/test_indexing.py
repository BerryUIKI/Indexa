"""Chunking, embedding, the outbox worker, generations, and reconciliation.

The protocol tests use an in-memory VectorStore so lease, backoff, dead-letter,
and active-generation behaviour is deterministic. The Qdrant adapter tests run
against a real embedded store in a temporary directory, including data loss and
rebuild from SQLite.
"""

from __future__ import annotations

import hashlib
import json
import math
import shutil
import sqlite3
import uuid
from collections.abc import Callable
from pathlib import Path

import pytest

from indexa.domain.scope import Scope
from indexa.indexing import (
    BgeM3OnnxEmbedder,
    Chunker,
    HashingEmbedder,
    IndexedPoint,
    IndexingError,
    IndexingService,
    OutboxWorker,
    QdrantVectorStore,
    SearchHit,
    StoredPoint,
    VectorStore,
    VectorStoreError,
    point_id,
)
from indexa.indexing.vector_store import collection_name
from indexa.ingestion import BlobStore, IngestionService
from indexa.parsing import ParsingService
from indexa.storage.database import Database

ROOT = Path(__file__).resolve().parents[1]
MODEL_DIR = ROOT / "spikes" / "s4-embedding" / "models"


class MemoryVectorStore(VectorStore):
    """In-memory VectorStore for deterministic protocol tests."""

    def __init__(self) -> None:
        self.points: dict[str, dict[str, tuple[StoredPoint, IndexedPoint]]] = {}
        self.dimensions: dict[str, int] = {}
        self.fail_chunk_ids: set[str] = set()
        self.fail_next = 0
        self.upsert_calls = 0

    def ensure_collection(self, scope: Scope, dimensions: int) -> None:
        existing = self.dimensions.get(scope.kb_id)
        if existing is not None and existing != dimensions:
            raise VectorStoreError("dimension mismatch")
        self.dimensions[scope.kb_id] = dimensions
        self.points.setdefault(scope.kb_id, {})

    def upsert(self, scope: Scope, points: list[IndexedPoint]) -> int:
        self.upsert_calls += len(points)
        if self.fail_next > 0:
            self.fail_next -= 1
            raise VectorStoreError("injected failure")
        for point in points:
            if point.chunk_id in self.fail_chunk_ids:
                raise VectorStoreError("injected chunk failure")
        self.ensure_collection(scope, len(points[0].dense))
        for point in points:
            pid = point_id(point.generation_id, point.chunk_id)
            stored = StoredPoint(
                point_id=pid,
                generation_id=point.generation_id,
                chunk_id=point.chunk_id,
                document_id=point.document_id,
                payload_hash=point.payload_hash,
            )
            self.points.setdefault(scope.kb_id, {})[pid] = (stored, point)
        return len(points)

    def delete(self, scope: Scope, point_ids: list[str]) -> int:
        points = self.points.get(scope.kb_id, {})
        removed = 0
        for pid in point_ids:
            if pid in points:
                del points[pid]
                removed += 1
        return removed

    def drop(self, scope: Scope) -> None:
        self.points.pop(scope.kb_id, None)
        self.dimensions.pop(scope.kb_id, None)

    def scroll(self, scope: Scope, generation_id: str) -> list[StoredPoint]:
        return [
            stored
            for stored, _ in self.points.get(scope.kb_id, {}).values()
            if stored.generation_id == generation_id
        ]

    def search(
        self,
        scope: Scope,
        generation_id: str,
        dense: tuple[float, ...],
        sparse: tuple[tuple[int, float], ...],
        *,
        limit: int = 10,
    ) -> list[SearchHit]:
        hits: list[SearchHit] = []
        for stored, point in self.points.get(scope.kb_id, {}).values():
            if stored.generation_id != generation_id:
                continue
            score = sum(a * b for a, b in zip(dense, point.dense, strict=False))
            hits.append(
                SearchHit(
                    point_id=stored.point_id,
                    chunk_id=stored.chunk_id,
                    document_id=stored.document_id,
                    payload_hash=stored.payload_hash,
                    score=score,
                )
            )
        hits.sort(key=lambda hit: (-hit.score, hit.point_id))
        return hits[:limit]


def _write(path: Path, content: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def _prepare_extracted(
    database_path: Path,
    make_kb: Callable[[str], str],
    tmp_path: Path,
    content: str,
    *,
    kb_id: str = "kb-a",
    name: str = "notes.txt",
) -> Path:
    make_kb(kb_id)
    folder = tmp_path / f"{kb_id}-docs"
    path = _write(folder / name, content)
    blobs = BlobStore(database_path.parent)
    with Database(database_path).session() as session:
        scope = Scope.desktop(kb_id)
        IngestionService(session, blobs).import_path(scope, str(folder))
        for row in session.content(scope).current_versions():
            ParsingService(session, blobs).parse_content_version(scope, row["id"])
    return path


# ---------------------------------------------------------------------------
# Chunker and embedder
# ---------------------------------------------------------------------------


def test_chunker_offsets_pages_sections_and_ids_are_deterministic() -> None:
    first_block = "第一段内容。" * 4
    text = first_block + "第二段内容。" * 8
    extraction = {
        "id": "ext-1",
        "text": text,
        "page_map": json.dumps(
            [
                {"page": 1, "char_start": 0, "char_end": len(first_block)},
                {"page": 2, "char_start": len(first_block), "char_end": len(text)},
            ]
        ),
        "sections_json": json.dumps(
            [
                {
                    "title": "文档",
                    "level": 1,
                    "char_start": 0,
                    "char_end": len(text),
                    "parent": None,
                },
                {
                    "title": "第二段",
                    "level": 2,
                    "char_start": len(first_block),
                    "char_end": len(text),
                    "parent": 0,
                },
            ]
        ),
    }
    chunker = Chunker(max_chars=20, overlap_chars=5)
    assert chunker.version == "chars-v1:20:5"

    drafts = chunker.chunk_extraction("gen-1", extraction)
    again = chunker.chunk_extraction("gen-1", extraction)

    assert drafts == again
    assert len(drafts) > 2
    assert len({draft.chunk_id for draft in drafts}) == len(drafts)
    for draft in drafts:
        assert text[draft.char_start : draft.char_end] == draft.text
        assert draft.text_hash == hashlib.sha256(draft.text.encode("utf-8")).hexdigest()
        assert draft.char_start < draft.char_end
    assert drafts[0].section_path == "文档"
    assert drafts[0].page_start == 1 and drafts[0].page_end == 1
    later = [draft for draft in drafts if draft.char_start >= len(first_block)]
    assert later and all(draft.page_start == 2 and draft.page_end == 2 for draft in later)
    assert all(draft.section_path == "文档 > 第二段" for draft in later)

    other_generation = chunker.chunk_extraction("gen-2", extraction)
    assert {draft.chunk_id for draft in other_generation}.isdisjoint(
        {draft.chunk_id for draft in drafts}
    )
    assert Chunker(max_chars=30, overlap_chars=5).version != chunker.version


def test_hashing_embedder_is_deterministic_and_normalized() -> None:
    embedder = HashingEmbedder(dimensions=16)
    texts = ["Alpha is a fact.", "中文内容"]

    first = embedder.embed(texts)
    second = embedder.embed(texts)

    assert first == second
    assert embedder.model_id == "hashing-v1" and embedder.dimensions == 16
    assert embedder.identity == "hashing-v1:d16"
    for embedding in first:
        assert len(embedding.dense) == 16
        assert math.isclose(sum(value * value for value in embedding.dense), 1.0, rel_tol=1e-9)
        assert list(embedding.sparse) == sorted(embedding.sparse)
        assert embedding.sparse and all(
            index >= 0 and value > 0 for index, value in embedding.sparse
        )


@pytest.mark.skipif(
    not (MODEL_DIR / "model_int8.onnx").is_file(),
    reason="S4 BGE-M3 ONNX artifacts are gitignored and absent in CI",
)
def test_bge_m3_onnx_embedder_produces_dense_and_sparse() -> None:
    embedder = BgeM3OnnxEmbedder(MODEL_DIR, threads=4)

    embeddings = embedder.embed(["Indexa cites local documents.", "中文查询"])

    assert embedder.model_id == "bge-m3-int8" and embedder.dimensions == 1024
    assert embedder.identity.startswith("bge-m3-int8@")
    for embedding in embeddings:
        assert len(embedding.dense) == 1024
        assert math.isclose(sum(value * value for value in embedding.dense), 1.0, rel_tol=1e-4)
        assert embedding.sparse
    assert embeddings == embedder.embed(["Indexa cites local documents.", "中文查询"])


# ---------------------------------------------------------------------------
# Outbox protocol, leases, backoff, dead letters
# ---------------------------------------------------------------------------


def test_create_generation_chunks_extractions_and_queues_outbox(
    db: sqlite3.Connection,
    make_kb: Callable[[str], str],
    database_path: Path,
    tmp_path: Path,
) -> None:
    _prepare_extracted(database_path, make_kb, tmp_path, "Alpha is a fact. " * 40)
    store = MemoryVectorStore()
    embedder = HashingEmbedder(dimensions=8)
    chunker = Chunker(max_chars=100, overlap_chars=10)

    with Database(database_path).session() as session:
        scope = Scope.desktop("kb-a")
        service = IndexingService(session, store, embedder, chunker=chunker)
        created = service.create_generation(scope)

        assert created.chunks > 1
        generation = session.generations(scope).get(created.generation_id)
        assert generation["state"] == "building" and generation["is_active"] == 0
        assert generation["embedding_model"] == "hashing-v1:d8"
        assert generation["dimensions"] == 8
        assert generation["chunker_version"] == "chars-v1:100:10"
        chunks = session.chunks(scope).for_generation(created.generation_id)
        assert len(chunks) == created.chunks
        extraction = session.extractions(scope).current_indexable()[0]
        for chunk in chunks:
            assert extraction["text"][chunk["char_start"] : chunk["char_end"]] == chunk["text"]
            assert chunk["text_hash"] == hashlib.sha256(chunk["text"].encode()).hexdigest()
        counts = session.outbox(scope).counts(created.generation_id)
        assert counts == {"pending": created.chunks, "leased": 0, "applied": 0, "dead": 0}
        assert session.generations(scope).active() is None


def test_outbox_replay_is_idempotent_for_upsert_and_delete(
    db: sqlite3.Connection,
    make_kb: Callable[[str], str],
    database_path: Path,
    tmp_path: Path,
) -> None:
    _prepare_extracted(database_path, make_kb, tmp_path, "Idempotent content. " * 20)
    store = MemoryVectorStore()
    embedder = HashingEmbedder(dimensions=8)
    chunker = Chunker(max_chars=80, overlap_chars=0)
    clock_values = [1_000]
    clock = lambda: clock_values[0]  # noqa: E731

    with Database(database_path).session() as session:
        scope = Scope.desktop("kb-a")
        created = IndexingService(
            session, store, embedder, chunker=chunker, clock=clock
        ).create_generation(scope)
        first_chunk = session.chunks(scope).for_generation(created.generation_id)[0]
        expected_pid = str(uuid.uuid5(uuid.UUID(created.generation_id), first_chunk["id"]))
        assert point_id(created.generation_id, first_chunk["id"]) == expected_pid

        worker = OutboxWorker(
            session,
            store,
            embedder,
            clock=clock,
            batch_size=100,
            generation_id=created.generation_id,
        )
        report = worker.run_batch(scope)
        assert report.claimed == report.applied == created.chunks
        assert len(store.points["kb-a"]) == created.chunks

        # Replaying the same upsert under a new outbox row writes the same point ID.
        clock_values[0] = 2_000
        with session.transaction():
            session.outbox(scope).insert_upsert(
                generation_id=created.generation_id,
                chunk_id=first_chunk["id"],
                payload_hash=first_chunk["text_hash"],
                created_at=2_000,
            )
        replay = worker.run_batch(scope)
        assert replay.applied == 1
        assert len(store.points["kb-a"]) == created.chunks
        assert expected_pid in store.points["kb-a"]

        # Replaying a delete is a no-op once the point is gone.
        clock_values[0] = 3_000
        for _ in range(2):
            with session.transaction():
                session.outbox(scope).insert_delete(
                    generation_id=created.generation_id,
                    chunk_id=first_chunk["id"],
                    created_at=3_000,
                )
            assert worker.run_batch(scope).applied == 1
        assert expected_pid not in store.points["kb-a"]
        assert len(store.points["kb-a"]) == created.chunks - 1


def test_outbox_lease_expiry_and_stale_lease_recovery(
    db: sqlite3.Connection,
    make_kb: Callable[[str], str],
    database_path: Path,
    tmp_path: Path,
) -> None:
    _prepare_extracted(database_path, make_kb, tmp_path, "Lease content. " * 30)
    store = MemoryVectorStore()
    embedder = HashingEmbedder(dimensions=8)
    chunker = Chunker(max_chars=60, overlap_chars=0)
    now = [10_000]

    with Database(database_path).session() as session:
        scope = Scope.desktop("kb-a")
        created = IndexingService(
            session, store, embedder, chunker=chunker, clock=lambda: now[0]
        ).create_generation(scope)
        assert created.chunks >= 2
        outbox = session.outbox(scope)
        with session.transaction():
            rows = outbox.pending(now[0], limit=created.chunks, generation_id=created.generation_id)
            assert len(rows) == created.chunks
            first_id = int(rows[0]["id"])
            rest_ids = [int(row["id"]) for row in rows[1:]]
            outbox.lease([first_id], owner="short-lease", lease_until=now[0] + 100, now=now[0])
            outbox.lease(rest_ids, owner="long-lease", lease_until=now[0] + 60_000, now=now[0])

        worker = OutboxWorker(
            session,
            store,
            embedder,
            clock=lambda: now[0],
            lease_ms=10,
            batch_size=100,
            generation_id=created.generation_id,
        )
        now[0] = 10_050
        assert worker.run_batch(scope).claimed == 0  # neither lease has expired
        now[0] = 10_101
        assert worker.run_batch(scope).applied == 1  # only the expired lease reclaimed

        # Startup recovery releases the remaining leases even before their deadline.
        assert worker.recover(scope) == created.chunks - 1
        assert worker.run_batch(scope).applied == created.chunks - 1
        assert len(store.points["kb-a"]) == created.chunks


def test_outbox_backoff_dead_letter_and_retry(
    db: sqlite3.Connection,
    make_kb: Callable[[str], str],
    database_path: Path,
    tmp_path: Path,
) -> None:
    _prepare_extracted(database_path, make_kb, tmp_path, "One short chunk.")
    store = MemoryVectorStore()
    embedder = HashingEmbedder(dimensions=8)
    now = [0]

    with Database(database_path).session() as session:
        scope = Scope.desktop("kb-a")
        service = IndexingService(session, store, embedder, clock=lambda: now[0])
        created = service.create_generation(scope)
        chunk = session.chunks(scope).for_generation(created.generation_id)[0]
        store.fail_chunk_ids.add(chunk["id"])
        worker = OutboxWorker(
            session,
            store,
            embedder,
            clock=lambda: now[0],
            max_attempts=3,
            backoff_ms=1_000,
            generation_id=created.generation_id,
        )

        assert worker.run_batch(scope).failed == 1
        row = session.outbox(scope).dead_letters(limit=1)
        assert row == []
        pending = session.outbox(scope)._select_one(
            session.outbox(scope).TABLE, "state, attempts, available_at", "id IS NOT NULL"
        )
        assert pending["state"] == "pending" and pending["attempts"] == 1
        assert pending["available_at"] == 1_000

        now[0] = 500
        assert worker.run_batch(scope).claimed == 0
        now[0] = 1_000
        assert worker.run_batch(scope).failed == 1
        pending = session.outbox(scope)._select_one(
            session.outbox(scope).TABLE, "attempts, available_at", "id IS NOT NULL"
        )
        assert pending["attempts"] == 2 and pending["available_at"] == 3_000

        now[0] = 3_000
        report = worker.run_batch(scope)
        assert report.failed == 1 and report.dead == 1
        dead = session.outbox(scope).dead_letters(limit=10)
        assert len(dead) == 1 and dead[0]["state"] == "dead" and dead[0]["attempts"] == 3

        store.fail_chunk_ids.clear()
        assert service.retry_dead_letters(scope) == 1
        assert worker.run_batch(scope).applied == 1
        assert session.outbox(scope).dead_letters(limit=10) == []
        assert len(store.points["kb-a"]) == 1


# ---------------------------------------------------------------------------
# Generations and active pointer
# ---------------------------------------------------------------------------


def test_generation_is_activated_only_after_verification_and_queries_read_active(
    db: sqlite3.Connection,
    make_kb: Callable[[str], str],
    database_path: Path,
    tmp_path: Path,
) -> None:
    _prepare_extracted(database_path, make_kb, tmp_path, "Alpha fact. " * 60)
    store = MemoryVectorStore()
    embedder = HashingEmbedder(dimensions=8)
    chunker = Chunker(max_chars=80, overlap_chars=0)
    query = embedder.embed(["Alpha"])[0]

    with Database(database_path).session() as session:
        scope = Scope.desktop("kb-a")
        service = IndexingService(session, store, embedder, chunker=chunker)
        first = service.create_generation(scope)

        with pytest.raises(IndexingError):
            service.verify_and_activate(scope, first.generation_id)
        assert session.generations(scope).active() is None
        assert service.search_active(scope, query.dense, query.sparse) == []

        service.drain_generation(scope, first.generation_id)
        service.verify_and_activate(scope, first.generation_id)
        active = session.generations(scope).active()
        assert active["id"] == first.generation_id and active["state"] == "ready"
        first_chunk_ids = {
            chunk["id"] for chunk in session.chunks(scope).for_generation(first.generation_id)
        }
        hits = service.search_active(scope, query.dense, query.sparse, limit=100)
        assert hits and {hit.chunk_id for hit in hits} <= first_chunk_ids

        second = service.create_generation(scope)
        assert session.generations(scope).active()["id"] == first.generation_id
        assert service.search_active(scope, query.dense, query.sparse, limit=100) == [
            hit for hit in hits
        ]

        service.drain_generation(scope, second.generation_id)
        service.verify_and_activate(scope, second.generation_id)
        assert session.generations(scope).active()["id"] == second.generation_id
        assert session.generations(scope).get(first.generation_id)["state"] == "retired"
        second_chunk_ids = {
            chunk["id"] for chunk in session.chunks(scope).for_generation(second.generation_id)
        }
        new_hits = service.search_active(scope, query.dense, query.sparse, limit=100)
        assert {hit.chunk_id for hit in new_hits} <= second_chunk_ids
        assert {hit.chunk_id for hit in new_hits}.isdisjoint(first_chunk_ids)


def test_outbox_and_index_rows_are_isolated_between_knowledge_bases(
    db: sqlite3.Connection,
    make_kb: Callable[[str], str],
    database_path: Path,
    tmp_path: Path,
) -> None:
    _prepare_extracted(database_path, make_kb, tmp_path, "Canary text for kb-a. " * 10)
    make_kb("kb-b")
    store = MemoryVectorStore()
    embedder = HashingEmbedder(dimensions=8)

    with Database(database_path).session() as session:
        scope_a = Scope.desktop("kb-a")
        scope_b = Scope.desktop("kb-b")
        service_a = IndexingService(session, store, embedder)
        created = service_a.create_generation(scope_a)
        service_a.drain_generation(scope_a, created.generation_id)
        service_a.verify_and_activate(scope_a, created.generation_id)
        chunk_id = session.chunks(scope_a).for_generation(created.generation_id)[0]["id"]

        assert session.generations(scope_b).list() == []
        assert session.generations(scope_b).active() is None
        assert session.chunks(scope_b).for_generation(created.generation_id) == []
        assert session.outbox(scope_b).counts() == {
            "pending": 0,
            "leased": 0,
            "applied": 0,
            "dead": 0,
        }
        with session.transaction():
            assert session.outbox(scope_b).pending(10**15, limit=10) == []
        query = embedder.embed(["Canary"])[0]
        assert (
            IndexingService(session, store, embedder).search_active(
                scope_b, query.dense, query.sparse
            )
            == []
        )
        worker_b = OutboxWorker(session, store, embedder)
        assert worker_b.run_batch(scope_b).claimed == 0
        # Cross-KB repository access is the same not-found as an absent row.
        assert session.chunks(scope_b).get(chunk_id) is None
        assert session.generations(scope_b).get(created.generation_id) is None
        assert session.content(scope_b).get_version(created.generation_id) is None


# ---------------------------------------------------------------------------
# Qdrant adapter and reconciliation
# ---------------------------------------------------------------------------


def test_qdrant_store_is_scoped_by_kb_and_filters_generation(tmp_path: Path) -> None:
    store = QdrantVectorStore(tmp_path / "qdrant")
    try:
        scope_a = Scope.desktop("kb-a")
        scope_b = Scope.desktop("kb-b")
        gen_one = str(uuid.uuid4())
        gen_two = str(uuid.uuid4())
        dense = (1.0, 0.0, 0.0, 0.0)
        store.upsert(
            scope_a,
            [
                IndexedPoint(gen_one, "c1", "d1", "h1", dense, ((1, 1.0),)),
                IndexedPoint(gen_two, "c2", "d2", "h2", dense, ((2, 1.0),)),
            ],
        )
        assert collection_name("kb-a").startswith("kb_")
        assert "kb-a" not in collection_name("kb-a")
        assert {point.chunk_id for point in store.scroll(scope_a, gen_one)} == {"c1"}
        assert {point.chunk_id for point in store.scroll(scope_a, gen_two)} == {"c2"}
        assert store.scroll(scope_b, gen_one) == []
        assert store.search(scope_b, gen_one, dense, ((1, 1.0),)) == []
        hits = store.search(scope_a, gen_one, dense, ((1, 1.0),))
        assert [hit.chunk_id for hit in hits] == ["c1"]
        assert store.search(scope_a, gen_two, dense, ())[0].chunk_id == "c2"
        assert store.delete(scope_a, [point_id(gen_one, "c1")]) == 1
        assert store.scroll(scope_a, gen_one) == []
        with pytest.raises(VectorStoreError):
            store.ensure_collection(scope_a, 8)
    finally:
        store.close()


def test_reconcile_rebuilds_from_sqlite_and_removes_orphans(
    db: sqlite3.Connection,
    make_kb: Callable[[str], str],
    database_path: Path,
    tmp_path: Path,
) -> None:
    _prepare_extracted(database_path, make_kb, tmp_path, "Rebuild me from SQLite. " * 25)
    qdrant_path = tmp_path / "qdrant"
    embedder = HashingEmbedder(dimensions=8)
    chunker = Chunker(max_chars=120, overlap_chars=0)
    store = QdrantVectorStore(qdrant_path)
    try:
        with Database(database_path).session() as session:
            scope = Scope.desktop("kb-a")
            service = IndexingService(session, store, embedder, chunker=chunker)
            created = service.build_generation(scope)
            active = session.generations(scope).active()
            assert active["id"] == created.generation_id
            original = {
                point.point_id: point for point in store.scroll(scope, created.generation_id)
            }
            assert len(original) == created.chunks > 0
            assert all(point.payload_hash for point in original.values())
    finally:
        store.close()

    shutil.rmtree(qdrant_path)
    reopened = QdrantVectorStore(qdrant_path)
    try:
        with Database(database_path).session() as session:
            scope = Scope.desktop("kb-a")
            service = IndexingService(session, reopened, embedder, chunker=chunker)
            assert reopened.scroll(scope, created.generation_id) == []

            report = service.reconcile(scope)
            assert report.generation_id == created.generation_id
            assert report.expected == created.chunks
            assert report.actual == 0
            assert report.missing == created.chunks
            assert report.orphaned == 0
            assert report.repaired == created.chunks
            assert session.outbox(scope).counts(created.generation_id)["pending"] == created.chunks

            service.drain_generation(scope, created.generation_id)
            rebuilt = {
                point.point_id: point for point in reopened.scroll(scope, created.generation_id)
            }
            assert set(rebuilt) == set(original)
            assert {pid: point.payload_hash for pid, point in rebuilt.items()} == {
                pid: point.payload_hash for pid, point in original.items()
            }

            reopened.upsert(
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
            orphan_report = service.reconcile(scope)
            assert orphan_report.expected == created.chunks
            assert orphan_report.actual == created.chunks + 1
            assert orphan_report.missing == 0
            assert orphan_report.orphaned == 1
            assert orphan_report.repaired == 1
            assert len(reopened.scroll(scope, created.generation_id)) == created.chunks
    finally:
        reopened.close()
