"""The OpenAPI document is the contract, and it is checked (ADR-015).

The document is generated from the application and committed. The first test is
the drift check: a change to a route that is not accompanied by a regenerated
document fails here, so the contract change is always visible in review. The rest
are the invariants the document itself has to satisfy.
"""

from __future__ import annotations

import json
from typing import Any

from fastapi.testclient import TestClient

from indexa.api.openapi import SPEC_PATH, build, render

PROBLEM = "application/problem+json"


def test_the_committed_document_matches_the_code() -> None:
    committed = SPEC_PATH.read_text(encoding="utf-8")

    assert render() == committed, (
        "openapi/indexa-v1.json is stale; run `uv run python tools/export_openapi.py`"
    )


def _operations() -> list[tuple[str, str, dict[str, Any]]]:
    document = build()
    return [
        (method, path, operation)
        for path, item in document["paths"].items()
        for method, operation in item.items()
    ]


def test_every_path_lives_under_v1() -> None:
    assert all(path.startswith("/v1/") for path, _ in build()["paths"].items())


def test_every_operation_has_a_stable_id_and_a_summary() -> None:
    missing = [
        (method, path)
        for method, path, operation in _operations()
        if not operation.get("operationId") or not operation.get("summary")
    ]

    assert missing == []


def test_operation_ids_are_unique() -> None:
    ids = [operation["operationId"] for _, _, operation in _operations()]

    assert len(ids) == len(set(ids))


def test_every_operation_requires_the_launch_token() -> None:
    document = build()
    schemes = document["components"]["securitySchemes"]
    assert "bearerAuth" in schemes

    unprotected = [
        (method, path)
        for method, path, operation in _operations()
        if not any("bearerAuth" in requirement for requirement in operation.get("security", []))
    ]

    assert unprotected == []


def test_every_operation_documents_its_failure_modes() -> None:
    undocumented = [
        (method, path, sorted(operation["responses"]))
        for method, path, operation in _operations()
        if not {"200", "401", "403"} <= set(operation["responses"])
    ]

    assert undocumented == []


def test_every_error_response_is_a_problem_document() -> None:
    wrong: list[str] = []
    for method, path, operation in _operations():
        for status, response in operation["responses"].items():
            if not status.startswith(("4", "5")):
                continue
            if PROBLEM not in response.get("content", {}):
                wrong.append(f"{method.upper()} {path} {status}")

    assert wrong == []


def test_the_document_is_openapi_31() -> None:
    document = build()

    assert document["openapi"] == "3.1.0"
    assert document["info"]["version"] == "1.0.0"


def test_the_advertised_servers_are_loopback_only() -> None:
    for server in build()["servers"]:
        assert server["url"].startswith("http://127.0.0.1:")


def test_every_reference_resolves() -> None:
    document = build()
    known = {f"#/components/schemas/{name}" for name in document["components"]["schemas"]}

    references: list[str] = []

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            if "$ref" in node:
                references.append(node["$ref"])
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(document)

    assert references, "the document contains no $ref at all, which cannot be right"
    assert sorted({ref for ref in references if ref not in known}) == []


def test_the_server_serves_no_html_and_no_schema(api: TestClient, auth: dict[str, str]) -> None:
    for path in ("/docs", "/redoc", "/openapi.json"):
        response = api.get(path, headers=auth)
        assert response.status_code == 404, path
        assert response.headers["content-type"] == PROBLEM, path


def test_the_document_is_valid_json_on_disk() -> None:
    document = json.loads(SPEC_PATH.read_text(encoding="utf-8"))

    assert document["info"]["title"] == "Indexa API"
