#!/usr/bin/env python3
"""S7 spike: SQLite/Qdrant outbox crash consistency.

Uses SQLite (standard library) for documents, chunks, generations, and the
outbox, and Qdrant local mode (qdrant-client) as the derived store.

Commands:
    seed       Create a generation, chunks, and outbox rows.
    worker     Apply outbox rows; optionally crash at an injection point.
    expire     Mark current leases as expired.
    recover    Expire leases, then apply pending rows.
    verify     Compare expected chunk IDs with Qdrant points.
    rebuild    Delete Qdrant local data and rebuild from SQLite.
    dead       Force repeated failures and confirm dead-letter state.

Run with the virtual environment created for this spike:
    .venv/Scripts/python.exe -I s7_outbox.py <command> [options]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import shutil
import sqlite3
import sys
import time
import uuid
from pathlib import Path

from qdrant_client import QdrantClient
from qdrant_client.models import Distance, PointStruct, VectorParams

ROOT = Path(__file__).resolve().parent
DEFAULT_DB = ROOT / "data" / "s7.sqlite"
DEFAULT_QDRANT = ROOT / "data" / "qdrant"
COLLECTION = "kb_test"
GENERATION = "11111111-1111-1111-1111-111111111111"
GENERATION_NS = uuid.UUID(GENERATION)
VECTOR_SIZE = 4

SCHEMA = """
CREATE TABLE IF NOT EXISTS generations (
  id     TEXT PRIMARY KEY,
  kb_id  TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('building', 'active', 'retired'))
) STRICT;

CREATE TABLE IF NOT EXISTS chunks (
  id            TEXT PRIMARY KEY,
  kb_id         TEXT NOT NULL,
  generation_id TEXT NOT NULL,
  doc_id        TEXT NOT NULL,
  text          TEXT NOT NULL,
  FOREIGN KEY (generation_id) REFERENCES generations (id)
) STRICT;

