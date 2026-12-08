"""Measure Qdrant in local (embedded) mode for the desktop build — spike S6.

The question ADR-003 asks is whether one collection per Knowledge Base is
affordable on a desktop, and whether the embedded engine survives the ways a
desktop process actually dies. Four numbers decide that:

* **per-collection overhead** — resident memory and disk an empty and a loaded
  collection cost, so 100 KBs can be priced;
* **search latency at that scale** — whether query time degrades as the store
  holds more collections;
* **open time** — what the first query pays after launch;
* **crash behaviour** — whether a second process is refused and whether data
  written before a hard kill is readable afterwards without repair.

    python measure.py --collections 100 --points 200 --json out/results.json
"""

from __future__ import annotations

import argparse
import ctypes
import json
import platform
import shutil
import statistics
import subprocess
import sys
import threading
import time
from ctypes import wintypes
from pathlib import Path

import qdrant_client
from qdrant_client import QdrantClient, models

DIM = 1024
SPARSE_SIZE = 30
QUERIES = 200
COLLECTION_PREFIX = "kb-"


def rss_mb() -> float:
    """Current working set of this process, in MB."""
    if sys.platform != "win32":
        import resource

        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024

    class Counters(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("PageFaultCount", wintypes.DWORD),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
        ]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    psapi = ctypes.WinDLL("psapi", use_last_error=True)
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    psapi.GetProcessMemoryInfo.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(Counters),
        wintypes.DWORD,
    ]
    psapi.GetProcessMemoryInfo.restype = wintypes.BOOL

    counters = Counters()
    counters.cb = ctypes.sizeof(counters)
    handle = kernel32.GetCurrentProcess()
    if psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
        return counters.WorkingSetSize / 1e6
    return 0.0


def directory_mb(path: Path) -> float:
    return sum(file.stat().st_size for file in path.rglob("*") if file.is_file()) / 1e6


def dense(rng: object, size: int = DIM) -> list[float]:
    return [rng.random() for _ in range(size)]


def sparse(rng: object) -> models.SparseVector:
    indices = sorted(rng.sample(range(100_000), SPARSE_SIZE))
    values = [rng.random() for _ in indices]
    return models.SparseVector(indices=indices, values=values)


def create(client: QdrantClient, name: str) -> None:
    # No payload index: the embedded engine warns that indexes "have no effect
    # in the local Qdrant", and creating one per collection is what made this
    # measurement spend minutes in the creation stage.
    client.create_collection(
        collection_name=name,
        vectors_config={
            "dense": models.VectorParams(size=DIM, distance=models.Distance.COSINE)
        },
        sparse_vectors_config={"sparse": models.SparseVectorParams()},
    )


def fill(client: QdrantClient, name: str, points: int, rng: object) -> None:
    client.upsert(
        name,
        points=[
            models.PointStruct(
                id=index,
                vector={"dense": dense(rng), "sparse": sparse(rng)},
                payload={"document_id": f"doc-{index // 10}", "ordinal": index},
            )
            for index in range(points)
        ],
        wait=True,
    )


def one_query(client: QdrantClient, name: str, rng: object) -> float:
    started = time.perf_counter()
    client.query_points(
        collection_name=name,
        query=dense(rng),
        using="dense",
        limit=10,
        with_payload=False,
    )
    return time.perf_counter() - started


def percentiles(samples: list[float]) -> dict[str, float]:
    ordered = sorted(samples)
    return {
        "p50_ms": statistics.median(ordered) * 1000,
        "p95_ms": ordered[int(len(ordered) * 0.95) - 1] * 1000,
        "max_ms": ordered[-1] * 1000,
        "mean_ms": statistics.fmean(ordered) * 1000,
    }


