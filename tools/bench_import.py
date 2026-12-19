"""Measure import throughput and rescan cost for the G4 evidence.

Two measurements from the MVP-0 exit criteria:

* import success on 1,000 documents (target >= 98%);
* a second scan of 10,000 files at <= 10% of the first scan's time.

Run from the repository root:

    uv run python tools/bench_import.py

The script creates its corpus and database in a temporary directory and prints
one JSON document; nothing is written into the repository.
"""

from __future__ import annotations

import argparse
import json
import tempfile
import time
from pathlib import Path

from indexa.domain.scope import Scope
from indexa.ingestion import BlobStore, IngestionService
from indexa.storage import connection as connection_module
from indexa.storage.database import Database
from indexa.storage.migrations import upgrade

TENANT = "local"
PRINCIPAL = "local-user"
KB_ID = "kb-bench"


def _prepare_database(path: Path) -> None:
    connection = connection_module.connect(path)
    try:
        upgrade(connection)
        connection.execute(
            "INSERT INTO tenants (id, name, created_at) VALUES (?, ?, 0)", (TENANT, "Bench")
        )
        connection.execute(
            "INSERT INTO principals (tenant_id, id, kind, display_name, created_at) "
            "VALUES (?, ?, 'user', ?, 0)",
            (TENANT, PRINCIPAL, "Bench"),
        )
        connection.execute(
            "INSERT INTO knowledge_bases (tenant_id, id, name, created_by, created_at) "
            "VALUES (?, ?, ?, ?, 0)",
            (TENANT, KB_ID, "Bench", PRINCIPAL),
        )
    finally:
        connection.close()


def _import(database_path: Path, root: Path):
    with Database(database_path).session() as session:
        service = IngestionService(session, BlobStore(database_path.parent))
        return service.import_path(Scope.desktop(KB_ID), str(root))


def _write_corpus(folder: Path, count: int, *, size: int) -> None:
    for index in range(count):
        target = folder / f"group-{index // 100:02d}" / f"doc-{index:05d}.md"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(f"# Document {index}\n\n" + ("lorem ipsum " * size), encoding="utf-8")


def _measure_import(documents: int, *, size: int) -> dict[str, object]:
    with tempfile.TemporaryDirectory(prefix="indexa-bench-import-") as raw:
        base = Path(raw)
        database_path = base / "indexa.db"
        _prepare_database(database_path)
        corpus = base / "corpus"
        _write_corpus(corpus, documents, size=size)
        started = time.perf_counter()
        report = _import(database_path, corpus)
        elapsed = time.perf_counter() - started
        succeeded = report.scanned - report.failed
        return {
            "documents": documents,
            "scanned": report.scanned,
            "created": report.created,
            "failed": report.failed,
            "success_rate": round(succeeded / report.scanned, 4) if report.scanned else None,
            "seconds": round(elapsed, 3),
            "documents_per_second": round(report.scanned / elapsed, 1) if elapsed else None,
        }


def _measure_rescan(files: int) -> dict[str, object]:
    with tempfile.TemporaryDirectory(prefix="indexa-bench-rescan-") as raw:
        base = Path(raw)
        database_path = base / "indexa.db"
        _prepare_database(database_path)
        corpus = base / "corpus"
        _write_corpus(corpus, files, size=8)
        started = time.perf_counter()
        first = _import(database_path, corpus)
        first_seconds = time.perf_counter() - started
        started = time.perf_counter()
        second = _import(database_path, corpus)
        second_seconds = time.perf_counter() - started
        return {
            "files": files,
            "first_scan_seconds": round(first_seconds, 3),
            "second_scan_seconds": round(second_seconds, 3),
            "second_to_first_ratio": round(second_seconds / first_seconds, 4),
            "first_created": first.created,
            "second_unchanged": second.unchanged,
            "second_created": second.created,
        }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--documents", type=int, default=1_000)
    parser.add_argument("--file-size", type=int, default=40, help="word repetitions per file")
    parser.add_argument("--rescan-files", type=int, default=10_000)
    parser.add_argument("--out", type=Path, default=None)
    arguments = parser.parse_args()

    result = {
        "import": _measure_import(arguments.documents, size=arguments.file_size),
        "rescan": _measure_rescan(arguments.rescan_files),
    }
    text = json.dumps(result, indent=2)
    print(text)
    if arguments.out is not None:
        arguments.out.write_text(text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
