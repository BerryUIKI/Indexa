from __future__ import annotations

import sqlite3
from pathlib import Path

from indexa.storage import connection as connection_module
from indexa.storage.migrations import upgrade
from indexa.storage.schema_audit import audit


def _codes(violations) -> set[str]:
    return {violation.code for violation in violations}


def test_schema_v1_passes_the_audit(tmp_path: Path) -> None:
    connection = connection_module.connect(tmp_path / "indexa.db")
    upgrade(connection)

    violations = audit(connection)
    assert violations == [], "\n".join(str(violation) for violation in violations)


def _fresh() -> sqlite3.Connection:
    connection = sqlite3.connect(":memory:", isolation_level=None)
    connection.row_factory = sqlite3.Row
    return connection


def test_missing_kb_id_is_detected() -> None:
    connection = _fresh()
    connection.execute("CREATE TABLE notes (id TEXT NOT NULL PRIMARY KEY)")

    assert "missing-kb-id" in _codes(audit(connection))


def test_nullable_kb_id_is_detected() -> None:
    connection = _fresh()
    connection.execute("CREATE TABLE notes (id TEXT NOT NULL, kb_id TEXT, PRIMARY KEY (kb_id, id))")

    assert "nullable-kb-id" in _codes(audit(connection))


def test_foreign_key_without_kb_id_is_detected() -> None:
    connection = _fresh()
    connection.execute(
        "CREATE TABLE parents (tenant_id TEXT NOT NULL, kb_id TEXT NOT NULL, id TEXT NOT NULL, "
        "PRIMARY KEY (tenant_id, kb_id, id))"
    )
    connection.execute(
        "CREATE TABLE children (tenant_id TEXT NOT NULL, kb_id TEXT NOT NULL, id TEXT NOT NULL, "
        "parent_id TEXT NOT NULL, PRIMARY KEY (tenant_id, kb_id, id), "
        "FOREIGN KEY (parent_id) REFERENCES parents (id))"
    )

    violations = audit(connection)
    assert "fk-missing-kb" in _codes(violations)
    assert "fk-missing-tenant" in _codes(violations)


def test_unknown_foreign_key_table_is_detected() -> None:
    connection = _fresh()
    connection.execute(
        "CREATE TABLE parents (tenant_id TEXT NOT NULL, id TEXT NOT NULL, "
        "PRIMARY KEY (tenant_id, id))"
    )
    connection.execute(
        "CREATE TABLE children (tenant_id TEXT NOT NULL, kb_id TEXT NOT NULL, id TEXT NOT NULL, "
        "parent_id TEXT NOT NULL, PRIMARY KEY (tenant_id, kb_id, id), "
        "FOREIGN KEY (tenant_id, parent_id) REFERENCES missing_table (tenant_id, id))"
    )

    assert "fk-dangling-table" in _codes(audit(connection))


def test_unknown_foreign_key_column_is_detected() -> None:
    connection = _fresh()
    connection.execute(
        "CREATE TABLE parents (tenant_id TEXT NOT NULL, id TEXT NOT NULL, "
        "PRIMARY KEY (tenant_id, id))"
    )
    connection.execute(
        "CREATE TABLE children (tenant_id TEXT NOT NULL, kb_id TEXT NOT NULL, id TEXT NOT NULL, "
        "parent_id TEXT NOT NULL, PRIMARY KEY (tenant_id, kb_id, id), "
        "FOREIGN KEY (tenant_id, parent_id) REFERENCES parents (tenant_id, missing_column))"
    )

    assert "fk-dangling-column" in _codes(audit(connection))


def test_table_without_scope_key_is_detected() -> None:
    connection = _fresh()
    connection.execute(
        "CREATE TABLE parents (tenant_id TEXT NOT NULL, kb_id TEXT NOT NULL, id TEXT NOT NULL, "
        "PRIMARY KEY (tenant_id, kb_id, id))"
    )
    connection.execute(
        "CREATE TABLE children (tenant_id TEXT NOT NULL, kb_id TEXT NOT NULL, id TEXT NOT NULL, "
        "PRIMARY KEY (id))"
    )

    assert "missing-scope-key" in _codes(audit(connection))
