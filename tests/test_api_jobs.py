"""Durable job and index endpoints (ADR-008, ADR-015, issue #16).

These tests drive the real app with its background worker: queue an import job,
then a parse job, then an index job, and observe the visible state and the
resulting active generation. They also cover validation, Knowledge Base
isolation, dead-letter visibility, and repair.
"""

from __future__ import annotations

import sqlite3
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from indexa.domain.scope import Scope

PROBLEM = "application/problem+json"


def _write(path: Path, content: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def _poll_job(
    api: TestClient,
    auth: dict[str, str],
    kb_id: str,
    job_id: str,
    *,
    timeout: float = 30.0,
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    last: dict[str, Any] = {}
    while time.monotonic() < deadline:
        response = api.get(f"/v1/knowledge-bases/{kb_id}/jobs/{job_id}", headers=auth)
        assert response.status_code == 200, response.text
        last = response.json()
        if last["state"] in {"succeeded", "failed"}:
            return last
        time.sleep(0.02)
    raise AssertionError(f"job did not finish: {last}")


def _poll_status(
    api: TestClient,
    auth: dict[str, str],
    kb_id: str,
    predicate: Callable[[dict[str, Any]], bool],
    *,
    timeout: float = 30.0,
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    last: dict[str, Any] = {}
    while time.monotonic() < deadline:
        response = api.get(f"/v1/knowledge-bases/{kb_id}/index", headers=auth)
        assert response.status_code == 200, response.text
        last = response.json()
        if predicate(last):
            return last
        time.sleep(0.02)
    raise AssertionError(f"index status did not reach the expected state: {last}")


def test_import_parse_and_index_jobs_end_to_end(
    api: TestClient,
    auth: dict[str, str],
    make_kb: Callable[[str], str],
    tmp_path: Path,
) -> None:
    make_kb("kb-a")
    folder = tmp_path / "docs"
    _write(folder / "notes.md", "# Notes\n\nIndexa local documents. " * 30)
    _write(folder / "other.txt", "Second document body.")

    created = api.post(
        "/v1/knowledge-bases/kb-a/jobs",
        json={"kind": "import", "path": str(folder)},
        headers=auth,
    )
    assert created.status_code == 200, created.text
    import_job = created.json()
    assert import_job["kind"] == "import"
    assert import_job["state"] in {"queued", "running", "succeeded"}
    assert import_job["progress"] >= 0
    finished = _poll_job(api, auth, "kb-a", import_job["id"])
    assert finished["state"] == "succeeded", finished
    assert finished["result"]["created"] == 2
    assert finished["result"]["failed"] == 0
    assert finished["finished_at"] is not None

    parse_response = api.post("/v1/knowledge-bases/kb-a/jobs", json={"kind": "parse"}, headers=auth)
    assert parse_response.status_code == 200, parse_response.text
    parse_job = _poll_job(api, auth, "kb-a", parse_response.json()["id"])
    assert parse_job["state"] == "succeeded", parse_job
    assert parse_job["result"] == {"parsed": 2, "failed": 0, "failures": []}

    index_response = api.post("/v1/knowledge-bases/kb-a/indexes", headers=auth)
    assert index_response.status_code == 200, index_response.text
    index_job_summary = index_response.json()
    assert index_job_summary["kind"] == "index"
    index_job = _poll_job(api, auth, "kb-a", index_job_summary["id"])
    assert index_job["state"] == "succeeded", index_job
    result = index_job["result"]
    assert result["state"] == "ready" and result["is_active"] is True
    assert result["chunks"] > 0
    assert index_job["progress"] == index_job["total"] == result["chunks"]

    status = _poll_status(
        api,
        auth,
        "kb-a",
        lambda body: body["outbox"]["pending"] == 0 and body["outbox"]["leased"] == 0,
    )
    assert status["active"]["id"] == result["generation_id"]
    assert status["active"]["state"] == "ready"
    assert status["active"]["is_active"] is True
    assert status["outbox"] == {
        "pending": 0,
        "leased": 0,
        "applied": result["chunks"],
        "dead": 0,
    }
    assert status["dead_letters"] == []
    assert len(status["generations"]) == 1

    listed = api.get(
        "/v1/knowledge-bases/kb-a/jobs",
        params={"kind": "index", "state": "succeeded"},
        headers=auth,
    )
    assert listed.status_code == 200
    body = listed.json()
    assert body["total"] == 1 and body["items"][0]["id"] == index_job["id"]
    all_jobs = api.get("/v1/knowledge-bases/kb-a/jobs", headers=auth).json()
    assert all_jobs["total"] == 3
    assert [item["created_at"] for item in all_jobs["items"]] == sorted(
        [item["created_at"] for item in all_jobs["items"]], reverse=True
    )


def test_job_request_validation_and_missing_knowledge_base(
    api: TestClient, auth: dict[str, str], make_kb: Callable[[str], str]
) -> None:
    make_kb("kb-a")
    cases = [
        {"kind": "import"},
        {"kind": "import", "path": "   "},
        {"kind": "parse", "path": "/tmp/x"},
        {"kind": "index", "content_version_id": "v1"},
        {"kind": "parse", "content_version_id": ""},
        {"kind": "unknown"},
    ]
    for payload in cases:
        response = api.post("/v1/knowledge-bases/kb-a/jobs", json=payload, headers=auth)
        assert response.status_code == 422, (payload, response.text)
        assert response.headers["content-type"].startswith(PROBLEM)
        assert response.json()["type"] == "urn:indexa:problem:validation-error"

    missing = api.post(
        "/v1/knowledge-bases/absent/jobs",
        json={"kind": "parse"},
        headers=auth,
    )
    assert missing.status_code == 404
    assert missing.json()["type"] == "urn:indexa:problem:knowledge-base-not-found"
    assert api.post("/v1/knowledge-bases/absent/indexes", headers=auth).status_code == 404
    assert api.get("/v1/knowledge-bases/absent/index", headers=auth).status_code == 404


def test_jobs_and_index_status_are_isolated_between_knowledge_bases(
    api: TestClient,
    auth: dict[str, str],
    make_kb: Callable[[str], str],
    tmp_path: Path,
) -> None:
    make_kb("kb-a")
    make_kb("kb-b")
    folder = tmp_path / "docs"
    _write(folder / "notes.txt", "Only in kb-a. " * 20)

    job = api.post(
        "/v1/knowledge-bases/kb-a/jobs",
        json={"kind": "import", "path": str(folder)},
        headers=auth,
    ).json()
    finished = _poll_job(api, auth, "kb-a", job["id"])
    assert finished["state"] == "succeeded"
    index_job = api.post("/v1/knowledge-bases/kb-a/indexes", headers=auth).json()
    assert _poll_job(api, auth, "kb-a", index_job["id"])["state"] == "succeeded"

    cross_job = api.get(f"/v1/knowledge-bases/kb-b/jobs/{job['id']}", headers=auth)
    assert cross_job.status_code == 404
    assert cross_job.headers["content-type"].startswith(PROBLEM)
    assert cross_job.json()["type"] == "urn:indexa:problem:job-not-found"
    missing_job = api.get("/v1/knowledge-bases/kb-b/jobs/absent", headers=auth)
    assert missing_job.status_code == 404
    assert missing_job.json() == {
        **cross_job.json(),
        "instance": "/v1/knowledge-bases/kb-b/jobs/absent",
    }

    assert api.get("/v1/knowledge-bases/kb-b/jobs", headers=auth).json()["total"] == 0
    status_b = api.get("/v1/knowledge-bases/kb-b/index", headers=auth).json()
    assert status_b == {
        "active": None,
        "generations": [],
        "outbox": {"pending": 0, "leased": 0, "applied": 0, "dead": 0},
        "dead_letters": [],
    }


def test_dead_letters_are_visible_and_can_be_retried(
    api: TestClient,
    auth: dict[str, str],
    db: sqlite3.Connection,
    make_kb: Callable[[str], str],
    tmp_path: Path,
) -> None:
    make_kb("kb-a")
    folder = tmp_path / "docs"
    _write(folder / "notes.txt", "Dead letter retry. " * 20)
    api.post("/v1/knowledge-bases/kb-a/imports", json={"path": str(folder)}, headers=auth)
    api.post("/v1/knowledge-bases/kb-a/jobs", json={"kind": "parse"}, headers=auth)
    index_job = api.post("/v1/knowledge-bases/kb-a/indexes", headers=auth).json()
    assert _poll_job(api, auth, "kb-a", index_job["id"])["state"] == "succeeded"
    status = api.get("/v1/knowledge-bases/kb-a/index", headers=auth).json()
    total = status["outbox"]["applied"]
    assert total > 0

    db.execute(
        "UPDATE index_outbox SET state = 'dead', attempts = 3 "
        "WHERE state = 'applied' AND id = (SELECT MIN(id) FROM index_outbox)"
    )
    dead = api.get("/v1/knowledge-bases/kb-a/index", headers=auth).json()
    assert dead["outbox"]["applied"] == total - 1
    assert dead["outbox"]["dead"] == 1
    assert len(dead["dead_letters"]) == 1
    entry = dead["dead_letters"][0]
    assert entry["state"] == "dead" and entry["attempts"] == 3
    assert entry["op"] == "upsert" and entry["chunk_id"] and entry["payload_hash"]

    retry = api.post("/v1/knowledge-bases/kb-a/index/dead-letters/retry", headers=auth)
    assert retry.status_code == 200
    assert retry.json() == {"requeued": 1}
    restored = _poll_status(
        api,
        auth,
        "kb-a",
        lambda body: (
            body["outbox"]["dead"] == 0
            and body["outbox"]["pending"] == 0
            and body["outbox"]["applied"] == total
        ),
    )
    assert restored["dead_letters"] == []


def test_reconcile_endpoint_reports_and_repairs_a_missing_point(
    api: TestClient,
    auth: dict[str, str],
    make_kb: Callable[[str], str],
    tmp_path: Path,
) -> None:
    make_kb("kb-a")
    folder = tmp_path / "docs"
    _write(folder / "notes.txt", "Reconcile this generation. " * 40)
    api.post("/v1/knowledge-bases/kb-a/imports", json={"path": str(folder)}, headers=auth)
    api.post("/v1/knowledge-bases/kb-a/jobs", json={"kind": "parse"}, headers=auth)
    index_job = api.post("/v1/knowledge-bases/kb-a/indexes", headers=auth).json()
    assert _poll_job(api, auth, "kb-a", index_job["id"])["state"] == "succeeded"
    status = api.get("/v1/knowledge-bases/kb-a/index", headers=auth).json()
    generation_id = status["active"]["id"]
    total = status["outbox"]["applied"]
    assert total > 0

    store = api.app.state.vector_store
    scope = Scope.desktop("kb-a")
    victim = store.scroll(scope, generation_id)[0].point_id
    assert store.delete(scope, [victim]) == 1

    reconcile = api.post("/v1/knowledge-bases/kb-a/index/reconcile", headers=auth)
    assert reconcile.status_code == 200, reconcile.text
    body = reconcile.json()
    assert body == {
        "generation_id": generation_id,
        "expected": total,
        "actual": total - 1,
        "missing": 1,
        "orphaned": 0,
        "repaired": 1,
    }
    restored = _poll_status(
        api,
        auth,
        "kb-a",
        lambda current: (
            current["outbox"]["pending"] == 0
            and current["outbox"]["leased"] == 0
            and current["outbox"]["applied"] >= total
        ),
    )
    assert restored["active"]["id"] == generation_id
    assert len(store.scroll(scope, generation_id)) == total
