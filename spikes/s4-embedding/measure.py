"""Measure BGE-M3 dense embeddings on CPU (spike S4).

What is measured, and why each number decides something:

* artifact size on disk — the installer budget excludes models, so the model is a
  separate download and its size is a product number, not a build number;
* cold load time and resident memory — what the first query pays after launch;
* encode latency at 128/256/512 tokens and batch 1/8/32 — the indexing rate and
  the query-side floor of LAT-1;
* the graph's inputs and outputs — whether one forward pass can serve dense and
  sparse retrieval, which decides the shape of the ``Embedder`` port.

Pooling is CLS + L2 normalisation, which is what BGE-M3's own configuration
specifies (``1_Pooling/config.json``: ``pooling_mode_cls_token``). Doing it here
rather than in the graph keeps the measurement honest about what the model file
does and does not contain.

    python measure.py --models models --repeats 5 --json out/results.json
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import statistics
import sys
import time
from pathlib import Path

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

# Sizes that a chunker in this product actually produces: a 512-token window is
# the ceiling, 256 the default for prose, and 32 a query.
LENGTHS = (32, 64, 128, 256, 512)
BATCHES = (1, 8, 32)

PROBE = (
    "Indexa is a local-first AI knowledge workspace. It indexes the documents you "
    "already own, retrieves across them with hybrid search, and answers with "
    "citations. "
)


def build_text(length: int, tokenizer: Tokenizer) -> str:
    """A text that tokenizes to exactly ``length`` ids including special tokens."""
    text = (PROBE * 40).strip()
    ids = tokenizer.encode(text).ids
    if len(ids) < length:
        raise SystemExit(f"probe text is only {len(ids)} tokens")
    # Trim by characters until the token count falls to the target, then pad back
    # up one character at a time. Slow, but exact and run once.
    low, high = 0, len(text)
    while low < high:
        middle = (low + high) // 2
        if len(tokenizer.encode(text[:middle]).ids) >= length:
            high = middle
        else:
            low = middle + 1
    return text[:low]


def encode(
    session: ort.InferenceSession,
    tokenizer: Tokenizer,
    texts: list[str],
    length: int,
    pooling: str = "cls",
) -> tuple[np.ndarray, float]:
    encoded = tokenizer.encode_batch(texts)
    width = max(len(item.ids) for item in encoded)
    width = min(width, length)
    ids = np.zeros((len(texts), width), dtype=np.int64)
    mask = np.zeros((len(texts), width), dtype=np.int64)
    for row, item in enumerate(encoded):
        cut = item.ids[:width]
        ids[row, : len(cut)] = cut
        mask[row, : len(cut)] = 1

    inputs = {name: ids for name in ("input_ids",) if name in {i.name for i in session.get_inputs()}}
    if "attention_mask" in {i.name for i in session.get_inputs()}:
        inputs["attention_mask"] = mask
    if "token_type_ids" in {i.name for i in session.get_inputs()}:
        inputs["token_type_ids"] = np.zeros_like(ids)

    started = time.perf_counter()
    outputs = session.run(None, inputs)
    elapsed = time.perf_counter() - started

    hidden = outputs[0]
    if pooling == "mean":
        weights = mask[:, :, None].astype(np.float32)
        dense = (hidden * weights).sum(axis=1) / np.clip(weights.sum(axis=1), 1e-9, None)
    else:
        # [batch, seq, hidden]; CLS token.
        dense = hidden[:, 0, :].astype(np.float32)
    dense /= np.linalg.norm(dense, axis=1, keepdims=True) + 1e-12
    return dense, elapsed


def peak_rss_mb() -> float | None:
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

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

        # Without explicit prototypes the pseudo-handle is truncated to 32 bits
        # and the call fails silently, returning zeroed counters.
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
            return counters.PeakWorkingSetSize / 1e6
        return None
    try:
        import resource

        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
    except ImportError:
        return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", type=Path, default=Path("models"))
    parser.add_argument("--model", default="model_int8.onnx", help="graph file inside --models")
    parser.add_argument("--pooling", choices=("cls", "mean"), default="cls")
    parser.add_argument("--threads", type=int, default=os.cpu_count())
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--json", type=Path)
    arguments = parser.parse_args()

    model_path = arguments.models / arguments.model
    tokenizer_path = arguments.models / "tokenizer.json"
    for path in (model_path, tokenizer_path):
        if not path.exists():
            raise SystemExit(f"missing {path}; run fetch_artifacts.py first")

    tokenizer = Tokenizer.from_file(str(tokenizer_path))
    # The export carries no post-processor, so padding and special tokens are ours.
    tokenizer.no_truncation()
    tokenizer.enable_truncation(max_length=512)

    options = ort.SessionOptions()
    options.intra_op_num_threads = arguments.threads
    options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL

    started = time.perf_counter()
    session = ort.InferenceSession(str(model_path), options, providers=["CPUExecutionProvider"])
    load_seconds = time.perf_counter() - started

    graph = {
        "inputs": [f"{i.name}:{i.type}" for i in session.get_inputs()],
        "outputs": [f"{o.name}:{o.shape}" for o in session.get_outputs()],
    }
    print("graph:", json.dumps(graph, indent=2))
    resident_after_load = peak_rss_mb()

    results: dict[str, object] = {
        "environment": {
            "os": platform.platform(),
            "cpu": platform.processor() or os.environ.get("PROCESSOR_IDENTIFIER", ""),
            "cores": os.cpu_count(),
            "threads": arguments.threads,
            "python": platform.python_version(),
            "onnxruntime": ort.__version__,
            "numpy": np.__version__,
        },
        "artifacts": {
            path.name: path.stat().st_size for path in sorted(arguments.models.iterdir()) if path.is_file()
        },
        "graph": graph,
        "load_seconds": load_seconds,
        "model": arguments.model,
        "pooling": arguments.pooling,
        "rss_after_load_mb": resident_after_load,
        "measurements": [],
    }
    print(f"load: {load_seconds:.2f}s")

    for length in LENGTHS:
        text = build_text(length, tokenizer)
        actual = len(tokenizer.encode(text).ids)
        for batch in BATCHES:
            texts = [text] * batch
            encode(session, tokenizer, texts, length, arguments.pooling)  # warm up
            samples = []
            for _ in range(arguments.repeats):
                _, elapsed = encode(session, tokenizer, texts, length, arguments.pooling)
                samples.append(elapsed)
            median = statistics.median(samples)
            per_chunk = batch / median
            record = {
                "tokens": actual,
                "batch": batch,
                "median_seconds": median,
                "min_seconds": min(samples),
                "max_seconds": max(samples),
                "chunks_per_second": per_chunk,
                "ms_per_chunk": median / batch * 1000,
                # What 100k chunks would cost at this setting, in hours.
                "hours_per_100k_chunks": 100_000 / per_chunk / 3600,
            }
            record["peak_rss_mb_so_far"] = peak_rss_mb()
            results["measurements"].append(record)
            print(
                f"{actual:>4} tokens x {batch:>2}: {median * 1000:8.1f} ms  "
                f"{per_chunk:6.1f} chunks/s  "
                f"{record['ms_per_chunk']:7.1f} ms/chunk  "
                f"{record['hours_per_100k_chunks']:6.1f} h/100k"
            )

    results["peak_rss_mb"] = peak_rss_mb()
    peak = results["peak_rss_mb"]
    if peak:
        print(f"peak RSS: {peak:.0f} MB")

    if arguments.json:
        arguments.json.parent.mkdir(parents=True, exist_ok=True)
        arguments.json.write_text(
            json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
        )
        print(f"wrote {arguments.json}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
