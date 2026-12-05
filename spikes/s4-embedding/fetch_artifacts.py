"""Download the BGE-M3 ONNX artifacts for the S4 spike.

The spike has to be reproducible on a machine with an ordinary link, and a single
HTTP connection to either Hugging Face or its mirror tops out around 0.4 MB/s
here. The weights are 542 MB, so the download is issued as parallel range
requests against one file, which the CDN serves independently.

Standard library only: no tooling needs installing before the model arrives.

    python fetch_artifacts.py --preset bge-m3
    python fetch_artifacts.py --preset bge-small-zh
"""

from __future__ import annotations

import argparse
import hashlib
import sys
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

PRESETS = {
    # The candidate: BAAI's BGE-M3, quantised by the Xenova export.
    "bge-m3": (
        "Xenova/bge-m3",
        {
            "onnx/model_int8.onnx": 568_456_694,
            "config.json": 770,
            "tokenizer.json": 17_082_821,
            "tokenizer_config.json": 1_173,
            "special_tokens_map.json": 964,
            "sentencepiece.bpe.model": 5_069_051,
        },
    ),
    # A reference point for the fallback: 24M parameters instead of 568M.
    "bge-small-zh": (
        "Xenova/bge-small-zh-v1.5",
        {
            "onnx/model_int8.onnx": 23_903_394,
            "config.json": 716,
            "tokenizer.json": 439_125,
            "tokenizer_config.json": 367,
            "special_tokens_map.json": 125,
        },
    ),
}

REVISION = "main"
DEFAULT_HOST = "https://hf-mirror.com"

CHUNK = 8 * 1024 * 1024
WORKERS = 12
RETRIES = 4
# The mirror's redirect target rejects the default urllib agent with a 403.
USER_AGENT = "Mozilla/5.0 (S4 spike; model fetch)"


def _fetch_range(url: str, start: int, end: int) -> bytes:
    request = urllib.request.Request(
        url, headers={"Range": f"bytes={start}-{end}", "User-Agent": USER_AGENT}
    )
    last: Exception | None = None
    for attempt in range(RETRIES):
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                data = response.read()
            if len(data) == end - start + 1:
                return data
            last = OSError(f"short read at {start}: {len(data)} of {end - start + 1}")
        except Exception as error:  # noqa: BLE001 - retried, then reported
            last = error
        time.sleep(1.5 * (attempt + 1))
    raise OSError(f"range {start}-{end} failed: {last}")


def download(base: str, repo_path: str, expected: int, dest: Path) -> None:
    if dest.exists() and dest.stat().st_size == expected:
        print(f"  {dest.name}: present ({expected:,} bytes)")
        return

    url = base + repo_path
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + ".part")

    # Some CDN responses refuse a ranged request for a tiny object; one request
    # is cheaper than one range anyway.
    if expected <= CHUNK:
        started = time.monotonic()
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(request, timeout=120) as response:
            data = response.read()
        if len(data) != expected:
            raise SystemExit(f"{dest.name}: expected {expected} bytes, got {len(data)}")
        part.write_bytes(data)
        part.replace(dest)
        print(f"  {dest.name}: {expected / 1e6:.1f} MB in {time.monotonic() - started:.1f}s")
        return

    part.write_bytes(b"")
    with part.open("r+b") as handle:
        handle.truncate(expected)

    ranges = [(start, min(start + CHUNK, expected) - 1) for start in range(0, expected, CHUNK)]
    done = 0
    lock = threading.Lock()
    started = time.monotonic()

    def work(bounds: tuple[int, int]) -> None:
        nonlocal done
        start, end = bounds
        data = _fetch_range(url, start, end)
        with lock:
            with part.open("r+b") as handle:
                handle.seek(start)
                handle.write(data)
            done += len(data)
            if done % (64 * CHUNK) < CHUNK:
                rate = done / 1e6 / max(time.monotonic() - started, 1e-9)
                print(f"  {dest.name}: {done / 1e6:.0f}/{expected / 1e6:.0f} MB, {rate:.1f} MB/s")

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        list(pool.map(work, ranges))

    size = part.stat().st_size
    if size != expected:
        raise SystemExit(f"{dest.name}: expected {expected} bytes, wrote {size}")
    part.replace(dest)
    rate = expected / 1e6 / max(time.monotonic() - started, 1e-9)
    print(f"  {dest.name}: {expected / 1e6:.0f} MB in {time.monotonic() - started:.0f}s, {rate:.1f} MB/s")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preset", choices=sorted(PRESETS), default="bge-m3")
    parser.add_argument("--dest", type=Path, help="defaults to models/<preset>")
    parser.add_argument("--host", default=DEFAULT_HOST)
    arguments = parser.parse_args()

    repo, artifacts = PRESETS[arguments.preset]
    dest = arguments.dest or Path("models") / arguments.preset
    base = f"{arguments.host}/{repo}/resolve/{REVISION}/"

    dest.mkdir(parents=True, exist_ok=True)
    for repo_path, expected in artifacts.items():
        download(base, repo_path, expected, dest / Path(repo_path).name)

    total = 0
    print("\nartifacts:")
    for repo_path in artifacts:
        path = dest / Path(repo_path).name
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        total += path.stat().st_size
        print(f"  {path.name:<28} {path.stat().st_size / 1e6:9.1f} MB  sha256 {digest}")
    print(f"  {'total':<28} {total / 1e6:9.1f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
