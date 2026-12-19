"""Citation resolution through the API (ADR-006, CIT-1)."""

from __future__ import annotations

import hashlib
import sqlite3
from collections.abc import Callable

from fastapi.testclient import TestClient


def _kb_with_text(
    db: sqlite3.Connection,
    tenant: str,
    make_kb: Callable[[str], str],
    *,
    text: str,
    char_start: int,
    char_end: int,
    hash_algo: str = "sha256",
) -> dict[str, str]:
    """Create a KB whose single extraction is ``text`` and whose anchor is the given span."""
    kb_id = make_kb("kb-text")
    quote = text[char_start:char_end]
    quote_hash = hashlib.sha256(quote.encode("utf-8")).hexdigest()

    db.execute(
        "INSERT INTO sources (tenant_id, kb_id, id, name, origin_type, storage_mode, "
        "state, created_by, created_at, updated_at) "
        "VALUES (?, ?, 'src', 'notes.md', 'file', 'managed', 'active', 'local-user', 0, 0)",
        (tenant, kb_id),
    )
    db.execute(
        "INSERT INTO documents (tenant_id, kb_id, id, source_id, title, created_at) "
        "VALUES (?, ?, 'doc', 'src', 'notes.md', 0)",
        (tenant, kb_id),
    )
    db.execute(
        "INSERT INTO content_versions (tenant_id, kb_id, id, source_id, document_id, "
        "hash_algo, content_hash, size_bytes, origin, blob_ref, captured_at) "
        "VALUES (?, ?, 'ver', 'src', 'doc', 'sha256', 'h', ?, 'managed', 'blobs/x', 0)",
        (tenant, kb_id, len(text.encode("utf-8"))),
    )
    db.execute(
        "INSERT INTO extractions (tenant_id, kb_id, id, content_version_id, parser_name, "
        "parser_version, config_hash, text, text_hash, created_at) "
        "VALUES (?, ?, 'ext', 'ver', 'plaintext', '1', 'cfg', ?, 'th', 0)",
        (tenant, kb_id, text),
    )
    db.execute(
        "INSERT INTO evidence_spans (tenant_id, kb_id, id, extraction_id, char_start, "
        "char_end, quote_hash, hash_algo, created_at) "
        "VALUES (?, ?, 'ev', 'ext', ?, ?, ?, ?, 0)",
        (tenant, kb_id, char_start, char_end, quote_hash, hash_algo),
    )
    return {"kb": kb_id, "evidence": "ev", "quote": quote}


def test_a_seeded_anchor_resolves_to_the_text_it_names(
    api: TestClient,
    auth: dict[str, str],
    db: sqlite3.Connection,
    tenant: str,
    make_kb: Callable[[str], str],
    seed: Callable[..., dict[str, str]],
) -> None:
    make_kb("kb-a")
    seeded = seed(db, tenant, "kb-a")

    response = api.get(f"/v1/knowledge-bases/kb-a/evidence/{seeded['evidence']}", headers=auth)

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["invalid_reason"] is None
    assert body["quote"] == "canary text for kb-a"
    assert body["extraction_id"] == seeded["extraction"]
    assert body["content_version_id"] == seeded["version"]
    assert body["document_id"] == seeded["document"]
    assert body["source_id"] == seeded["source"]
    assert body["offset_encoding_version"] == "unicode-code-point-v1"


def test_offsets_are_resolved_as_code_points(
    api: TestClient,
    auth: dict[str, str],
    db: sqlite3.Connection,
    tenant: str,
    make_kb: Callable[[str], str],
) -> None:
    graph = _kb_with_text(db, tenant, make_kb, text="前言🙂正文", char_start=2, char_end=3)

    body = api.get(f"/v1/knowledge-bases/{graph['kb']}/evidence/ev", headers=auth).json()

    assert body["status"] == "ok"
    assert body["quote"] == "🙂"


def test_a_tampered_extraction_reports_an_invalid_citation(
    api: TestClient,
    auth: dict[str, str],
    db: sqlite3.Connection,
    tenant: str,
    make_kb: Callable[[str], str],
    seed: Callable[..., dict[str, str]],
) -> None:
    make_kb("kb-a")
    seeded = seed(db, tenant, "kb-a")
    # Simulate damage that bypasses the extraction immutability trigger: the
    # resolver must still detect drift and report the anchor invalid (ADR-006).
    db.execute("DROP TRIGGER extractions_immutable")
    db.execute(
        "UPDATE extractions SET text = 'the text changed underneath' WHERE id = ?",
        (seeded["extraction"],),
    )

    body = api.get(f"/v1/knowledge-bases/kb-a/evidence/{seeded['evidence']}", headers=auth).json()

    assert body["status"] == "invalid"
    assert body["invalid_reason"] == "quote-hash-mismatch"
    # The slice is returned so the UI can show what the anchor points at now; it
    # is never silently redirected to newer text (ADR-006).
    assert body["quote"] == "the text changed und"


def test_a_span_past_the_end_of_the_extraction_is_invalid(
    api: TestClient,
    auth: dict[str, str],
    db: sqlite3.Connection,
    tenant: str,
    make_kb: Callable[[str], str],
) -> None:
    graph = _kb_with_text(db, tenant, make_kb, text="short", char_start=0, char_end=4)
    db.execute("DROP TRIGGER extractions_immutable")
    db.execute("UPDATE extractions SET text = 'shrunk' WHERE id = 'ext'")
    db.execute("UPDATE evidence_spans SET char_end = 999 WHERE id = 'ev'")

    body = api.get(f"/v1/knowledge-bases/{graph['kb']}/evidence/ev", headers=auth).json()

    assert body["status"] == "invalid"
    assert body["invalid_reason"] == "span-out-of-range"
    assert body["quote"] is None


def test_an_unknown_hash_algorithm_is_invalid_not_guessed(
    api: TestClient,
    auth: dict[str, str],
    db: sqlite3.Connection,
    tenant: str,
    make_kb: Callable[[str], str],
) -> None:
    graph = _kb_with_text(
        db, tenant, make_kb, text="body", char_start=0, char_end=4, hash_algo="md5"
    )

    body = api.get(f"/v1/knowledge-bases/{graph['kb']}/evidence/ev", headers=auth).json()

    assert body["status"] == "invalid"
    assert body["invalid_reason"] == "unsupported-hash-algo"
    assert body["quote"] is None
