"""Scope-bound repository base classes.

ADR-002 invariant I3: every repository method requires an explicit scope.
There is no unscoped constructor and no default scope. Two scopes exist:

* :class:`ScopedRepository` is bound to a :class:`~indexa.domain.scope.Scope`
  and prepends ``tenant_id = ? AND kb_id = ?`` to every read.
* :class:`TenantScopedRepository` is bound to a
  :class:`~indexa.domain.scope.TenantScope` and prepends ``tenant_id = ?``. It
  exists only for the entity that *is* the Knowledge Base boundary, which has no
  ``kb_id`` column of its own.

The isolation guarantee comes from the shape of these classes rather than from
each method remembering a predicate: construction fails without a real scope, and
every read goes through ``_select``. A subclass cannot return rows from another
Knowledge Base without bypassing the base class, and an architecture test fails
the build if it does.

Subclasses pass literal SQL fragments for ``table``, ``columns``, ``where``, and
``alias`` — never anything derived from user input.
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Mapping, Sequence

from indexa.domain.scope import Scope, TenantScope

_IDENTIFIER = re.compile(r"^[a-z_][a-z0-9_]*$")


class RepositoryConfigurationError(RuntimeError):
    """Raised when a repository is constructed without a valid scope."""


class _RepositoryBase:
    """Query building and scope enforcement shared by both scope kinds."""

    _connection: sqlite3.Connection

    def _scope_sql(self, alias: str) -> str:
        raise NotImplementedError

    @property
    def _scope_values(self) -> tuple[str, ...]:
        raise NotImplementedError

    @property
    def _scope_columns(self) -> tuple[tuple[str, str], ...]:
        """The scope columns and their values, in the order they are bound."""
        raise NotImplementedError

    @staticmethod
    def _check_identifier(name: str, *, what: str) -> str:
        if not _IDENTIFIER.match(name):
            raise RepositoryConfigurationError(f"{what} must be a plain identifier: {name!r}")
        return name

    def _insert(self, table: str, values: Mapping[str, object]) -> None:
        """Insert one row whose tenant and Knowledge Base come from the scope.

        Scope columns are never taken from ``values``: a caller cannot write a row
        into another Knowledge Base through this helper.
        """
        self._check_identifier(table, what="table")
        scope_columns = self._scope_columns
        clash = sorted({column for column, _ in scope_columns}.intersection(values))
        if clash:
            raise RepositoryConfigurationError(
                f"{table}: scope column(s) {', '.join(clash)} come from the repository scope"
            )
        for column in values:
            self._check_identifier(column, what="column")
        columns = [column for column, _ in scope_columns] + list(values)
        placeholders = ", ".join("?" for _ in columns)
        sql = f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({placeholders})"
        self._connection.execute(sql, (*self._scope_values, *values.values()))

    def _modify(
        self,
        table: str,
        assignments: Mapping[str, object],
        where: str,
        params: Sequence[object] = (),
    ) -> int:
        """Modify scoped rows and return how many matched.

        A row outside this repository's scope matches nothing: there is no way to
        address another Knowledge Base's row through this helper.
        """
        if not assignments:
            raise RepositoryConfigurationError("a modification needs at least one column")
        self._check_identifier(table, what="table")
        for column in assignments:
            self._check_identifier(column, what="column")
        clash = sorted({column for column, _ in self._scope_columns}.intersection(assignments))
        if clash:
            raise RepositoryConfigurationError(
                f"{table}: scope column(s) {', '.join(clash)} cannot be reassigned"
            )
        setters = ", ".join(f"{column} = ?" for column in assignments)
        sql = f"UPDATE {table} SET {setters} WHERE {self._scope_sql('')}"
        if where:
            sql += f" AND ({where})"
        cursor = self._connection.execute(
            sql, (*assignments.values(), *self._scope_values, *params)
        )
        return cursor.rowcount

    def _select(
        self,
        table: str,
        columns: str,
        where: str = "",
        params: Sequence[object] = (),
        order_by: str = "",
        limit: int | None = None,
        offset: int | None = None,
        alias: str = "",
    ) -> list[sqlite3.Row]:
        """Run a scope-bound ``SELECT`` and return every matching row.

        ``alias`` is the table alias used in ``table`` and ``columns``; it
        qualifies the scope predicate so a join does not depend on which side
        SQLite happens to resolve an unqualified ``tenant_id`` against.
        """
        sql = f"SELECT {columns} FROM {table} WHERE {self._scope_sql(alias)}"
        if where:
            sql += f" AND ({where})"
        if order_by:
            sql += f" ORDER BY {order_by}"
        if limit is not None:
            sql += " LIMIT ? OFFSET ?"
            params = (*params, limit, offset or 0)
        elif offset:
            sql += " LIMIT -1 OFFSET ?"
            params = (*params, offset)
        rows = self._connection.execute(sql, (*self._scope_values, *params)).fetchall()
        return list(rows)

    def _select_one(
        self,
        table: str,
        columns: str,
        where: str = "",
        params: Sequence[object] = (),
        alias: str = "",
    ) -> sqlite3.Row | None:
        """Run a scope-bound ``SELECT`` and return the first row, or ``None``."""
        rows = self._select(table, columns, where, params, alias=alias)
        return rows[0] if rows else None

    def _count(self, table: str, where: str = "", params: Sequence[object] = ()) -> int:
        """Return the number of rows in scope that match ``where``."""
        row = self._select_one(table, "COUNT(*) AS total", where, params)
        return int(row["total"]) if row is not None else 0


class ScopedRepository(_RepositoryBase):
    """Base class for repositories that operate inside one Knowledge Base."""

    def __init__(self, connection: sqlite3.Connection, scope: Scope) -> None:
        if not isinstance(scope, Scope):
            raise RepositoryConfigurationError(
                "a repository requires an explicit Scope; there is no default scope"
            )
        self._connection = connection
        self._scope = scope

    @property
    def scope(self) -> Scope:
        """The scope this repository is bound to."""
        return self._scope

    def _scope_sql(self, alias: str) -> str:
        return f"{alias}tenant_id = ? AND {alias}kb_id = ?"

    @property
    def _scope_values(self) -> tuple[str, ...]:
        return (self._scope.tenant_id, self._scope.kb_id)

    @property
    def _scope_columns(self) -> tuple[tuple[str, str], ...]:
        return (("tenant_id", self._scope.tenant_id), ("kb_id", self._scope.kb_id))


class TenantScopedRepository(_RepositoryBase):
    """Base class for repositories that operate inside one tenant.

    Used for ``knowledge_bases``, which has no ``kb_id`` column: it is the thing
    Knowledge Base scoping points at.
    """

    def __init__(self, connection: sqlite3.Connection, scope: TenantScope) -> None:
        if not isinstance(scope, TenantScope):
            raise RepositoryConfigurationError(
                "a tenant-scoped repository requires an explicit TenantScope"
            )
        self._connection = connection
        self._scope = scope

    @property
    def scope(self) -> TenantScope:
        """The tenant scope this repository is bound to."""
        return self._scope

    def _scope_sql(self, alias: str) -> str:
        return f"{alias}tenant_id = ?"

    @property
    def _scope_values(self) -> tuple[str, ...]:
        return (self._scope.tenant_id,)

    @property
    def _scope_columns(self) -> tuple[tuple[str, str], ...]:
        return (("tenant_id", self._scope.tenant_id),)
