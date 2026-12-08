"""Write points into one collection until the process is killed (spike S6).

The parent starts this, waits for a few batches, then terminates it without
warning — the desktop equivalent of the app dying mid-import. Every batch is
logged before it is applied, so the parent knows what was durable.

    python write_loop.py --path storage/recovery --collection kb-1
"""

from __future__ import annotations

import argparse
import random
import sys
import time
from pathlib import Path

from qdrant_client import QdrantClient, models

DIM = 1024
BATCH = 100


def vector(rng: random.Random) -> list[float]:
    return [rng.random() for _ in range(DIM)]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--path", type=Path, required=True)
    parser.add_argument("--collection", default="kb-1")
    parser.add_argument("--batches", type=int, default=1000)
    parser.add_argument("--seed", type=int, default=20261208)
    arguments = parser.parse_args()

    rng = random.Random(arguments.seed)
    client = QdrantClient(path=str(arguments.path))
    client.create_collection(
        collection_name=arguments.collection,
        vectors_config={"dense": models.VectorParams(size=DIM, distance=models.Distance.COSINE)},
    )

    for batch in range(arguments.batches):
        points = [
            models.PointStruct(
                id=batch * BATCH + offset,
                vector={"dense": vector(rng)},
                payload={"document_id": f"doc-{batch}", "ordinal": batch * BATCH + offset},
            )
            for offset in range(BATCH)
        ]
        client.upsert(arguments.collection, points=points, wait=True)
        # The parent reads this line to learn what was durable before the kill.
        print(f"durable {batch + 1}", flush=True)
        time.sleep(0.02)

    client.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
