from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from indexa.storage import connection as connection_module
from indexa.storage.migrations import (
    MIGRATIONS_DIR,
    MigrationError,
    current_version,
    discover,
    upgrade,
)


def _tables(connection) -> set[str]:
    rows = connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    return {row[0] for row in rows}


def test_upgrade_applies_schema_v1_and_additive_migrations(tmp_path: Path) -> None:
    connection = connection_module.connect(tmp_path / "indexa.db")
    applied = upgrade(connection)

    assert [migration.version for migration in applied] == [1, 2, 3, 4]
    assert current_version(connection) == 4
    assert "knowledge_bases" in _tables(connection)
    assert "index_outbox" in _tables(connection)


def test_upgrade_is_idempotent(tmp_path: Path) -> None:
    connection = connection_module.connect(tmp_path / "indexa.db")
    upgrade(connection)

    assert upgrade(connection) == []
    assert current_version(connection) == 4


def test_upgrade_records_checksum(tmp_path: Path) -> None:
    connection = connection_module.connect(tmp_path / "indexa.db")
    upgrade(connection)

    row = connection.execute(
        "SELECT version, name, checksum FROM schema_migrations ORDER BY version"
    ).fetchone()
    assert row["version"] == 1
    assert row["name"] == "schema_v1"
    assert len(row["checksum"]) == 64


def test_edited_migration_is_rejected(tmp_path: Path) -> None:
    migrations_copy = tmp_path / "migrations"
    shutil.copytree(MIGRATIONS_DIR, migrations_copy)
    connection = connection_module.connect(tmp_path / "indexa.db")
    upgrade(connection, directory=migrations_copy)

    target = next(migrations_copy.glob("0001_*.sql"))
    target.write_text(target.read_text(encoding="utf-8") + "\n-- edited later\n", encoding="utf-8")

    with pytest.raises(MigrationError, match="modified after it was applied"):
        upgrade(connection, directory=migrations_copy)


def test_failed_migration_rolls_back(tmp_path: Path) -> None:
    migrations_copy = tmp_path / "migrations"
    shutil.copytree(MIGRATIONS_DIR, migrations_copy)
    next_version = max(migration.version for migration in discover(migrations_copy)) + 1
    (migrations_copy / f"{next_version:04d}_broken.sql").write_text(
        "CREATE TABLE broken (id TEXT);\nCREATE TABLE broken (id TEXT);\n", encoding="utf-8"
    )

    connection = connection_module.connect(tmp_path / "indexa.db")
    with pytest.raises(MigrationError, match=f"migration {next_version} failed"):
        upgrade(connection, directory=migrations_copy)

    assert current_version(connection) == 4
    assert "broken" not in _tables(connection)


def test_migration_file_name_is_validated(tmp_path: Path) -> None:
    (tmp_path / "not-a-migration.sql").write_text("SELECT 1;", encoding="utf-8")
    connection = connection_module.connect(tmp_path / "indexa.db")

    with pytest.raises(MigrationError, match=r"NNNN_slug\.sql"):
        upgrade(connection, directory=tmp_path)
