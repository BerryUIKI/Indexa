"""Negative tests for Knowledge Base isolation (ADR-002, ADR-012).

These are canary tests in the sense of ADR-002 verification item 4: each one
proves that a cross-boundary write or read is impossible, rather than that the
happy path works.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable

import pytest


def test_cross_kb_reference_is_rejected(
    db: sqlite3.Connection,
    tenant: str,
    make_kb: Callable[[str], str],
    seed: Callable[..., dict[str, str]],
) -> None:
    kb_a = make_kb("kb-a")
    kb_b = make_kb("kb-b")
    seeded_a = seed(db, tenant, kb_a)
    seeded_b = seed(db, tenant, kb_b)

    with pytest.raises(sqlite3.IntegrityError):
        # A chunk in KB B that points at an extraction in KB A.
        db.execute(
            "INSERT INTO chunks (tenant_id, kb_id, id, generation_id, extraction_id, "
            "char_start, char_end, text, text_hash, created_at) "
            "VALUES (?, ?, 'x', ?, ?, 0, 1, 't', 'h', 0)",
            (tenant, kb_b, seeded_b["generation"], seeded_a["extraction"]),
        )


def test_cross_kb_evidence_link_is_rejected(
    db: sqlite3.Connection,
    tenant: str,
    make_kb: Callable[[str], str],
    seed: Callable[..., dict[str, str]],
) -> None:
    kb_a = make_kb("kb-a")
    kb_b = make_kb("kb-b")
    seeded_a = seed(db, tenant, kb_a)
    seeded_b = seed(db, tenant, kb_b)

    with pytest.raises(sqlite3.IntegrityError):
        db.execute(
            "INSERT INTO claim_evidence_spans (tenant_id, kb_id, id, claim_id, evidence_span_id, "
            "relation, strength, basis, confidence, method_version, created_at) "
            "VALUES (?, ?, 'x', ?, ?, 'supports', 'weak', 'explicit', 0.5, 'v1', 0)",
            (tenant, kb_b, seeded_b["claim"], seeded_a["evidence"]),
        )


def test_cross_tenant_reference_is_rejected(db: sqlite3.Connection, tenant: str) -> None:
    db.execute("INSERT INTO tenants (id, name, created_at) VALUES ('tenant-other', 'Other', 0)")
    db.execute(
        "INSERT INTO principals (tenant_id, id, kind, display_name, created_at) "
        "VALUES ('tenant-other', 'other-user', 'user', 'Other user', 0)"
    )

    with pytest.raises(sqlite3.IntegrityError):
        # A KB in the other tenant whose creator belongs to the local tenant.
        db.execute(
            "INSERT INTO knowledge_bases (tenant_id, id, name, created_by, created_at) "
            "VALUES ('tenant-other', 'kb-x', 'x', 'local-user', 0)"
        )


def test_one_active_generation_per_kb(
    db: sqlite3.Connection,
    tenant: str,
    make_kb: Callable[[str], str],
    seed: Callable[..., dict[str, str]],
) -> None:
    kb = make_kb("kb-a")
    seed(db, tenant, kb)

    with pytest.raises(sqlite3.IntegrityError):
        db.execute(
            "INSERT INTO index_generations (tenant_id, kb_id, id, embedding_model, dimensions, "
            "chunker_version, state, is_active, created_at) "
            "VALUES (?, ?, 'gen-2', 'bge-m3', 1024, 'v2', 'ready', 1, 0)",
            (tenant, kb),
        )


def test_active_generation_must_be_ready(
    db: sqlite3.Connection, tenant: str, make_kb: Callable[[str], str]
) -> None:
    kb = make_kb("kb-a")

    with pytest.raises(sqlite3.IntegrityError):
        db.execute(
            "INSERT INTO index_generations (tenant_id, kb_id, id, embedding_model, dimensions, "
            "chunker_version, state, is_active, created_at) "
            "VALUES (?, ?, 'gen-1', 'bge-m3', 1024, 'v1', 'building', 1, 0)",
            (tenant, kb),
        )


def test_ai_claim_requires_model_and_prompt(
    db: sqlite3.Connection, tenant: str, make_kb: Callable[[str], str]
) -> None:
    kb = make_kb("kb-a")

    with pytest.raises(sqlite3.IntegrityError):
        db.execute(
            "INSERT INTO claims (tenant_id, kb_id, id, origin, text, normalized_text, created_at) "
            "VALUES (?, ?, 'c1', 'ai', 't', 't', 0)",
            (tenant, kb),
        )


def test_rendered_as_must_match_claim_origin(
    db: sqlite3.Connection,
    tenant: str,
    make_kb: Callable[[str], str],
    seed: Callable[..., dict[str, str]],
) -> None:
    kb = make_kb("kb-a")
    seeded = seed(db, tenant, kb)

    with pytest.raises(sqlite3.IntegrityError, match=r"rendered_as must equal claims\.origin"):
        # C4: an AI claim rendered as a source claim.
        db.execute(
            "INSERT INTO artifact_claims (tenant_id, kb_id, artifact_version_id, claim_id, "
            "position, rendered_as) VALUES (?, ?, ?, ?, 5, 'source')",
            (tenant, kb, seeded["artifact_version"], seeded["ai_claim"]),
        )


def test_evidence_blocks_extraction_deletion(
    db: sqlite3.Connection,
    tenant: str,
    make_kb: Callable[[str], str],
    seed: Callable[..., dict[str, str]],
) -> None:
    kb = make_kb("kb-a")
    seeded = seed(db, tenant, kb)

    with pytest.raises(sqlite3.IntegrityError):
        db.execute(
            "DELETE FROM extractions WHERE tenant_id = ? AND kb_id = ? AND id = ?",
            (tenant, kb, seeded["extraction"]),
        )


def test_artifact_version_content_is_immutable(
    db: sqlite3.Connection,
    tenant: str,
    make_kb: Callable[[str], str],
    seed: Callable[..., dict[str, str]],
) -> None:
    kb = make_kb("kb-a")
    seeded = seed(db, tenant, kb)

    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        db.execute(
            "UPDATE artifact_versions SET content = 'rewritten' "
            "WHERE tenant_id = ? AND kb_id = ? AND id = ?",
            (tenant, kb, seeded["artifact_version"]),
        )


def test_artifact_version_can_be_marked_stale(
    db: sqlite3.Connection,
    tenant: str,
    make_kb: Callable[[str], str],
    seed: Callable[..., dict[str, str]],
) -> None:
    kb = make_kb("kb-a")
    seeded = seed(db, tenant, kb)

    db.execute(
        "UPDATE artifact_versions SET is_stale = 1 WHERE tenant_id = ? AND kb_id = ? AND id = ?",
        (tenant, kb, seeded["artifact_version"]),
    )

    row = db.execute(
        "SELECT is_stale FROM artifact_versions WHERE tenant_id = ? AND kb_id = ? AND id = ?",
        (tenant, kb, seeded["artifact_version"]),
    ).fetchone()
    assert row["is_stale"] == 1


def test_outbox_upsert_requires_payload(
    db: sqlite3.Connection, tenant: str, make_kb: Callable[[str], str]
) -> None:
    kb = make_kb("kb-a")

    with pytest.raises(sqlite3.IntegrityError):
        db.execute(
            "INSERT INTO index_outbox (tenant_id, kb_id, generation_id, op, state, "
            "available_at, created_at) VALUES (?, ?, 'gen', 'upsert', 'pending', 0, 0)",
            (tenant, kb),
        )


def test_source_may_have_several_current_locations(
    db: sqlite3.Connection,
    tenant: str,
    make_kb: Callable[[str], str],
    seed: Callable[..., dict[str, str]],
) -> None:
    """Hard links: one file id, several paths, one Source (ADR-004 edge cases)."""
    kb = make_kb("kb-a")
    seeded = seed(db, tenant, kb)
    for path in ("C:/data/a.md", "D:/mirror/a.md"):
        db.execute(
            "INSERT INTO source_locations (tenant_id, kb_id, id, source_id, path, path_nfc, "
            "volume_id, file_id, is_current, first_seen_at, last_seen_at) "
            "VALUES (?, ?, ?, ?, ?, ?, 'vol', 'file-1', 1, 0, 0)",
            (tenant, kb, f"loc-{path}", seeded["source"], path, path),
        )


def test_a_path_has_only_one_current_location(
    db: sqlite3.Connection,
    tenant: str,
    make_kb: Callable[[str], str],
    seed: Callable[..., dict[str, str]],
) -> None:
    kb = make_kb("kb-a")
    seeded = seed(db, tenant, kb)
    path = "C:/data/a.md"
    values = (tenant, kb, seeded["source"], path, path)
    db.execute(
        "INSERT INTO source_locations (tenant_id, kb_id, id, source_id, path, path_nfc, "
        "is_current, first_seen_at, last_seen_at) VALUES (?, ?, 'loc-1', ?, ?, ?, 1, 0, 0)",
        values,
    )

    with pytest.raises(sqlite3.IntegrityError):
        db.execute(
            "INSERT INTO source_locations (tenant_id, kb_id, id, source_id, path, path_nfc, "
            "is_current, first_seen_at, last_seen_at) VALUES (?, ?, 'loc-2', ?, ?, ?, 1, 0, 0)",
            values,
        )


def test_canaries_do_not_appear_in_another_kb(
    db: sqlite3.Connection,
    tenant: str,
    make_kb: Callable[[str], str],
    seed: Callable[..., dict[str, str]],
) -> None:
    kb_a = make_kb("kb-a")
    kb_b = make_kb("kb-b")
    seed(db, tenant, kb_a)
    seed(db, tenant, kb_b)

    rows = db.execute(
        "SELECT text FROM chunks WHERE tenant_id = ? AND kb_id = ?", (tenant, kb_a)
    ).fetchall()

    assert rows
    assert all(kb_b not in row["text"] for row in rows)
    assert all(kb_a in row["text"] for row in rows)
