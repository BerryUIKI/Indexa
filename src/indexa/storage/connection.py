"""SQLite connection factory.

Every connection in Indexa is opened here so that the pragmas that make the
schema constraints real are set in one place:

* ``foreign_keys = ON`` — without it, every composite foreign key in
  ``0001_schema_v1.sql`` is decoration (ADR-002 invariant I2).
* ``journal_mode = WAL`` — readers do not block the indexing worker.
* ``busy_timeout`` — a second connection waits instead of failing immediately.

Connections run in autocommit mode (``isolation_level=None``); transactions are
opened explicitly with ``BEGIN IMMEDIATE`` where it matters, as in the outbox
lease protocol described by ADR-008.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

PRAGMAS = (
    "PRAGMA foreign_keys = ON",
    "PRAGMA journal_mode = WAL",
    "PRAGMA synchronous = NORMAL",
    "PRAGMA busy_timeout = 5000",
)


def connect(path: str | Path) -> sqlite3.Connection:
    """Open a connection with the Indexa pragmas applied.

    ``path`` may be ``":memory:"`` for tests and for short-lived tooling.
    """
    connection = sqlite3.connect(str(path), isolation_level=None)
    connection.row_factory = sqlite3.Row
    for pragma in PRAGMAS:
        connection.execute(pragma)
    return connection


def foreign_keys_enabled(connection: sqlite3.Connection) -> bool:
    """Return whether foreign key enforcement is on for this connection."""
    row = connection.execute("PRAGMA foreign_keys").fetchone()
    return bool(row[0]) if row is not None else False