def overhead(client: QdrantClient, path: Path, collections: int, points: int, rng: object) -> dict:
    baseline_rss, baseline_disk = rss_mb(), directory_mb(path)
    stages = []
    create_started = time.perf_counter()
    for index in range(collections):
        create(client, f"{COLLECTION_PREFIX}{index}")
        if (index + 1) % 10 == 0 or index == 0:
            stages.append(
                {
                    "collections": index + 1,
                    "empty_rss_mb": rss_mb(),
                    "empty_disk_mb": directory_mb(path),
                }
            )
    create_seconds = time.perf_counter() - create_started
    empty_rss, empty_disk = rss_mb(), directory_mb(path)

    fill_started = time.perf_counter()
    for index in range(collections):
        fill(client, f"{COLLECTION_PREFIX}{index}", points, rng)
    fill_seconds = time.perf_counter() - fill_started
    loaded_rss, loaded_disk = rss_mb(), directory_mb(path)

    for stage in stages:
        stage["empty_rss_per_collection_mb"] = (stage["empty_rss_mb"] - baseline_rss) / stage[
            "collections"
        ]
        stage["empty_disk_per_collection_mb"] = (stage["empty_disk_mb"] - baseline_disk) / stage[
            "collections"
        ]

    return {
        "baseline_rss_mb": baseline_rss,
        "baseline_disk_mb": baseline_disk,
        "empty_rss_mb": empty_rss,
        "empty_disk_mb": empty_disk,
        "loaded_rss_mb": loaded_rss,
        "loaded_disk_mb": loaded_disk,
        "empty_rss_per_collection_mb": (empty_rss - baseline_rss) / collections,
        "empty_disk_per_collection_mb": (empty_disk - baseline_disk) / collections,
        "create_seconds": create_seconds,
        "create_ms_per_collection": create_seconds / collections * 1000,
        "fill_seconds": fill_seconds,
        "points_per_second": collections * points / fill_seconds,
        "points_per_collection": points,
        "loaded_rss_per_collection_mb": (loaded_rss - baseline_rss) / collections,
        "loaded_disk_per_collection_mb": (loaded_disk - baseline_disk) / collections,
        "loaded_bytes_per_point": (loaded_disk - empty_disk) * 1e6 / (collections * points),
        "stages": stages,
    }


def latency_at_scale(client: QdrantClient, collections: int, rng: object) -> dict:
    samples = [one_query(client, f"{COLLECTION_PREFIX}{index % collections}", rng) for index in range(QUERIES)]
    return {"collections": collections, **percentiles(samples)}


def concurrency(client: QdrantClient, collections: int, seconds: float, rng: object) -> dict:
    stop = threading.Event()
    counters = {"read": 0, "write": 0, "read_errors": 0, "write_errors": 0}
    errors: list[str] = []
    lock = threading.Lock()

    def reader(index: int) -> None:
        while not stop.is_set():
            try:
                one_query(client, f"{COLLECTION_PREFIX}{index % collections}", rng)
                with lock:
                    counters["read"] += 1
            except Exception as error:  # noqa: BLE001 - recorded, not handled
                with lock:
                    counters["read_errors"] += 1
                    if len(errors) < 5:
                        errors.append(f"read: {type(error).__name__}: {error}")

    def writer(index: int) -> None:
        offset = 0
        while not stop.is_set():
            name = f"{COLLECTION_PREFIX}{index % collections}"
            try:
                client.upsert(
                    name,
                    points=[
                        models.PointStruct(
                            id=10_000 + offset,
                            vector={"dense": dense(rng), "sparse": sparse(rng)},
                            payload={"document_id": "concurrent", "ordinal": offset},
                        )
                    ],
                    wait=True,
                )
                offset += 1
                with lock:
                    counters["write"] += 1
            except Exception as error:  # noqa: BLE001
                with lock:
                    counters["write_errors"] += 1
                    if len(errors) < 5:
                        errors.append(f"write: {type(error).__name__}: {error}")

    threads = [
        threading.Thread(target=reader, args=(0,), daemon=True),
        threading.Thread(target=reader, args=(1,), daemon=True),
        threading.Thread(target=writer, args=(2,), daemon=True),
        threading.Thread(target=writer, args=(3,), daemon=True),
    ]
    for thread in threads:
        thread.start()
    time.sleep(seconds)
    stop.set()
    for thread in threads:
        thread.join(timeout=5)
    return {"seconds": seconds, **counters, "errors": errors}


