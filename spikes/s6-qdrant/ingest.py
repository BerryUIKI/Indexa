"""Measure local-mode ingest throughput against upsert batch size (spike S6).

The main run wrote 20 points per call and reached about 7 points/s, which would
make a 100k-chunk index a four-hour job. Before treating that as a property of
the engine, measure whether it is a property of the call size: the store flushes
on every ``wait=True`` upsert, so larger batches should amortise the flush.

    python ingest.py --json out/ingest.json
"""

from __future__ import annotations

import argparse
import importlib.metadata
import json
import random
import shutil
import sys
import time
from pathlib import Path

from qdrant_client import QdrantClient, models

DIM = 1024
TOTAL = 1000
BATCHES = (10, 50, 100, 250)


def point(identifier: int, rng: random.Random, document: str) -> models.PointStruct:
    return models.PointStruct(
        id=identifier,
        vector={"dense": [rng.random() for _ in range(DIM)]},
        payload={"document_id": document, "ordinal": identifier},
    )


def run_batch(path: Path, batch: int, total: int, seed: int) -> dict:
    if path.exists():
        shutil.rmtree(path)
    path.mkdir(parents=True)
    rng = random.Random(seed)
    client = QdrantClient(path=str(path))
    client.create_collection(
        collection_name="kb-1",
        vectors_config={"dense": models.VectorParams(size=DIM, distance=models.Distance.COSINE)},
    )

    started = time.perf_counter()
    for offset in range(0, total, batch):
        client.upsert(
            "kb-1",
            points=[
                point(offset + index, rng, f"doc-{(offset + index) // 10}")
                for index in range(min(batch, total - offset))
            ],
            wait=True,
        )
    elapsed = time.perf_counter() - started
    client.close()
    return {
        "batch": batch,
        "points": total,
        "seconds": elapsed,
        "points_per_second": total / elapsed,
        "ms_per_batch": elapsed / (total / batch) * 1000,
        "hours_per_100k": 100_000 / (total / elapsed) / 3600,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, default=Path("storage/ingest"))
    parser.add_argument("--total", type=int, default=TOTAL)
    parser.add_argument("--json", type=Path)
    arguments = parser.parse_args()

    results = []
    for batch in BATCHES:
        record = run_batch(arguments.work / f"b{batch}", batch, arguments.total, 20261208)
        results.append(record)
        print(
            f"batch {batch:>4}: {record['points_per_second']:6.1f} points/s  "
            f"{record['ms_per_batch']:7.1f} ms/call  "
            f"{record['hours_per_100k']:5.1f} h per 100k"
        )

    if arguments.json:
        arguments.json.parent.mkdir(parents=True, exist_ok=True)
        payload = {"qdrant_client": importlib.metadata.version("qdrant-client"), "results": results}
        arguments.json.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
        )
        print(f"wrote {arguments.json}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
