"""The v1 read endpoints (ADR-015)."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable

from fastapi.testclient import TestClient

PROBLEM = "application/problem+json"


def test_health_reports_the_schema_version(api: TestClient, auth: dict[str, str]) -> None:
    response = api.get("/v1/health", headers=auth)

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["schema_version"] == 1
    assert body["version"]


def test_knowledge_bases_are_listed_with_a_total(
    api: TestClient,
    auth: dict[str, str],
    make_kb: Callable[[str], str],
) -> None:
    make_kb("kb-a")
    make_kb("kb-b")

    response = api.get("/v1/knowledge-bases", headers=auth)

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 2
    assert [item["id"] for item in body["items"]] == ["kb-a", "kb-b"]
    assert body["limit"] == 50
    assert body["offset"] == 0


def test_a_knowledge_base_renders_timestamps_as_rfc_3339(
    api: TestClient, auth: dict[str, str], make_kb: Callable[[str], str]
) -> None:
    make_kb("kb-a")

    body = api.get("/v1/knowledge-bases/kb-a", headers=auth).json()

    assert body["created_at"] == "1970-01-01T00:00:00Z"
    assert body["updated_at"] is None
    assert body["snapshot_mode"] == "off"


def test_a_missing_knowledge_base_is_a_problem_document(
    api: TestClient, auth: dict[str, str]
) -> None:
    response = api.get("/v1/knowledge-bases/nope", headers=auth)

    assert response.status_code == 404
    assert response.headers["content-type"] == PROBLEM
    body = response.json()
    assert body["type"] == "urn:indexa:problem:knowledge-base-not-found"
    assert body["instance"] == "/v1/knowledge-bases/nope"


def test_sources_are_listed_and_filterable_by_state(
    api: TestClient,
    auth: dict[str, str],
    db: sqlite3.Connection,
    tenant: str,
    make_kb: Callable[[str], str],
    seed: Callable[..., dict[str, str]],
) -> None:
    make_kb("kb-a")
    seeded = seed(db, tenant, "kb-a")
    db.execute(
        "INSERT INTO sources (tenant_id, kb_id, id, name, origin_type, storage_mode, "
        "state, created_by, created_at, updated_at) "
        "VALUES (?, 'kb-a', 'src-missing', 'old.md', 'file', 'managed', 'missing', ?, 0, 0)",
        (tenant, "local-user"),
    )

    active = api.get("/v1/knowledge-bases/kb-a/sources", params={"state": "active"}, headers=auth)
    all_sources = api.get("/v1/knowledge-bases/kb-a/sources", headers=auth)

    assert [item["id"] for item in active.json()["items"]] == [seeded["source"]]
    assert active.json()["total"] == 1
    assert all_sources.json()["total"] == 2


def test_a_source_carries_its_current_locations(
    api: TestClient,
    auth: dict[str, str],
    db: sqlite3.Connection,
    tenant: str,
    make_kb: Callable[[str], str],
    seed: Callable[..., dict[str, str]],
) -> None:
    make_kb("kb-a")
    seeded = seed(db, tenant, "kb-a")
    for index, path in enumerate(("C:/data/a.md", "D:/mirror/a.md")):
        db.execute(
            "INSERT INTO source_locations (tenant_id, kb_id, id, source_id, path, path_nfc, "
            "is_current, first_seen_at, last_seen_at) "
            "VALUES (?, 'kb-a', ?, ?, ?, ?, 1, 0, 0)",
            (tenant, f"loc-{index}", seeded["source"], path, path.lower()),
        )

    body = api.get(f"/v1/knowledge-bases/kb-a/sources/{seeded['source']}", headers=auth).json()

    assert [location["path"] for location in body["locations"]] == [
        "C:/data/a.md",
        "D:/mirror/a.md",
    ]
    assert body["storage_mode"] == "managed"


def test_a_missing_source_is_a_problem_document(
    api: TestClient, auth: dict[str, str], make_kb: Callable[[str], str]
) -> None:
    make_kb("kb-a")

    response = api.get("/v1/knowledge-bases/kb-a/sources/nope", headers=auth)

    assert response.status_code == 404
    assert response.json()["type"] == "urn:indexa:problem:source-not-found"


def test_documents_can_be_filtered_by_source(
    api: TestClient,
    auth: dict[str, str],
    db: sqlite3.Connection,
    tenant: str,
    make_kb: Callable[[str], str],
    seed: Callable[..., dict[str, str]],
) -> None:
    make_kb("kb-a")
    seeded = seed(db, tenant, "kb-a")
    db.execute(
        "INSERT INTO sources (tenant_id, kb_id, id, name, origin_type, storage_mode, "
        "state, created_by, created_at, updated_at) "
        "VALUES (?, 'kb-a', 'src-other', 'other.md', 'file', 'managed', 'active', ?, 0, 0)",
        (tenant, "local-user"),
    )
    db.execute(
        "INSERT INTO documents (tenant_id, kb_id, id, source_id, title, created_at) "
        "VALUES (?, 'kb-a', 'doc-other', 'src-other', 'other.md', 0)",
        (tenant,),
    )

    scoped = api.get(
        "/v1/knowledge-bases/kb-a/documents",
        params={"source_id": seeded["source"]},
        headers=auth,
    )
    everything = api.get("/v1/knowledge-bases/kb-a/documents", headers=auth)

    assert [item["id"] for item in scoped.json()["items"]] == [seeded["document"]]
    assert everything.json()["total"] == 2


def test_pagination_reports_the_page_and_the_total(
    api: TestClient, auth: dict[str, str], make_kb: Callable[[str], str]
) -> None:
    for index in range(5):
        make_kb(f"kb-{index}")

    body = api.get("/v1/knowledge-bases", params={"limit": 2, "offset": 2}, headers=auth).json()

    assert body["total"] == 5
    assert body["limit"] == 2
    assert body["offset"] == 2
    assert [item["id"] for item in body["items"]] == ["kb-2", "kb-3"]


def test_an_out_of_range_page_size_is_a_validation_problem(
    api: TestClient, auth: dict[str, str]
) -> None:
    response = api.get("/v1/knowledge-bases", params={"limit": 500}, headers=auth)

    assert response.status_code == 422
    assert response.headers["content-type"] == PROBLEM
    body = response.json()
    assert body["type"] == "urn:indexa:problem:validation-error"
    assert "limit" in body["detail"]


def test_an_unknown_route_is_a_problem_document(api: TestClient, auth: dict[str, str]) -> None:
    response = api.get("/v1/nothing-here", headers=auth)

    assert response.status_code == 404
    assert response.headers["content-type"] == PROBLEM
    assert response.json()["type"] == "urn:indexa:problem:not-found"
