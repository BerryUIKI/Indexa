from __future__ import annotations

import argparse
import json
import os
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import psutil


class RssSampler(threading.Thread):
    def __init__(self, pid: int) -> None:
        super().__init__(daemon=True)
        self.pid = pid
        self.peak = 0
        self._stop_event = threading.Event()

    def run(self) -> None:
        try:
            process = psutil.Process(self.pid)
        except psutil.Error:
            return
        while not self._stop_event.is_set():
            try:
                self.peak = max(self.peak, process.memory_info().rss)
            except psutil.Error:
                break
            self._stop_event.wait(0.05)

    def stop(self) -> None:
        self._stop_event.set()
        self.join(timeout=2)


def fetch(url: str, timeout: float = 1.0) -> dict:
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def wait_ready(proc: subprocess.Popen, port: int, timeout: float) -> float | None:
    started = time.perf_counter()
    while time.perf_counter() - started < timeout:
        if proc.poll() is not None:
            return None
        try:
            fetch(f"http://127.0.0.1:{port}/health", timeout=0.5)
            return time.perf_counter() - started
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError):
            time.sleep(0.05)
    return None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--port", type=int, default=18765)
    parser.add_argument("--timeout", type=float, default=30.0)
    args = parser.parse_args()

    env = {**os.environ, "INDEXA_PORT": str(args.port)}
    proc = subprocess.Popen(
        [str(args.exe)],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    process = psutil.Process(proc.pid)
    sampler = RssSampler(proc.pid)
    sampler.start()
    ready_s = wait_ready(proc, args.port, args.timeout)

    capabilities = None
    capabilities_s = None
    if ready_s is not None:
        started = time.perf_counter()
        try:
            capabilities = fetch(f"http://127.0.0.1:{args.port}/v1/capabilities", timeout=10.0)
        except Exception as exception:  # noqa: BLE001
            capabilities = {"loaded": False, "error": f"{type(exception).__name__}: {exception}"}
        capabilities_s = time.perf_counter() - started

    rss_mb = round(process.memory_info().rss / (1024 * 1024), 1) if proc.poll() is None else None
    process_tree = []
    try:
        process_tree = [child.pid for child in process.children(recursive=True)]
    except psutil.Error:
        pass

    proc.terminate()
    try:
        stdout, stderr = proc.communicate(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()
        stdout, stderr = proc.communicate(timeout=10)
    sampler.stop()
    time.sleep(0.5)

    orphan = False
    for pid in process_tree:
        if psutil.pid_exists(pid):
            orphan = True
    port_closed = True
    try:
        fetch(f"http://127.0.0.1:{args.port}/health", timeout=0.5)
        port_closed = False
    except Exception:  # noqa: BLE001
        port_closed = True

    report = {
        "ready_s": round(ready_s, 3) if ready_s is not None else None,
        "capabilities_s": round(capabilities_s, 3) if capabilities_s is not None else None,
        "capabilities": capabilities,
        "rss_mb_at_ready": rss_mb,
        "peak_rss_mb": round(sampler.peak / (1024 * 1024), 1),
        "process_tree": process_tree,
        "orphan": orphan,
        "port_closed": port_closed,
        "returncode": proc.returncode,
        "stderr_tail": stderr.decode("utf-8", errors="replace")[-1000:],
    }
    print(json.dumps(report, indent=2))
    return 0 if report["ready_s"] is not None and not orphan and port_closed else 1


if __name__ == "__main__":
    raise SystemExit(main())
