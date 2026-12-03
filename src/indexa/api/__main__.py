"""Run the local API as a standalone process (ADR-015).

The Tauri shell starts this module, reads one line of stdout::

    INDEXA_API_READY port=51234

and from then on talks to ``http://127.0.0.1:<port>``. The socket is bound before
the line is printed, so a connect that follows the line cannot be refused; the
line itself is printed after the database has been migrated and audited, so a
health check that follows it cannot fail for readiness.

Everything else the process needs comes from the environment (see
:mod:`indexa.api.config`).
"""

from __future__ import annotations

import contextlib
import socket
import sys
import threading

import uvicorn

from indexa.api.app import create_app
from indexa.api.config import ApiConfig, ConfigError

READY_PREFIX = "INDEXA_API_READY port="


def _exit_when_stdin_closes(server: uvicorn.Server) -> None:
    """Stop the server when the shell closes this process's stdin.

    The shell keeps stdin open for exactly this purpose and closes it to ask for a
    clean shutdown. One read is enough: it returns when a line arrives or when the
    pipe reaches end of file, and either one means "stop". This is the graceful
    half of supervision; the job object covers the case where the shell dies
    without asking (ADR-001).
    """

    def watch() -> None:
        with contextlib.suppress(OSError, ValueError):
            sys.stdin.readline()
        server.should_exit = True

    threading.Thread(target=watch, name="stdin-watch", daemon=True).start()


def _bind(host: str, port: int) -> socket.socket:
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    sock = socket.socket(family, socket.SOCK_STREAM)
    # Deliberately no SO_REUSEADDR: on Windows it lets a second process bind an
    # address already in use, and a port the shell has not named yet has no need
    # for it.
    sock.bind((host, port))
    sock.listen(128)
    return sock


def main() -> int:
    try:
        config = ApiConfig.from_env()
    except ConfigError as error:
        print(f"indexa-api: {error}", file=sys.stderr)
        return 2

    sock = _bind(config.host, config.port)
    bound_port: int = sock.getsockname()[1]
    sock.setblocking(False)

    def announce() -> None:
        print(f"{READY_PREFIX}{bound_port}", flush=True)

    app = create_app(config, on_ready=announce)
    server = uvicorn.Server(
        uvicorn.Config(
            app,
            host=config.host,
            port=bound_port,
            log_level="info",
            access_log=False,
        )
    )
    if config.shutdown_on_stdin:
        _exit_when_stdin_closes(server)
    server.run(sockets=[sock])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
