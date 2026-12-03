"""The request guard (ADR-015).

Each check is tested on its own so that a later refactor cannot quietly drop one:
a loopback service with a launch token is only as good as the four conditions that
make the token the only way in.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from indexa.api.app import create_app
from indexa.api.config import ApiConfig

PROBLEM = "application/problem+json"


def _problem(response) -> dict:
    assert response.headers["content-type"] == PROBLEM
    return response.json()


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": "Bearer "},
        {"Authorization": "Bearer wrong-token-000000000000000000000000"},
        {"Authorization": "Basic dXNlcjpwYXNz"},
    ],
    ids=["missing", "empty", "wrong", "wrong-scheme"],
)
def test_a_request_without_the_launch_token_is_refused(
    api: TestClient, headers: dict[str, str]
) -> None:
    response = api.get("/v1/health", headers=headers)

    assert response.status_code == 401
    body = _problem(response)
    assert body["type"] == "urn:indexa:problem:unauthorized"
    assert body["instance"] == "/v1/health"
    assert response.headers["www-authenticate"].startswith("Bearer")


def test_the_token_is_compared_against_this_launch(api: TestClient, auth: dict[str, str]) -> None:
    response = api.get("/v1/health", headers=auth)

    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_a_browser_origin_is_refused_even_with_a_valid_token(
    api: TestClient, auth: dict[str, str]
) -> None:
    response = api.get("/v1/health", headers={**auth, "Origin": "http://127.0.0.1:8765"})

    assert response.status_code == 403
    assert _problem(response)["type"] == "urn:indexa:problem:browser-origin"


def test_a_non_loopback_host_header_is_refused(api: TestClient, auth: dict[str, str]) -> None:
    response = api.get("/v1/health", headers={**auth, "Host": "evil.example"})

    assert response.status_code == 403
    assert _problem(response)["type"] == "urn:indexa:problem:unexpected-host"


def test_a_missing_host_header_is_a_bad_request(api: TestClient, auth: dict[str, str]) -> None:
    response = api.get("/v1/health", headers={**auth, "Host": ""})

    assert response.status_code == 400
    assert _problem(response)["type"] == "urn:indexa:problem:bad-request"


def test_a_non_local_peer_is_refused(
    api_config: ApiConfig, auth: dict[str, str], loopback: str
) -> None:
    app = create_app(api_config)
    with TestClient(app, base_url=f"http://{loopback}", client=("10.0.0.9", 50000)) as remote:
        response = remote.get("/v1/health", headers=auth)

    assert response.status_code == 403
    assert _problem(response)["type"] == "urn:indexa:problem:non-local-caller"


@pytest.mark.parametrize("host", ["127.0.0.1:8765", "localhost:8765", "[::1]:8765"])
def test_every_loopback_host_form_is_accepted(
    api: TestClient, auth: dict[str, str], host: str
) -> None:
    response = api.get("/v1/health", headers={**auth, "Host": host})

    assert response.status_code == 200


@pytest.mark.parametrize("host", ["evil.example", "127.0.0.1.evil.example:8765", "localhost.evil"])
def test_a_lookalike_host_is_refused(api: TestClient, auth: dict[str, str], host: str) -> None:
    response = api.get("/v1/health", headers={**auth, "Host": host})

    assert response.status_code == 403
    assert _problem(response)["type"] == "urn:indexa:problem:unexpected-host"


def test_a_failure_never_echoes_the_token(api: TestClient, token: str) -> None:
    response = api.get("/v1/health", headers={"Authorization": "Bearer nope"})

    assert token not in response.text
    assert "nope" not in response.text
