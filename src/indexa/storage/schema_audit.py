"""Schema audit for Knowledge Base isolation (ADR-002, ADR-012).

The audit introspects ``sqlite_master`` rather than reading the migration source,
so it checks the database that actually exists — including anything a future
migration adds.

It runs at startup and in CI. A violation is a release blocker, not a warning:
composite foreign keys are the only mechanism that makes cross-KB references
impossible at the schema level, and a single table without ``kb_id`` reopens the
hole the whole design exists to close.

What is checked:

1. Every user-data table has ``kb_id`` and it is ``NOT NULL``.
2. Every table that owns data in a Knowledge Base also carries ``tenant_id``.
3. Every foreign key between two KB-scoped tables includes ``tenant_id`` and
   ``kb_id`` in its child columns; every foreign key to a tenant-scoped table
   includes ``tenant_id``.
4. Every foreign key names a table and columns that exist. SQLite does not
   validate this at ``CREATE TABLE`` time, so a typo would otherwise go unnoticed
   until the first insert.
5. Every KB-scoped table has a primary key or unique index covering
   ``(tenant_id, kb_id)``, so no row can be addressed without a scope.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

# Tables that do not carry a kb_id column.
#   schema_migrations — infrastructure
#   tenants           — the boundary above a Knowledge Base
#   principals        — actors within a tenant
#   knowledge_bases   — the Knowledge Base itself
NO_KB_COLUMN: frozenset[str] = frozenset(
    {"schema_migrations", "tenants", "principals", "knowledge_bases"}
)

# The root of a Knowledge Base. It has no kb_id of its own, but it is the parent
# of every KB reference, so a foreign key into it must still carry kb_id.
KB_ROOT: frozenset[str] = frozenset({"knowledge_bases"})

# KB-scoped tables that intentionally allow a null kb_id.
#   audit_events — a KB deletion is itself an audit event, so the row outlives
#                  the Knowledge Base it refers to.
KB_ID_NULLABLE: frozenset[str] = frozenset({"audit_events"})

# Tables exempt from the "scope key" rule because they are addressed by an
# internal sequence rather than by a business key. Their isolation comes from the
# composite foreign key and from the mandatory kb_id predicate in the worker.
SCOPE_KEY_EXEMPT: frozenset[str] = frozenset({"knowledge_bases", "index_outbox", "audit_events"})

# Parents that are scoped to a tenant but not to a Knowledge Base.
TENANT_SCOPED_PARENTS: frozenset[str] = frozenset({"tenants", "principals"})


@dataclass(frozen=True)
class Violation:
    code: str
    table: str
    detail: str

    def __str__(self) -> str:
        return f"[{self.code}] {self.table}: {self.detail}"


class SchemaAuditError(RuntimeError):
    """Raised when the schema violates a Knowledge Base isolation invariant."""

    def __init__(self, violations: list[Violation]) -> None:
        self.violations = violations
        listed = "\n".join(f"  {violation}" for violation in violations)
        super().__init__(f"schema audit failed with {len(violations)} violation(s):\n{listed}")


def _quote(identifier: str) -> str:
    return "'" + identifier.replace("'", "''") + "'"


def user_tables(connection: sqlite3.Connection) -> list[str]:
    """Return every table the application owns, excluding SQLite internals."""
    rows = connection.execute(
        "SELECT name FROM sqlite_master "
        "WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
    ).fetchall()
    return [row[0] for row in rows]


def table_info(connection: sqlite3.Connection, table: str) -> dict[str, sqlite3.Row]:
    """Return ``column name -> PRAGMA table_info row`` for one table."""
    rows = connection.execute(f"PRAGMA table_info({_quote(table)})").fetchall()
    return {row["name"]: row for row in rows}


def kb_scoped_tables(connection: sqlite3.Connection) -> set[str]:
    """Tables that hold Knowledge Base data, i.e. have a non-null ``kb_id``."""
    scoped: set[str] = set(KB_ROOT)
    for table in user_tables(connection):
        if table in NO_KB_COLUMN or table in KB_ID_NULLABLE:
            continue
        column = table_info(connection, table).get("kb_id")
        if column is not None and column["notnull"]:
            scoped.add(table)
    return scoped


def _foreign_keys(connection: sqlite3.Connection, table: str) -> list[dict[str, object]]:
    """Group ``PRAGMA foreign_key_list`` rows into one record per foreign key."""
    rows = connection.execute(f"PRAGMA foreign_key_list({_quote(table)})").fetchall()
    grouped: dict[int, dict[str, object]] = {}
    for row in rows:
        record = grouped.setdefault(
            int(row["id"]),
            {"parent": row["table"], "child_columns": [], "parent_columns": []},
        )
        record["child_columns"].append(row["from"])  # type: ignore[union-attr]
        record["parent_columns"].append(row["to"])  # type: ignore[union-attr]
    return [grouped[key] for key in sorted(grouped)]


def _unique_column_sets(connection: sqlite3.Connection, table: str) -> list[set[str]]:
    """Return the column sets of the primary key and every unique index."""
    info = table_info(connection, table)
    primary_key = {name for name, column in info.items() if column["pk"]}
    sets = [primary_key] if primary_key else []
    for index in connection.execute(f"PRAGMA index_list({_quote(table)})").fetchall():
        if not index["unique"]:
            continue
        columns = connection.execute(f"PRAGMA index_info({_quote(index['name'])})").fetchall()
        sets.append({column["name"] for column in columns})
    return sets


def _check_columns(connection: sqlite3.Connection, table: str, scoped: set[str]) -> list[Violation]:
    violations: list[Violation] = []
    columns = table_info(connection, table)

    if table not in NO_KB_COLUMN:
        kb_column = columns.get("kb_id")
        if kb_column is None:
            violations.append(Violation("missing-kb-id", table, "table has no kb_id column"))
        elif not kb_column["notnull"] and table not in KB_ID_NULLABLE:
            violations.append(
                Violation("nullable-kb-id", table, "kb_id exists but is not NOT NULL")
            )

    if "tenant_id" not in columns and (table in scoped or table in KB_ID_NULLABLE):
        violations.append(Violation("missing-tenant-id", table, "table has no tenant_id column"))

    if table in scoped and table not in SCOPE_KEY_EXEMPT:
        keys = _unique_column_sets(connection, table)
        if not any({"tenant_id", "kb_id"} <= key for key in keys):
            violations.append(
                Violation(
                    "missing-scope-key",
                    table,
                    "no primary key or unique index covers (tenant_id, kb_id)",
                )
            )
    return violations


def _check_foreign_keys(
    connection: sqlite3.Connection, table: str, tables: list[str], scoped: set[str]
) -> list[Violation]:
    violations: list[Violation] = []
    for foreign_key in _foreign_keys(connection, table):
        parent = str(foreign_key["parent"])
        child_columns = {str(column) for column in foreign_key["child_columns"]}  # type: ignore[union-attr]
        parent_columns = foreign_key["parent_columns"]

        if parent not in tables:
            violations.append(
                Violation("fk-dangling-table", table, f"foreign key targets unknown table {parent}")
            )
            continue

        parent_info = table_info(connection, parent)
        for column in parent_columns:  # type: ignore[union-attr]
            if column is None:
                violations.append(
                    Violation(
                        "fk-implicit-columns",
                        table,
                        f"foreign key to {parent} omits the target column list",
                    )
                )
                break
            if str(column) not in parent_info:
                violations.append(
                    Violation(
                        "fk-dangling-column",
                        table,
                        f"foreign key targets unknown column {parent}.{column}",
                    )
                )

        if parent in scoped:
            if "kb_id" not in child_columns:
                violations.append(
                    Violation("fk-missing-kb", table, f"foreign key to {parent} omits kb_id")
                )
            if "tenant_id" not in child_columns:
                violations.append(
                    Violation(
                        "fk-missing-tenant", table, f"foreign key to {parent} omits tenant_id"
                    )
                )
        elif parent in TENANT_SCOPED_PARENTS and "tenant_id" not in child_columns:
            violations.append(
                Violation("fk-missing-tenant", table, f"foreign key to {parent} omits tenant_id")
            )
    return violations


def audit(connection: sqlite3.Connection) -> list[Violation]:
    """Return every isolation violation in the current database."""
    tables = user_tables(connection)
    scoped = kb_scoped_tables(connection)

    violations: list[Violation] = []
    for table in tables:
        violations.extend(_check_columns(connection, table, scoped))
        violations.extend(_check_foreign_keys(connection, table, tables, scoped))
    return violations


def assert_clean(connection: sqlite3.Connection) -> None:
    """Raise :class:`SchemaAuditError` if the schema violates an isolation rule."""
    violations = audit(connection)
    if violations:
        raise SchemaAuditError(violations)
