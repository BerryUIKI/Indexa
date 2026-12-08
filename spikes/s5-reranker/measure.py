"""Measure BGE-reranker-v2-m3 on CPU (spike S5).

S5 asks whether a cross-encoder rerank fits inside LAT-1. The reranker is not
an embedding model: it scores a (query, passage) pair in one forward pass, so
the cost of a rerank is the cost of one pass times the number of candidates.
Top-50 is the candidate count the budget assumes.

What is measured:

* artifact size, cold load time, resident memory — the same product numbers as
  S4, because a second ONNX model has to fit beside the embedder;
* per-pair latency at passage lengths a chunker produces (128, 256, 512) and
  batch sizes 1, 8, 32 — the rerank cost at each candidate count;
* the projected wall time for reranking 50 candidates, which is the number the
  LAT-1 decision needs.

The score itself is reported raw (a logit per pair) but not judged: whether
reranking improves CIT-2 needs retrieved candidates, which the G4 pipeline
produces.

    python measure.py --models models/bge-reranker-v2-m3 --json out/results.json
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

# Passage lengths that a chunker actually produces, in tokens.
LENGTHS = (128, 256, 512)
BATCHES = (1, 8, 32)
CANDIDATES = 50

QUERY = "What are the ownership rules that make Rust memory safe without a garbage collector?"

PROBE = (
    "Rust takes a different strategy: memory is released automatically when the "
    "variable that owns it goes out of scope. Each value has a single owner, and "
    "the value is dropped when the owner leaves scope. "
)


def passage(length: int, tokenizer: Tokenizer) -> str:
    """A passage that tokenizes close to ``length`` ids, truncated by characters."""
    text = (PROBE * 40).strip()
    low, high = 0, len(text)
    while low < high:
        middle = (low + high) // 2
        if len(tokenizer.encode(text[:middle]).ids) >= length - 3:
            high = middle
        else:
            low = middle + 1
    return text[:low]


def pair_ids(tokenizer: Tokenizer, query: str, text: str, limit: int = 512) -> list[int]:
    encoded = tokenizer.encode(query, text)
    return encoded.ids[:limit]


def score(
    session: ort.InferenceSession, tokenizer: Tokenizer, query: str, texts: list[str], limit: int
) -> tuple[np.ndarray, float]:
    rows = [pair_ids(tokenizer, query, text, limit) for text in texts]
    width = max(len(row) for row in rows)
    ids = np.zeros((len(rows), width), dtype=np.int64)
    mask = np.zeros((len(rows), width), dtype=np.int64)
    for index, row in enumerate(rows):
        ids[index, : len(row)] = row
        mask[index, : len(row)] = 1

    names = {item.name for item in session.get_inputs()}
    inputs: dict[str, np.ndarray] = {}
    if "input_ids" in names:
        inputs["input_ids"] = ids
    if "attention_mask" in names:
        inputs["attention_mask"] = mask
    if "token_type_ids" in names:
        inputs["token_type_ids"] = np.zeros_like(ids)

    started = time.perf_counter()
    outputs = session.run(None, inputs)
    elapsed = time.perf_counter() - started
    return np.asarray(outputs[0]), elapsed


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
    parser.add_argument("--models", type=Path, default=Path("models/bge-reranker-v2-m3"))
    parser.add_argument("--model", default="model_int8.onnx")
    parser.add_argument("--threads", type=int, default=os.cpu_count())
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--json", type=Path)
    arguments = parser.parse_args()

    model_path = arguments.models / arguments.model
    tokenizer_path = arguments.models / "tokenizer.json"
    for path in (model_path, tokenizer_path):
        if not path.exists():
            raise SystemExit(f"missing {path}; run fetch_artifacts.py first")

    tokenizer = Tokenizer.from_file(str(tokenizer_path))
    tokenizer.no_truncation()

    options = ort.SessionOptions()
    options.intra_op_num_threads = arguments.threads
    options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL

    started = time.perf_counter()
    session = ort.InferenceSession(str(model_path), options, providers=["CPUExecutionProvider"])
    load_seconds = time.perf_counter() - started

    graph = {
        "inputs": [f"{item.name}:{item.type}" for item in session.get_inputs()],
        "outputs": [f"{item.name}:{item.shape}" for item in session.get_outputs()],
    }
    print("graph:", json.dumps(graph, indent=2))
    rss_after_load = peak_rss_mb()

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
            path.name: path.stat().st_size
            for path in sorted(arguments.models.iterdir())
            if path.is_file()
        },
        "graph": graph,
        "model": arguments.model,
        "load_seconds": load_seconds,
        "rss_after_load_mb": rss_after_load,
        "candidates": CANDIDATES,
        "measurements": [],
    }
    print(f"load: {load_seconds:.2f}s")

    for length in LENGTHS:
        text = passage(length, tokenizer)
        actual = len(pair_ids(tokenizer, QUERY, text)) - 3
        for batch in BATCHES:
            texts = [text] * batch
            # Two warm-up passes: one forward pass at a new shape still pays
            # allocation and thread-pool spin-up, which otherwise lands in the
            # first timed repeat and inflates it by more than the model costs.
            score(session, tokenizer, QUERY, texts, 512)
            score(session, tokenizer, QUERY, texts, 512)
            samples = []
            for _ in range(arguments.repeats):
                _, elapsed = score(session, tokenizer, QUERY, texts, 512)
                samples.append(elapsed)
            median = statistics.median(samples)
            per_pair_ms = median / batch * 1000
            record = {
                "passage_tokens": actual,
                "batch": batch,
                "median_seconds": median,
                "ms_per_pair": per_pair_ms,
                "pairs_per_second": batch / median,
                "top_50_seconds": CANDIDATES * per_pair_ms / 1000,
                "peak_rss_mb_so_far": peak_rss_mb(),
            }
            results["measurements"].append(record)
            print(
                f"{actual:>4} passage tokens x {batch:>2}: {median * 1000:8.1f} ms  "
                f"{per_pair_ms:7.1f} ms/pair  top-50: {record['top_50_seconds']:6.1f} s"
            )

    results["peak_rss_mb"] = peak_rss_mb()

    if arguments.json:
        arguments.json.parent.mkdir(parents=True, exist_ok=True)
        arguments.json.write_text(
            json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
        )
        print(f"wrote {arguments.json}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
