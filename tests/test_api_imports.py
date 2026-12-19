"""The import route (ADR-004, ADR-005, ADR-015).

The route is the write surface of the identity chain. These tests cover the
report, the problem documents, and the Knowledge Base canaries: importing into
one KB must never be observable through another.
"""

from __future__ import annotations

import hashlib
import sqlite3
from collections.abc import Callable
from pathlib import Path

from fastapi.testclient import TestClient

PROBLEM = "application/problem+json"


def _write(path: Path, content: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def test_import_registers_sources_and_reports_counts(
    api: TestClient,
    auth: dict[str, str],
    make_kb: Callable[[str], str],
    tmp_path: Path,
) -> None:
    make_kb("kb-a")
    folder = tmp_path / "docs"
    _write(folder / "one.md", "# One")
    _write(folder / "two.txt", "two")

    response = api.post(
        "/v1/knowledge-bases/kb-a/imports", json={"path": str(folder)}, headers=auth
    )

    assert response.status_code == 200
    body = response.json()
    assert body["path"] == str(folder)
    assert body["storage_mode"] == "managed"
    assert body["scanned"] == 2 and body["created"] == 2
    assert body["moved"] == body["updated"] == body["unchanged"] == 0
    assert body["missing"] == body["skipped"] == body["failed"] == 0
    assert body["errors"] == [] and body["warnings"] == []

    sources = api.get("/v1/knowledge-bases/kb-a/sources", headers=auth).json()
    assert sources["total"] == 2
    assert {item["state"] for item in sources["items"]} == {"registered"}
    documents = api.get("/v1/knowledge-bases/kb-a/documents", headers=auth).json()
    assert documents["total"] == 2


def test_import_twice_is_the_manual_rescan(
    api: TestClient, auth: dict[str, str], make_kb: Callable[[str], str], tmp_path: Path
) -> None:
    make_kb("kb-a")
    folder = tmp_path / "docs"
    _write(folder / "notes.md", "stays the same")

    api.post("/v1/knowledge-bases/kb-a/imports", json={"path": str(folder)}, headers=auth)
    second = api.post("/v1/knowledge-bases/kb-a/imports", json={"path": str(folder)}, headers=auth)

    assert second.status_code == 200
    body = second.json()
    assert body["created"] == 0 and body["unchanged"] == 1
    assert api.get("/v1/knowledge-bases/kb-a/sources", headers=auth).json()["total"] == 1


def test_import_with_linked_storage_reports_the_mode(
    api: TestClient,
    auth: dict[str, str],
    db: sqlite3.Connection,
    tenant: str,
    make_kb: Callable[[str], str],
    tmp_path: Path,
) -> None:
    make_kb("kb-a")
    folder = tmp_path / "docs"
    _write(folder / "notes.md", "linked")

    response = api.post(
        "/v1/knowledge-bases/kb-a/imports",
        json={"path": str(folder), "storage_mode": "linked"},
        headers=auth,
    )

    assert response.status_code == 200
    assert response.json()["storage_mode"] == "linked"
    version = db.execute("SELECT origin, blob_ref FROM content_versions").fetchone()
    assert version["origin"] == "linked" and version["blob_ref"] is None


def test_a_managed_import_stores_blobs_beside_the_database(
    api: TestClient,
    auth: dict[str, str],
    make_kb: Callable[[str], str],
    tmp_path: Path,
) -> None:
    make_kb("kb-a")
    folder = tmp_path / "docs"
    data = b"managed bytes live in the data directory"
    _write(folder / "notes.txt", data.decode("utf-8"))

    response = api.post(
        "/v1/knowledge-bases/kb-a/imports",
        json={"path": str(folder), "storage_mode": "managed"},
        headers=auth,
    )

    assert response.status_code == 200
    digest = hashlib.sha256(data).hexdigest()
    stored = tmp_path / "blobs" / "kb-a" / digest[:2] / digest
    assert stored.read_bytes() == data


def test_a_relative_path_is_an_invalid_import_path_problem(
    api: TestClient, auth: dict[str, str], make_kb: Callable[[str], str]
) -> None:
    make_kb("kb-a")

    response = api.post(
        "/v1/knowledge-bases/kb-a/imports", json={"path": "relative/docs"}, headers=auth
    )

    assert response.status_code == 400
    assert response.headers["content-type"] == PROBLEM
    body = response.json()
    assert body["type"] == "urn:indexa:problem:invalid-import-path"
    assert body["instance"] == "/v1/knowledge-bases/kb-a/imports"


def test_an_empty_body_or_unknown_mode_is_a_validation_problem(
    api: TestClient, auth: dict[str, str], make_kb: Callable[[str], str]
) -> None:
    make_kb("kb-a")

    for payload in ({}, {"path": "C:/x", "storage_mode": "cloud"}):
        response = api.post("/v1/knowledge-bases/kb-a/imports", json=payload, headers=auth)
        assert response.status_code == 422
        assert response.headers["content-type"] == PROBLEM
        assert response.json()["type"] == "urn:indexa:problem:validation-error"


def test_import_requires_the_launch_token(api: TestClient, make_kb: Callable[[str], str]) -> None:
    make_kb("kb-a")

    response = api.post("/v1/knowledge-bases/kb-a/imports", json={"path": "C:/x"})

    assert response.status_code == 401
    assert response.headers["content-type"] == PROBLEM


def test_an_unknown_kb_is_404_before_the_path_is_examined(
    api: TestClient, auth: dict[str, str], tmp_path: Path
) -> None:
    folder = tmp_path / "docs"
    _write(folder / "notes.md", "never imported")

    missing = api.post("/v1/knowledge-bases/nope/imports", json={"path": str(folder)}, headers=auth)
    also_missing = api.post(
        "/v1/knowledge-bases/nope/imports", json={"path": "relative/path"}, headers=auth
    )

    assert missing.status_code == also_missing.status_code == 404
    first, second = missing.json(), also_missing.json()
    first.pop("instance")
    second.pop("instance")
    assert first == second
    assert first["type"] == "urn:indexa:problem:knowledge-base-not-found"


def test_imports_never_cross_knowledge_bases(
    api: TestClient,
    auth: dict[str, str],
    db: sqlite3.Connection,
    tenant: str,
    make_kb: Callable[[str], str],
    tmp_path: Path,
) -> None:
    make_kb("kb-a")
    make_kb("kb-b")
    folder_a = tmp_path / "a"
    folder_b = tmp_path / "b"
    _write(folder_a / "notes.md", "canary text for kb-a")
    _write(folder_b / "notes.md", "canary text for kb-b")

    api.post("/v1/knowledge-bases/kb-a/imports", json={"path": str(folder_a)}, headers=auth)
    listed_a = api.get("/v1/knowledge-bases/kb-a/sources", headers=auth).json()
    listed_b = api.get("/v1/knowledge-bases/kb-b/sources", headers=auth).json()
    assert listed_a["total"] == 1
    assert listed_b["total"] == 0

    source_a = listed_a["items"][0]["id"]
    assert api.get(f"/v1/knowledge-bases/kb-a/sources/{source_a}", headers=auth).status_code == 200
    cross = api.get(f"/v1/knowledge-bases/kb-b/sources/{source_a}", headers=auth)
    assert cross.status_code == 404
    assert cross.json()["type"] == "urn:indexa:problem:source-not-found"
    assert "canary text for kb-a" not in cross.text

    # Importing the same path into the second KB creates its own Source and blob;
    # there is no cross-KB hash reuse to probe.
    second = api.post(
        "/v1/knowledge-bases/kb-b/imports", json={"path": str(folder_a)}, headers=auth
    )
    assert second.status_code == 200
    assert second.json()["created"] == 1 and second.json()["deduplicated"] == 0
    assert db.execute("SELECT COUNT(*) FROM content_blobs WHERE kb_id = 'kb-a'").fetchone()[0] == 1
    assert db.execute("SELECT COUNT(*) FROM content_blobs WHERE kb_id = 'kb-b'").fetchone()[0] == 1
    listed_b = api.get("/v1/knowledge-bases/kb-b/sources", headers=auth).json()
    assert listed_b["items"][0]["id"] != source_a
    assert (
        "canary text for kb-a"
        not in api.get(f"/v1/knowledge-bases/kb-b/sources/{source_a}", headers=auth).text
    )
