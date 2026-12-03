"""The API as a real process on a real socket (ADR-015).

The Tauri shell does not import the core — it starts it, reads one line of stdout,
and talks HTTP to the port that line names. This test exercises exactly that
contract, so a failure here means the desktop application cannot reach its own
backend.
"""

from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

from indexa.api.__main__ import READY_PREFIX

STARTUP_TIMEOUT = 120


def _environment(token: str, database_path: Path) -> dict[str, str]:
    return {
        **os.environ,
        "INDEXA_API_TOKEN": token,
        "INDEXA_DB_PATH": str(database_path),
        "INDEXA_API_PORT": "0",
    }


def _get(url: str, headers: dict[str, str] | None = None) -> tuple[int, str, bytes]:
    request = urllib.request.Request(url, headers=headers or {})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, response.headers.get("Content-Type", ""), response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.headers.get("Content-Type", ""), error.read()


def _read_ready_line(process: subprocess.Popen[str]) -> str:
    lines: queue.Queue[str] = queue.Queue()

    def pump() -> None:
        assert process.stdout is not None
        for line in process.stdout:
            lines.put(line)

    threading.Thread(target=pump, daemon=True).start()
    return lines.get(timeout=STARTUP_TIMEOUT)


def test_the_process_announces_its_port_and_serves(tmp_path: Path, token: str) -> None:
    process = subprocess.Popen(
        [sys.executable, "-m", "indexa.api"],
        env=_environment(token, tmp_path / "indexa.db"),
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    try:
        line = _read_ready_line(process)
        assert line.startswith(READY_PREFIX)
        port = int(line.strip().split("=", 1)[1])
        assert 0 < port < 65536
        url = f"http://127.0.0.1:{port}/v1/health"

        status, content_type, body = _get(url, {"Authorization": f"Bearer {token}"})
        assert status == 200
        assert content_type.startswith("application/json")
        payload = json.loads(body)
        assert payload["status"] == "ok"
        assert payload["schema_version"] == 1

        status, content_type, body = _get(url)
        assert status == 401
        assert content_type == "application/problem+json"
        assert json.loads(body)["type"] == "urn:indexa:problem:unauthorized"
    finally:
        process.terminate()
        process.wait(timeout=30)


def test_the_process_refuses_to_start_without_a_token(tmp_path: Path) -> None:
    environment = _environment("", tmp_path / "indexa.db")
    environment.pop("INDEXA_API_TOKEN")

    completed = subprocess.run(
        [sys.executable, "-m", "indexa.api"],
        env=environment,
        capture_output=True,
        text=True,
        timeout=STARTUP_TIMEOUT,
        check=False,
    )

    assert completed.returncode == 2
    assert "INDEXA_API_TOKEN" in completed.stderr


def test_the_process_exits_when_the_shell_closes_stdin(tmp_path: Path, token: str) -> None:
    """The graceful half of supervision: close the pipe, the core goes away."""
    environment = _environment(token, tmp_path / "indexa.db")
    environment["INDEXA_SHUTDOWN_ON_STDIN"] = "1"

    process = subprocess.Popen(
        [sys.executable, "-m", "indexa.api"],
        env=environment,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    try:
        line = _read_ready_line(process)
        assert line.startswith(READY_PREFIX)

        assert process.stdin is not None
        process.stdin.close()

        assert process.wait(timeout=STARTUP_TIMEOUT) == 0
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=30)
