"""Knowledge Base isolation through the API (ADR-002, I5 and I8).

The schema makes a cross-KB reference impossible and the repositories cannot be
built without a scope. These tests cover the surface a caller actually reaches:
two Knowledge Bases hold distinct canaries, and no request can observe one while
addressing the other.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable

from fastapi.testclient import TestClient


def _two_kbs(
    db: sqlite3.Connection,
    tenant: str,
    make_kb: Callable[[str], str],
    seed: Callable[..., dict[str, str]],
) -> tuple[dict[str, str], dict[str, str]]:
    kb_a, kb_b = make_kb("kb-a"), make_kb("kb-b")
    return seed(db, tenant, kb_a), seed(db, tenant, kb_b)


def test_a_listing_never_includes_another_kb(
    api: TestClient,
    auth: dict[str, str],
    db: sqlite3.Connection,
    tenant: str,
    make_kb: Callable[[str], str],
    seed: Callable[..., dict[str, str]],
) -> None:
    seeded_a, seeded_b = _two_kbs(db, tenant, make_kb, seed)

    response = api.get("/v1/knowledge-bases/kb-a/sources", headers=auth)
    body = response.json()

    assert [item["id"] for item in body["items"]] == [seeded_a["source"]]
    assert body["total"] == 1
    assert seeded_b["source"] not in response.text
    assert "canary text for kb-b" not in response.text


def test_another_kbs_source_is_a_404(
    api: TestClient,
    auth: dict[str, str],
    db: sqlite3.Connection,
    tenant: str,
    make_kb: Callable[[str], str],
    seed: Callable[..., dict[str, str]],
) -> None:
    _, seeded_b = _two_kbs(db, tenant, make_kb, seed)

    response = api.get(f"/v1/knowledge-bases/kb-a/sources/{seeded_b['source']}", headers=auth)

    assert response.status_code == 404
    body = response.json()
    assert body["type"] == "urn:indexa:problem:source-not-found"
    # `instance` echoes the path the caller sent; the problem itself must say
    # nothing about the other Knowledge Base.
    assert seeded_b["source"] not in body["detail"]
    assert "canary text for kb-b" not in response.text


def test_another_kbs_document_is_a_404(
    api: TestClient,
    auth: dict[str, str],
    db: sqlite3.Connection,
    tenant: str,
    make_kb: Callable[[str], str],
    seed: Callable[..., dict[str, str]],
) -> None:
    _, seeded_b = _two_kbs(db, tenant, make_kb, seed)

    response = api.get(f"/v1/knowledge-bases/kb-a/documents/{seeded_b['document']}", headers=auth)

    assert response.status_code == 404
    assert response.json()["type"] == "urn:indexa:problem:document-not-found"


def test_another_kbs_evidence_is_a_404(
    api: TestClient,
    auth: dict[str, str],
    db: sqlite3.Connection,
    tenant: str,
    make_kb: Callable[[str], str],
    seed: Callable[..., dict[str, str]],
) -> None:
    _, seeded_b = _two_kbs(db, tenant, make_kb, seed)

    response = api.get(f"/v1/knowledge-bases/kb-a/evidence/{seeded_b['evidence']}", headers=auth)

    assert response.status_code == 404
    assert response.json()["type"] == "urn:indexa:problem:evidence-anchor-not-found"
    assert "canary text for kb-b" not in response.text


def test_a_kb_in_another_tenant_is_invisible(
    api: TestClient, auth: dict[str, str], db: sqlite3.Connection
) -> None:
    db.execute("INSERT INTO tenants (id, name, created_at) VALUES ('other', 'Other', 0)")
    db.execute(
        "INSERT INTO principals (tenant_id, id, kind, display_name, created_at) "
        "VALUES ('other', 'someone', 'user', 'Someone', 0)"
    )
    db.execute(
        "INSERT INTO knowledge_bases (tenant_id, id, name, created_by, created_at) "
        "VALUES ('other', 'kb-foreign', 'Foreign', 'someone', 0)"
    )

    listing = api.get("/v1/knowledge-bases", headers=auth)
    direct = api.get("/v1/knowledge-bases/kb-foreign", headers=auth)

    assert listing.json()["total"] == 0
    assert direct.status_code == 404
    assert direct.json()["type"] == "urn:indexa:problem:knowledge-base-not-found"


def test_an_unknown_kb_and_a_foreign_kb_answer_identically(
    api: TestClient, auth: dict[str, str], db: sqlite3.Connection
) -> None:
    """ADR-002 invariant I8: the response must not distinguish the two cases."""
    db.execute("INSERT INTO tenants (id, name, created_at) VALUES ('other', 'Other', 0)")
    db.execute(
        "INSERT INTO principals (tenant_id, id, kind, display_name, created_at) "
        "VALUES ('other', 'someone', 'user', 'Someone', 0)"
    )
    db.execute(
        "INSERT INTO knowledge_bases (tenant_id, id, name, created_by, created_at) "
        "VALUES ('other', 'kb-foreign', 'Foreign', 'someone', 0)"
    )

    unknown = api.get("/v1/knowledge-bases/does-not-exist/sources", headers=auth)
    foreign = api.get("/v1/knowledge-bases/kb-foreign/sources", headers=auth)

    unknown_body = unknown.json()
    foreign_body = foreign.json()
    # `instance` echoes the path the caller sent, so it is expected to differ.
    unknown_body.pop("instance")
    foreign_body.pop("instance")

    assert unknown.status_code == foreign.status_code == 404
    assert unknown_body == foreign_body
    assert unknown_body["type"] == "urn:indexa:problem:knowledge-base-not-found"
