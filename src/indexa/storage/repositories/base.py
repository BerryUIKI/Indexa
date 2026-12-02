"""Scope-bound repository base class.

ADR-002 invariant I3: every repository method requires an explicit
``Scope(tenant_id, kb_id, principal_id)``. There is no unscoped constructor and no
default scope.

The isolation guarantee comes from the shape of this class rather than from each
method remembering a predicate:

* Construction fails without a real ``Scope``.
* Every read goes through :meth:`_select`, which prepends
  ``tenant_id = ? AND kb_id = ?`` to the statement. A subclass cannot return rows
  from another Knowledge Base without bypassing the base class, and an
  architecture test fails the build if it does.

Subclasses pass literal SQL fragments for ``table``, ``columns``, and ``where`` —
never anything derived from user input.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence

from indexa.domain.scope import Scope


class RepositoryConfigurationError(RuntimeError):
    """Raised when a repository is constructed without a valid scope."""


class ScopedRepository:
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

    def _select(
        self,
        table: str,
        columns: str,
        where: str = "",
        params: Sequence[object] = (),
        order_by: str = "",
    ) -> list[sqlite3.Row]:
        """Run a scoped ``SELECT`` and return every matching row."""
        sql = f"SELECT {columns} FROM {table} WHERE tenant_id = ? AND kb_id = ?"
        if where:
            sql += f" AND ({where})"
        if order_by:
            sql += f" ORDER BY {order_by}"
        rows = self._connection.execute(
            sql, (self._scope.tenant_id, self._scope.kb_id, *params)
        ).fetchall()
        return list(rows)

    def _select_one(
        self,
        table: str,
        columns: str,
        where: str = "",
        params: Sequence[object] = (),
    ) -> sqlite3.Row | None:
        """Run a scoped ``SELECT`` and return the first row, or ``None``."""
        rows = self._select(table, columns, where, params)
        return rows[0] if rows else None