def second_process(path: Path) -> dict:
    child = subprocess.run(
        [
            sys.executable,
            "-c",
            "from qdrant_client import QdrantClient; QdrantClient(path=r'%s')" % path,
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    message = (child.stderr or child.stdout).strip().splitlines()
    return {
        "exit_code": child.returncode,
        "message": message[-1] if message else "",
    }


def recovery(path: Path, batches: int, seed: int) -> dict:
    if path.exists():
        shutil.rmtree(path)
    writer = subprocess.Popen(
        [
            sys.executable,
            str(Path(__file__).with_name("write_loop.py")),
            "--path",
            str(path),
            "--batches",
            str(batches),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    durable = 0
    started = time.perf_counter()
    deadline = time.time() + 300
    assert writer.stdout is not None
    while time.time() < deadline:
        line = writer.stdout.readline()
        if not line:
            break
        if line.startswith("durable"):
            durable = int(line.split()[1])
            if durable >= batches:
                break
    elapsed = time.perf_counter() - started
    # Hard kill: no cleanup, no flush, no chance to close the store.
    writer.kill()
    writer.wait(timeout=30)

    client = QdrantClient(path=str(path))
    count = client.count("kb-1", exact=True).count
    query_ms = one_query(client, "kb-1", __import__("random").Random(seed))
    info = client.get_collection("kb-1")
    client.close()

    return {
        "durable_batches": durable,
        "durable_points": durable * 100,
        "seconds_to_write": elapsed,
        "points_per_second": durable * 100 / elapsed if elapsed else 0.0,
        "points_after_recovery": count,
        "lost_points": durable * 100 - count,
        "query_after_recovery_ms": query_ms * 1000,
        "status": info.status,
        "points_count": info.points_count,
    }


def snapshots(client: QdrantClient) -> dict:
    try:
        result = client.create_snapshot(collection_name=f"{COLLECTION_PREFIX}0")
        return {"supported": True, "snapshot": getattr(result, "name", str(result))}
    except Exception as error:  # noqa: BLE001 - the answer is the finding
        return {"supported": False, "error": f"{type(error).__name__}: {error}"}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--collections", type=int, default=100)
    parser.add_argument("--points", type=int, default=20)
    parser.add_argument("--concurrency-seconds", type=float, default=6.0)
    parser.add_argument("--recovery-batches", type=int, default=15)
    parser.add_argument("--work", type=Path, default=Path("storage"))
    parser.add_argument("--json", type=Path)
    arguments = parser.parse_args()

    import importlib.metadata
    import os
    import random

    rng = random.Random(20261208)
    package_version = importlib.metadata.version("qdrant-client")

    work = arguments.work.resolve()
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)

    results: dict[str, object] = {
        "environment": {
            "os": platform.platform(),
            "python": platform.python_version(),
            "processor": platform.processor(),
            "cpython_cores": os.cpu_count(),
            "qdrant_client": package_version,
            "mode": "embedded (QdrantClient(path=...))",
        },
        "collections": arguments.collections,
    }

    open_started = time.perf_counter()
    client = QdrantClient(path=str(work))
    results["open_empty_ms"] = (time.perf_counter() - open_started) * 1000

    print(f"overhead: {arguments.collections} collections, {arguments.points} points each")
    results["overhead"] = overhead(client, work, arguments.collections, arguments.points, rng)

    stages = sorted({1, min(10, arguments.collections), min(50, arguments.collections), arguments.collections})
    print("latency:", ", ".join(str(stage) for stage in stages))
    results["latency"] = [latency_at_scale(client, stage, rng) for stage in stages]

    client.close()
    open_started = time.perf_counter()
    client = QdrantClient(path=str(work))
    results["open_loaded_ms"] = (time.perf_counter() - open_started) * 1000

    print("concurrency")
    results["concurrency"] = concurrency(
        client, arguments.collections, arguments.concurrency_seconds, rng
    )
    results["snapshots"] = snapshots(client)
    results["second_process"] = second_process(work)
    client.close()

    print("recovery")
    results["recovery"] = recovery(work / "recovery", arguments.recovery_batches, 20261208)

    if arguments.json:
        arguments.json.parent.mkdir(parents=True, exist_ok=True)
        arguments.json.write_text(
            json.dumps(results, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        print(f"wrote {arguments.json}")

    print(json.dumps(results, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
