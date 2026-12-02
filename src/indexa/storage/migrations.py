"""Forward-only schema migrations.

A migration is a numbered ``.sql`` file in ``indexa/storage/migrations``. The
runner records the applied version, the file checksum, and the time in
``schema_migrations``.

Rules:

* Migrations are applied in order and never edited after they are merged. The
  checksum is verified on every startup; an edited history aborts instead of
  silently producing two different databases with the same version number.
* Each migration runs inside its own ``BEGIN IMMEDIATE`` transaction. SQLite's
  DDL is transactional, so a failed migration leaves the database untouched.
* There is no down migration. Rolling back a schema change means restoring the
  pre-migration backup (Engineering Process §6).
"""

from __future__ import annotations

import hashlib
import re
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

MIGRATIONS_DIR = Path(__file__).parent / "migrations"
MIGRATION_PATTERN = re.compile(r"^(?P<version>\d{4})_(?P<name>[a-z0-9_]+)\.sql$")

SCHEMA_MIGRATIONS_DDL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
  version    INTEGER NOT NULL PRIMARY KEY,
  name       TEXT NOT NULL,
  checksum   TEXT NOT NULL,
  applied_at INTEGER NOT NULL
) STRICT
"""


class MigrationError(RuntimeError):
    """Raised when the migration history is inconsistent or a migration fails."""


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    path: Path

    @property
    def checksum(self) -> str:
        return hashlib.sha256(self.path.read_bytes()).hexdigest()

    def sql(self) -> str:
        return self.path.read_text(encoding="utf-8")


@dataclass(frozen=True)
class AppliedMigration:
    version: int
    name: str
    checksum: str


def discover(directory: Path | None = None) -> list[Migration]:
    """Return every migration on disk, ordered by version."""
    directory = directory or MIGRATIONS_DIR
    migrations: list[Migration] = []
    for path in sorted(directory.glob("*.sql")):
        match = MIGRATION_PATTERN.match(path.name)
        if match is None:
            raise MigrationError(f"migration file name is not NNNN_slug.sql: {path.name}")
        migrations.append(
            Migration(version=int(match.group("version")), name=match.group("name"), path=path)
        )

    versions = [migration.version for migration in migrations]
    if len(versions) != len(set(versions)):
        raise MigrationError(f"duplicate migration versions in {directory}")
    return migrations


def ensure_history_table(connection: sqlite3.Connection) -> None:
    connection.execute(SCHEMA_MIGRATIONS_DDL)


def applied(connection: sqlite3.Connection) -> list[AppliedMigration]:
    """Return the applied migrations, ordered by version."""
    rows = connection.execute(
        "SELECT version, name, checksum FROM schema_migrations ORDER BY version"
    ).fetchall()
    return [AppliedMigration(version=row[0], name=row[1], checksum=row[2]) for row in rows]


def current_version(connection: sqlite3.Connection) -> int:
    """Return the highest applied version, or 0 on a fresh database."""
    row = connection.execute("SELECT COALESCE(MAX(version), 0) FROM schema_migrations").fetchone()
    return int(row[0])


def verify_checksums(connection: sqlite3.Connection, migrations: list[Migration]) -> None:
    """Fail if an already-applied migration differs from the file on disk."""
    by_version = {migration.version: migration for migration in migrations}
    for record in applied(connection):
        migration = by_version.get(record.version)
        if migration is None:
            raise MigrationError(
                f"migration {record.version} ({record.name}) is applied but missing from disk"
            )
        if migration.checksum != record.checksum:
            raise MigrationError(
                f"migration {record.version} ({record.name}) was modified after it was applied"
            )


def _now_ms() -> int:
    return int(datetime.now(UTC).timestamp() * 1000)


def _sql_literal(value: str) -> str:
    """Quote a controlled string for the migration record statement.

    ``executescript`` cannot bind parameters, so the record insert is spliced
    into the same script as the migration itself. The values come from a
    validated file name and a hex digest; quoting is still applied so the helper
    is safe to reuse.
    """
    return "'" + value.replace("'", "''") + "'"


def _apply_one(connection: sqlite3.Connection, migration: Migration) -> None:
    record = (
        "INSERT INTO schema_migrations (version, name, checksum, applied_at) VALUES "
        f"({migration.version}, {_sql_literal(migration.name)}, "
        f"{_sql_literal(migration.checksum)}, {_now_ms()});"
    )
    # The record insert runs in the same transaction as the migration, so a
    # crash cannot leave an applied schema that the history does not know about.
    script = f"BEGIN IMMEDIATE;\n{migration.sql()}\n{record}\nCOMMIT;"
    try:
        connection.executescript(script)
    except sqlite3.Error as error:
        if connection.in_transaction:
            connection.execute("ROLLBACK")
        raise MigrationError(f"migration {migration.version} failed: {error}") from error


def upgrade(connection: sqlite3.Connection, directory: Path | None = None) -> list[Migration]:
    """Apply every pending migration. Returns the migrations that ran."""
    migrations = discover(directory)
    ensure_history_table(connection)
    verify_checksums(connection, migrations)

    pending = [
        migration for migration in migrations if migration.version > current_version(connection)
    ]
    for migration in pending:
        _apply_one(connection, migration)
    return pending
