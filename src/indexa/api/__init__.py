"""The local HTTP API (ADR-015).

The Tauri shell and the Python core are separate processes. This package is the
boundary between them: it owns the HTTP contract, the per-launch token, and the
error envelope. It never contains SQL — every read goes through a repository.
"""

from indexa.api.config import ApiConfig

__all__ = ["ApiConfig"]
