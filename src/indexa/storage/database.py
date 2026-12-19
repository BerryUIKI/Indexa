"""Database lifecycle: one short-lived connection per unit of work.

The API layer never sees a ``sqlite3`` object (ADR-002 invariant I4). It receives
a :class:`DatabaseSession`, which hands out scope-bound repositories and nothing
else.

A connection is opened and closed per request rather than shared. SQLite
connections are cheap, the whole product is a single local process, and a
per-request connection removes the thread-affinity problem that a shared
connection would create once FastAPI starts running synchronous handlers in its
thread pool.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from indexa.domain.scope import Scope, TenantScope
from indexa.storage import connection as connection_module
from indexa.storage import schema_audit
from indexa.storage.migrations import current_version, upgrade
from indexa.storage.repositories.chunks import ChunkRepository
from indexa.storage.repositories.content import ContentRepository
from indexa.storage.repositories.documents import DocumentRepository
from indexa.storage.repositories.evidence import EvidenceRepository
from indexa.storage.repositories.extractions import ExtractionRepository
from indexa.storage.repositories.generations import GenerationRepository
from indexa.storage.repositories.jobs import JobRepository
from indexa.storage.repositories.knowledge_bases import KnowledgeBaseRepository
from indexa.storage.repositories.outbox import IndexOutboxRepository
from indexa.storage.repositories.sources import SourceRepository


class DatabaseSession:
    """One open connection and the repositories bound to it."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    def schema_version(self) -> int:
        """Return the applied schema version."""
        return current_version(self._connection)

    def knowledge_bases(self, scope: TenantScope) -> KnowledgeBaseRepository:
        return KnowledgeBaseRepository(self._connection, scope)

    def sources(self, scope: Scope) -> SourceRepository:
        return SourceRepository(self._connection, scope)

    def documents(self, scope: Scope) -> DocumentRepository:
        return DocumentRepository(self._connection, scope)

    def evidence(self, scope: Scope) -> EvidenceRepository:
        return EvidenceRepository(self._connection, scope)

    def content(self, scope: Scope) -> ContentRepository:
        return ContentRepository(self._connection, scope)

    def extractions(self, scope: Scope) -> ExtractionRepository:
        return ExtractionRepository(self._connection, scope)

    def jobs(self, scope: Scope) -> JobRepository:
        return JobRepository(self._connection, scope)

    def generations(self, scope: Scope) -> GenerationRepository:
        return GenerationRepository(self._connection, scope)

    def chunks(self, scope: Scope) -> ChunkRepository:
        return ChunkRepository(self._connection, scope)

    def outbox(self, scope: Scope) -> IndexOutboxRepository:
        return IndexOutboxRepository(self._connection, scope)

    @contextmanager
    def transaction(self) -> Iterator[DatabaseSession]:
        """Run a unit of work atomically on this session's connection.

        ``BEGIN IMMEDIATE`` takes the write lock up front, so two writers queue
        instead of one of them failing mid-transaction with a lock error. The
        service layer owns the boundary; the repositories only issue statements.
        """
        if self._connection.in_transaction:
            raise RuntimeError("a transaction is already open on this session")
        self._connection.execute("BEGIN IMMEDIATE")
        try:
            yield self
        except BaseException:
            self._connection.execute("ROLLBACK")
            raise
        else:
            self._connection.execute("COMMIT")


class Database:
    """The SQLite file behind the process."""

    def __init__(self, path: str | Path) -> None:
        path = Path(path)
        if not str(path).strip():
            raise ValueError("Database.path must be a non-empty path")
        self._path = path

    @property
    def path(self) -> Path:
        return self._path

    @contextmanager
    def session(self) -> Iterator[DatabaseSession]:
        """Open a connection for one unit of work and close it afterwards."""
        connection = connection_module.connect(self._path)
        try:
            yield DatabaseSession(connection)
        finally:
            connection.close()

    def prepare(self) -> None:
        """Migrate to the current schema version and audit it.

        This is the startup path from ADR-002: a schema that violates an
        isolation invariant stops the process instead of serving from it.
        """
        connection = connection_module.connect(self._path)
        try:
            upgrade(connection)
            schema_audit.assert_clean(connection)
        finally:
            connection.close()