CREATE TABLE IF NOT EXISTS index_outbox (
  id            INTEGER PRIMARY KEY,
  kb_id         TEXT NOT NULL,
  generation_id TEXT NOT NULL,
  op            TEXT NOT NULL CHECK (op IN ('upsert', 'delete', 'drop_collection')),
  chunk_id      TEXT,
  payload_hash  TEXT,
  state         TEXT NOT NULL CHECK (state IN ('pending', 'leased', 'applied', 'dead')),
  attempts      INTEGER NOT NULL DEFAULT 0,
  available_at  INTEGER NOT NULL,
  lease_owner   TEXT,
  lease_until   INTEGER,
  created_at    INTEGER NOT NULL,
  applied_at    INTEGER
) STRICT;
"""


def now() -> int:
    return int(time.time())


def point_id(chunk_id: str) -> str:
    return str(uuid.uuid5(GENERATION_NS, chunk_id))


def vector_for(text: str) -> list[float]:
    digest = hashlib.sha256(text.encode("utf-8")).digest()
    values = [int.from_bytes(digest[i : i + 4], "big") / 2**32 for i in range(0, 16, 4)]
    norm = math.sqrt(sum(value * value for value in values)) or 1.0
    return [value / norm for value in values]


def payload_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def open_db(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(str(path), isolation_level=None)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA foreign_keys=ON")
    connection.executescript(SCHEMA)
    return connection


def open_qdrant(path: Path) -> QdrantClient:
    path.mkdir(parents=True, exist_ok=True)
    client = QdrantClient(path=str(path))
    if not client.collection_exists(COLLECTION):
        client.create_collection(
            collection_name=COLLECTION,
            vectors_config=VectorParams(size=VECTOR_SIZE, distance=Distance.COSINE),
        )
    return client


def reset_paths(db_path: Path, qdrant_path: Path) -> None:
    for suffix in ("", "-wal", "-shm"):
        candidate = Path(str(db_path) + suffix)
        if candidate.exists():
            candidate.unlink()
    if qdrant_path.exists():
        shutil.rmtree(qdrant_path, ignore_errors=True)


def seed(connection: sqlite3.Connection, client: QdrantClient, chunks: int) -> dict:
    connection.execute("BEGIN IMMEDIATE")
    connection.execute("DELETE FROM index_outbox")
    connection.execute("DELETE FROM chunks")
    connection.execute("DELETE FROM generations")
    connection.execute(
        "INSERT INTO generations (id, kb_id, status) VALUES (?, ?, 'active')",
        (GENERATION, "kb-test"),
    )
    for index in range(chunks):
        chunk_id = f"chunk-{index:04d}"
        text = f"chunk {index} for the S7 outbox spike"
        connection.execute(
            "INSERT INTO chunks (id, kb_id, generation_id, doc_id, text) VALUES (?, ?, ?, ?, ?)",
            (chunk_id, "kb-test", GENERATION, "doc-test", text),
        )
        connection.execute(
            """
            INSERT INTO index_outbox
              (kb_id, generation_id, op, chunk_id, payload_hash, state, attempts, available_at, created_at)
            VALUES (?, ?, 'upsert', ?, ?, 'pending', 0, ?, ?)
            """,
            ("kb-test", GENERATION, chunk_id, payload_hash(text), now(), now()),
        )
    connection.execute("COMMIT")
    return {"chunks": chunks, "outbox": chunks, "generation": GENERATION}


def claim(connection: sqlite3.Connection, owner: str, batch: int) -> list[sqlite3.Row]:
    connection.execute("BEGIN IMMEDIATE")
    rows = connection.execute(
        """
        SELECT id, kb_id, generation_id, op, chunk_id, payload_hash, attempts
        FROM index_outbox
        WHERE state = 'pending' AND available_at <= ?
        ORDER BY id
        LIMIT ?
        """,
        (now(), batch),
    ).fetchall()
    if rows:
        ids = [row["id"] for row in rows]
        placeholders = ",".join("?" for _ in ids)
        connection.execute(
            f"""
            UPDATE index_outbox
            SET state = 'leased', lease_owner = ?, lease_until = ?
            WHERE id IN ({placeholders})
            """,
            [owner, now() + 60, *ids],
        )
    connection.execute("COMMIT")
    return rows


def mark_applied(connection: sqlite3.Connection, outbox_id: int) -> None:
    connection.execute(
        """
        UPDATE index_outbox
        SET state = 'applied', applied_at = ?, lease_owner = NULL, lease_until = NULL
        WHERE id = ?
        """,
        (now(), outbox_id),
    )


def mark_failed(
    connection: sqlite3.Connection,
    outbox_id: int,
    attempts: int,
    max_attempts: int,
) -> str:
    next_attempts = attempts + 1
    if next_attempts >= max_attempts:
        connection.execute(
            "UPDATE index_outbox SET state = 'dead', attempts = ?, lease_owner = NULL, lease_until = NULL WHERE id = ?",
            (next_attempts, outbox_id),
        )
        return "dead"
    backoff = min(60, 2 ** next_attempts)
    connection.execute(
        """
        UPDATE index_outbox
        SET state = 'pending', attempts = ?, available_at = ?, lease_owner = NULL, lease_until = NULL
        WHERE id = ?
        """,
        (next_attempts, now() + backoff, outbox_id),
    )
    return "pending"


def apply_row(
    connection: sqlite3.Connection,
    client: QdrantClient,
    row: sqlite3.Row,
    mark: bool,
    fail: bool,
) -> None:
    if fail:
        raise RuntimeError("injected indexing failure")
    if row["op"] != "upsert":
        raise RuntimeError(f"unsupported op in this spike: {row['op']}")
    chunk = connection.execute(
        "SELECT id, kb_id, generation_id, doc_id, text FROM chunks WHERE id = ?",
        (row["chunk_id"],),
    ).fetchone()
    if chunk is None:
        raise RuntimeError(f"missing chunk {row['chunk_id']}")
    client.upsert(
        collection_name=COLLECTION,
        points=[
            PointStruct(
                id=point_id(chunk["id"]),
                vector=vector_for(chunk["text"]),
                payload={
                    "kb_id": chunk["kb_id"],
                    "generation_id": chunk["generation_id"],
                    "doc_id": chunk["doc_id"],
                    "chunk_id": chunk["id"],
                    "payload_hash": payload_hash(chunk["text"]),
                },
            )
        ],
    )
    if mark:
        mark_applied(connection, row["id"])


def run_worker(
    connection: sqlite3.Connection,
    client: QdrantClient,
    batch: int,
    crash: str,
    crash_after: int,
    fail: bool,
    max_attempts: int,
) -> int:
    owner = f"worker-{os.getpid()}"
    applied = 0
    if crash == "before-qdrant":
        os._exit(42)
    while True:
        rows = claim(connection, owner, batch)
        if not rows:
            break
        for index, row in enumerate(rows):
            if crash == "after-qdrant" and index == 0:
                apply_row(connection, client, row, mark=False, fail=False)
                os._exit(42)
            if crash == "mid-batch" and index >= crash_after:
                os._exit(42)
            try:
                apply_row(connection, client, row, mark=True, fail=fail)
                applied += 1
            except Exception:
                state = mark_failed(connection, row["id"], row["attempts"], max_attempts)
                if state == "dead":
                    continue
                raise
        if crash == "mid-batch" and applied >= crash_after:
            os._exit(42)
    return applied


def expire_leases(connection: sqlite3.Connection) -> int:
    cursor = connection.execute(
        "UPDATE index_outbox SET state = 'pending', lease_owner = NULL, lease_until = NULL WHERE state = 'leased'"
    )
    return cursor.rowcount


def outbox_counts(connection: sqlite3.Connection) -> dict:
    rows = connection.execute(
        "SELECT state, COUNT(*) AS count FROM index_outbox GROUP BY state ORDER BY state"
    ).fetchall()
    return {row["state"]: row["count"] for row in rows}


def qdrant_ids(client: QdrantClient) -> set[str]:
    ids: set[str] = set()
    offset = None
    while True:
        records, offset = client.scroll(
            collection_name=COLLECTION,
            limit=512,
            offset=offset,
            with_payload=False,
        )
        ids.update(str(record.id) for record in records)
        if offset is None:
            break
    return ids


def expected_ids(connection: sqlite3.Connection) -> set[str]:
    rows = connection.execute(
        "SELECT id FROM chunks WHERE generation_id = ?",
        (GENERATION,),
    ).fetchall()
    return {point_id(row["id"]) for row in rows}


def verify(connection: sqlite3.Connection, client: QdrantClient) -> dict:
    expected = expected_ids(connection)
    actual = qdrant_ids(client)
    missing = sorted(expected - actual)
    extra = sorted(actual - expected)
    counts = outbox_counts(connection)
    result = {
        "expected": len(expected),
        "actual": len(actual),
        "missing": len(missing),
        "extra": len(extra),
        "outbox": counts,
        "ok": not missing and not extra and counts.get("pending", 0) == 0 and counts.get("leased", 0) == 0,
    }
    print(json.dumps(result, indent=2))
    return result


def command_seed(args: argparse.Namespace) -> None:
    if args.reset:
        reset_paths(args.db, args.qdrant)
    connection = open_db(args.db)
    client = open_qdrant(args.qdrant)
    try:
        print(json.dumps(seed(connection, client, args.chunks), indent=2))
    finally:
        connection.close()
        client.close()


def command_worker(args: argparse.Namespace) -> None:
    connection = open_db(args.db)
    client = open_qdrant(args.qdrant)
    try:
        applied = run_worker(
            connection,
            client,
            args.batch,
            args.crash,
            args.crash_after,
            args.fail,
            args.max_attempts,
        )
        print(json.dumps({"applied": applied, "outbox": outbox_counts(connection)}, indent=2))
    finally:
        connection.close()
        client.close()


def command_expire(args: argparse.Namespace) -> None:
    connection = open_db(args.db)
    try:
        print(json.dumps({"expired": expire_leases(connection), "outbox": outbox_counts(connection)}, indent=2))
    finally:
        connection.close()


def command_recover(args: argparse.Namespace) -> None:
    connection = open_db(args.db)
    client = open_qdrant(args.qdrant)
    try:
        expired = expire_leases(connection)
        applied = run_worker(
            connection,
            client,
            args.batch,
            "none",
            0,
            False,
            args.max_attempts,
        )
        print(json.dumps({"expired": expired, "applied": applied, "outbox": outbox_counts(connection)}, indent=2))
    finally:
        connection.close()
        client.close()


def command_verify(args: argparse.Namespace) -> None:
    connection = open_db(args.db)
    client = open_qdrant(args.qdrant)
    try:
        result = verify(connection, client)
    finally:
        connection.close()
        client.close()
    raise SystemExit(0 if result["ok"] else 1)


def command_rebuild(args: argparse.Namespace) -> None:
    connection = open_db(args.db)
    client = open_qdrant(args.qdrant)
    client.close()
    shutil.rmtree(args.qdrant, ignore_errors=True)
    client = open_qdrant(args.qdrant)
    try:
        empty_points = client.count(collection_name=COLLECTION, exact=True).count
        connection.execute(
            """
            UPDATE index_outbox
            SET state = 'pending', attempts = 0, available_at = ?, applied_at = NULL,
                lease_owner = NULL, lease_until = NULL
            WHERE op = 'upsert'
            """,
            (now(),),
        )
        expired = expire_leases(connection)
        applied = run_worker(connection, client, args.batch, "none", 0, False, args.max_attempts)
        print(
            json.dumps(
                {
                    "empty_points_before_rebuild": empty_points,
                    "expired": expired,
                    "applied": applied,
                    "outbox": outbox_counts(connection),
                },
                indent=2,
            )
        )
    finally:
        connection.close()
        client.close()


def command_dead(args: argparse.Namespace) -> None:
    if args.reset:
        reset_paths(args.db, args.qdrant)
    connection = open_db(args.db)
    client = open_qdrant(args.qdrant)
    try:
        seed(connection, client, args.chunks)
        try:
            run_worker(
                connection,
                client,
                args.batch,
                "none",
                0,
                True,
                1,
            )
        except RuntimeError:
            pass
        print(json.dumps({"outbox": outbox_counts(connection)}, indent=2))
    finally:
        connection.close()
        client.close()


def command_corrupt(args: argparse.Namespace) -> None:
    connection = open_db(args.db)
    client = open_qdrant(args.qdrant)
    try:
        added = 0
        for index in range(args.orphan):
            text = f"orphan point {index}"
            client.upsert(
                collection_name=COLLECTION,
                points=[
                    PointStruct(
                        id=str(uuid.uuid4()),
                        vector=vector_for(text),
                        payload={
                            "kb_id": "kb-test",
                            "generation_id": GENERATION,
                            "doc_id": "orphan-doc",
                            "chunk_id": f"orphan-{index}",
                            "payload_hash": payload_hash(text),
                        },
                    )
                ],
            )
            added += 1
        dropped = 0
        if args.drop:
            for pid in sorted(expected_ids(connection))[: args.drop]:
                client.delete(collection_name=COLLECTION, points_selector=[pid])
                dropped += 1
        print(
            json.dumps(
                {
                    "orphans_added": added,
                    "points_dropped": dropped,
                    "points": client.count(collection_name=COLLECTION, exact=True).count,
                },
                indent=2,
            )
        )
    finally:
        connection.close()
        client.close()


def command_reconcile(args: argparse.Namespace) -> None:
    connection = open_db(args.db)
    client = open_qdrant(args.qdrant)
    try:
        rows = connection.execute(
            "SELECT id, text FROM chunks WHERE generation_id = ?",
            (GENERATION,),
        ).fetchall()
        expected_map = {point_id(row["id"]): row["id"] for row in rows}
        actual = qdrant_ids(client)
        extra = sorted(actual - set(expected_map))
        if extra:
            client.delete(collection_name=COLLECTION, points_selector=extra)
        missing = [
            chunk_id
            for pid, chunk_id in expected_map.items()
            if pid not in actual
        ]
        enqueued = 0
        for chunk_id in missing:
            exists = connection.execute(
                "SELECT 1 FROM index_outbox WHERE chunk_id = ? AND state IN ('pending', 'leased')",
                (chunk_id,),
            ).fetchone()
            if exists:
                continue
            text = connection.execute(
                "SELECT text FROM chunks WHERE id = ?", (chunk_id,)
            ).fetchone()["text"]
            connection.execute(
                """
                INSERT INTO index_outbox
                  (kb_id, generation_id, op, chunk_id, payload_hash, state, attempts, available_at, created_at)
                VALUES (?, ?, 'upsert', ?, ?, 'pending', 0, ?, ?)
                """,
                ("kb-test", GENERATION, chunk_id, payload_hash(text), now(), now()),
            )
            enqueued += 1
        applied = run_worker(connection, client, args.batch, "none", 0, False, args.max_attempts)
        print(
            json.dumps(
                {
                    "removed_orphans": len(extra),
                    "missing": len(missing),
                    "enqueued": enqueued,
                    "applied": applied,
                    "outbox": outbox_counts(connection),
                },
                indent=2,
            )
        )
    finally:
        connection.close()
        client.close()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--qdrant", type=Path, default=DEFAULT_QDRANT)

    sub = parser.add_subparsers(dest="command", required=True)

    seed_parser = sub.add_parser("seed")
    seed_parser.add_argument("--chunks", type=int, default=100)
    seed_parser.add_argument("--reset", action="store_true")
    seed_parser.set_defaults(func=command_seed)

    worker_parser = sub.add_parser("worker")
    worker_parser.add_argument("--batch", type=int, default=10)
    worker_parser.add_argument(
        "--crash",
        choices=["none", "before-qdrant", "after-qdrant", "mid-batch"],
        default="none",
    )
    worker_parser.add_argument("--crash-after", type=int, default=4)
    worker_parser.add_argument("--fail", action="store_true")
    worker_parser.add_argument("--max-attempts", type=int, default=3)
    worker_parser.set_defaults(func=command_worker)

    expire_parser = sub.add_parser("expire")
    expire_parser.set_defaults(func=command_expire)

    recover_parser = sub.add_parser("recover")
    recover_parser.add_argument("--batch", type=int, default=10)
    recover_parser.add_argument("--max-attempts", type=int, default=3)
    recover_parser.set_defaults(func=command_recover)

    verify_parser = sub.add_parser("verify")
    verify_parser.set_defaults(func=command_verify)

    rebuild_parser = sub.add_parser("rebuild")
    rebuild_parser.add_argument("--batch", type=int, default=10)
    rebuild_parser.add_argument("--max-attempts", type=int, default=3)
    rebuild_parser.set_defaults(func=command_rebuild)

    dead_parser = sub.add_parser("dead")
    dead_parser.add_argument("--chunks", type=int, default=3)
    dead_parser.add_argument("--batch", type=int, default=10)
    dead_parser.add_argument("--reset", action="store_true")
    dead_parser.set_defaults(func=command_dead)

    corrupt_parser = sub.add_parser("corrupt")
    corrupt_parser.add_argument("--orphan", type=int, default=0)
    corrupt_parser.add_argument("--drop", type=int, default=0)
    corrupt_parser.set_defaults(func=command_corrupt)

    reconcile_parser = sub.add_parser("reconcile")
    reconcile_parser.add_argument("--batch", type=int, default=10)
    reconcile_parser.add_argument("--max-attempts", type=int, default=3)
    reconcile_parser.set_defaults(func=command_reconcile)

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    args.func(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
