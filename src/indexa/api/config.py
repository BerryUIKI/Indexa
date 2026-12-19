"""Runtime configuration for the local API (ADR-015).

Every value arrives from the environment. There is no configuration file and no
default token: a process that cannot read one refuses to start, because the
alternative is a loopback API that anyone on the machine can use.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

TOKEN_ENV = "INDEXA_API_TOKEN"
DB_PATH_ENV = "INDEXA_DB_PATH"
HOST_ENV = "INDEXA_API_HOST"
PORT_ENV = "INDEXA_API_PORT"
SHUTDOWN_ON_STDIN_ENV = "INDEXA_SHUTDOWN_ON_STDIN"
MODEL_DIR_ENV = "INDEXA_MODEL_DIR"

# A 32-character token is 128 bits of a hexadecimal or base64url encoding — short
# enough to pass on a command line by accident, long enough that guessing is not
# a threat. The shell generates it with ``secrets.token_urlsafe(32)``.
MINIMUM_TOKEN_LENGTH = 32

# ADR-015: the core binds loopback only. Server Edition will add a remote mode
# under its own decision; nothing here exposes one.
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})


class ConfigError(RuntimeError):
    """Raised when the process cannot be configured safely."""


@dataclass(frozen=True, slots=True)
class ApiConfig:
    """Everything the API needs to start."""

    token: str
    db_path: Path
    host: str = "127.0.0.1"
    port: int = 0
    # The shell pipes our stdin and closes it to ask for a clean exit. Opt-in,
    # because a process whose stdin is /dev/null would otherwise exit at once.
    shutdown_on_stdin: bool = False
    # Optional directory holding BGE-M3 ONNX artifacts (S4). When unset, the
    # built-in hashing-v1 tier is used until S4b chooses the default tier.
    model_dir: Path | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.token, str) or len(self.token) < MINIMUM_TOKEN_LENGTH:
            raise ConfigError(
                f"the API token must be at least {MINIMUM_TOKEN_LENGTH} characters; "
                "the shell generates it with secrets.token_urlsafe(32)"
            )
        if self.host not in LOOPBACK_HOSTS:
            raise ConfigError(
                f"the API binds loopback hosts only; {self.host!r} is not one of "
                f"{sorted(LOOPBACK_HOSTS)}"
            )
        if not 0 <= self.port <= 65535:
            raise ConfigError(f"port must be between 0 and 65535, not {self.port}")
        if not str(self.db_path).strip():
            raise ConfigError("a database path is required")
        if self.model_dir is not None and not str(self.model_dir).strip():
            raise ConfigError("an embedding model directory cannot be empty")

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> ApiConfig:
        """Build a config from the environment, failing loudly on anything missing."""
        environ = os.environ if environ is None else environ

        token = environ.get(TOKEN_ENV, "")
        if not token:
            raise ConfigError(f"{TOKEN_ENV} is not set")

        db_path = environ.get(DB_PATH_ENV, "")
        if not db_path:
            raise ConfigError(f"{DB_PATH_ENV} is not set")

        raw_port = environ.get(PORT_ENV, "0")
        try:
            port = int(raw_port)
        except ValueError as error:
            raise ConfigError(f"{PORT_ENV} must be an integer, not {raw_port!r}") from error

        return cls(
            token=token,
            db_path=Path(db_path),
            host=environ.get(HOST_ENV, "127.0.0.1"),
            port=port,
            shutdown_on_stdin=environ.get(SHUTDOWN_ON_STDIN_ENV, "") == "1",
            model_dir=(
                Path(environ[MODEL_DIR_ENV]) if environ.get(MODEL_DIR_ENV, "").strip() else None
            ),
        )
