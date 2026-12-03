"""Repository-level isolation (ADR-002 invariant I3).

The schema makes a cross-KB reference impossible; these tests cover the other
half — that a query without the Knowledge Base in its predicate cannot be written.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from pathlib import Path

import pytest

from indexa.domain.scope import Scope
from indexa.storage.repositories.base import RepositoryConfigurationError
from indexa.storage.repositories.documents import DocumentRepository
from indexa.storage.repositories.sources import SourceRepository

REPOSITORIES_DIR = (
    Path(__file__).resolve().parents[1] / "src" / "indexa" / "storage" / "repositories"
)


def test_a_repository_requires_a_scope(db: sqlite3.Connection) -> None:
    with pytest.raises(RepositoryConfigurationError, match="explicit Scope"):
        SourceRepository(db, None)  # type: ignore[arg-type]


def test_a_repository_cannot_read_another_kb(
    db: sqlite3.Connection,
    tenant: str,
    make_kb: Callable[[str], str],
    seed: Callable[..., dict[str, str]],
) -> None:
    kb_a = make_kb("kb-a")
    kb_b = make_kb("kb-b")
    seeded_a = seed(db, tenant, kb_a)
    seed(db, tenant, kb_b)

    repository = SourceRepository(db, Scope(tenant, kb_a, "local-user"))

    assert repository.get(seeded_a["source"]) is not None
    assert repository.get("src-kb-b") is None


def test_counts_are_per_kb(
    db: sqlite3.Connection,
    tenant: str,
    make_kb: Callable[[str], str],
    seed: Callable[..., dict[str, str]],
) -> None:
    kb_a = make_kb("kb-a")
    kb_b = make_kb("kb-b")
    seed(db, tenant, kb_a)
    seed(db, tenant, kb_b)

    assert SourceRepository(db, Scope(tenant, kb_a, "local-user")).count() == 1
    assert SourceRepository(db, Scope(tenant, kb_b, "local-user")).count() == 1


def test_listing_never_returns_another_kb(
    db: sqlite3.Connection,
    tenant: str,
    make_kb: Callable[[str], str],
    seed: Callable[..., dict[str, str]],
) -> None:
    kb_a = make_kb("kb-a")
    kb_b = make_kb("kb-b")
    seed(db, tenant, kb_a)
    seed(db, tenant, kb_b)

    rows = SourceRepository(db, Scope(tenant, kb_a, "local-user")).list(
        state="active", limit=50, offset=0
    )

    assert [row["id"] for row in rows] == ["src-kb-a"]


def test_documents_are_scoped(
    db: sqlite3.Connection,
    tenant: str,
    make_kb: Callable[[str], str],
    seed: Callable[..., dict[str, str]],
) -> None:
    kb_a = make_kb("kb-a")
    kb_b = make_kb("kb-b")
    seed(db, tenant, kb_a)
    seeded_b = seed(db, tenant, kb_b)

    repository = DocumentRepository(db, Scope(tenant, kb_a, "local-user"))

    assert repository.get(seeded_b["document"]) is None
    assert repository.list(source_id=seeded_b["source"], limit=50, offset=0) == []
    assert repository.count() == 1


def test_current_locations_are_scoped(
    db: sqlite3.Connection,
    tenant: str,
    make_kb: Callable[[str], str],
    seed: Callable[..., dict[str, str]],
) -> None:
    kb_a = make_kb("kb-a")
    seeded = seed(db, tenant, kb_a)
    db.execute(
        "INSERT INTO source_locations (tenant_id, kb_id, id, source_id, path, path_nfc, "
        "is_current, first_seen_at, last_seen_at) VALUES (?, ?, 'loc-1', ?, ?, ?, 1, 0, 0)",
        (tenant, kb_a, seeded["source"], "C:/data/a.md", "c:/data/a.md"),
    )

    rows = SourceRepository(db, Scope(tenant, kb_a, "local-user")).current_locations(
        seeded["source"]
    )

    assert [row["path"] for row in rows] == ["C:/data/a.md"]


def test_repositories_do_not_execute_sql_directly() -> None:
    """Concrete repositories must go through the scoped helpers in base.py."""
    offenders: list[str] = []
    for path in REPOSITORIES_DIR.glob("*.py"):
        if path.name == "base.py":
            continue
        source = path.read_text(encoding="utf-8")
        if ".execute(" in source or "executescript(" in source:
            offenders.append(path.name)

    assert offenders == [], f"repositories bypass the scoped helpers: {offenders}"
