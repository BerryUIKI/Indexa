"""Error responses in ``application/problem+json`` (ADR-015).

Every error the API returns — including the ones FastAPI would generate itself —
is an RFC 9457 problem document. A client therefore has one shape to parse and
one field to branch on.

The ``type`` member identifies the problem. It is a URN rather than an https URL
because this repository cannot promise that a documentation site will keep
resolving for the life of the contract::

    urn:indexa:problem:knowledge-base-not-found

ADR-002 invariant I8 also applies here: a problem never names a Knowledge Base,
Source, or Document that the caller did not already name in the request.
"""

from __future__ import annotations

from collections.abc import Mapping

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

PROBLEM_MEDIA_TYPE = "application/problem+json"
TYPE_PREFIX = "urn:indexa:problem:"


class ProblemDetail(BaseModel):
    """RFC 9457 problem details."""

    type: str = Field(description="Problem type URI, for example urn:indexa:problem:not-found.")
    title: str = Field(description="Short, human-readable summary of the problem type.")
    status: int = Field(description="HTTP status code.")
    detail: str = Field(description="Explanation specific to this occurrence.")
    instance: str = Field(description="Path of the request that produced the problem.")


class Problem(Exception):
    """An error that the API renders as a problem document."""

    def __init__(
        self,
        status: int,
        code: str,
        title: str,
        detail: str,
        headers: Mapping[str, str] | None = None,
    ) -> None:
        super().__init__(detail)
        self.status = status
        self.code = code
        self.title = title
        self.detail = detail
        self.headers = dict(headers or {})


def problem(
    status: int,
    code: str,
    title: str,
    detail: str,
    headers: Mapping[str, str] | None = None,
) -> Problem:
    """Build a :class:`Problem` for raising from a handler."""
    return Problem(status, code, title, detail, headers)


def not_found(kind: str, *, container: str = "this Knowledge Base") -> Problem:
    """A 404 that reads the same whether the row is absent or out of scope."""
    slug = kind.lower().replace(" ", "-")
    return problem(
        404,
        f"{slug}-not-found",
        f"{kind} not found",
        f"No {kind} with that id exists in {container}.",
    )


def _document(request: Request, exc: Problem) -> JSONResponse:
    payload = ProblemDetail(
        type=f"{TYPE_PREFIX}{exc.code}",
        title=exc.title,
        status=exc.status,
        detail=exc.detail,
        instance=request.url.path,
    )
    return JSONResponse(
        status_code=exc.status,
        content=payload.model_dump(),
        media_type=PROBLEM_MEDIA_TYPE,
        headers=exc.headers,
    )


_STATUS_CODES = {
    400: ("bad-request", "Bad Request"),
    401: ("unauthorized", "Unauthorized"),
    403: ("forbidden", "Forbidden"),
    404: ("not-found", "Not Found"),
    405: ("method-not-allowed", "Method Not Allowed"),
    409: ("conflict", "Conflict"),
    413: ("payload-too-large", "Payload Too Large"),
    415: ("unsupported-media-type", "Unsupported Media Type"),
    500: ("internal-error", "Internal Server Error"),
    503: ("unavailable", "Service Unavailable"),
}


def install(app: FastAPI) -> None:
    """Register the handlers that make every error a problem document."""

    @app.exception_handler(Problem)
    async def _handle_problem(request: Request, exc: Problem) -> JSONResponse:
        return _document(request, exc)

    @app.exception_handler(StarletteHTTPException)
    async def _handle_http(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code, title = _STATUS_CODES.get(exc.status_code, ("http-error", "HTTP Error"))
        detail = exc.detail if isinstance(exc.detail, str) else title
        return _document(
            request,
            Problem(
                status=exc.status_code,
                code=code,
                title=title,
                detail=detail,
                headers=getattr(exc, "headers", None),
            ),
        )

    @app.exception_handler(RequestValidationError)
    async def _handle_validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        issues = []
        for error in exc.errors():
            location = ".".join(str(part) for part in error.get("loc", ()))
            issues.append(f"{location}: {error.get('msg', 'invalid value')}")
        return _document(
            request,
            Problem(
                status=422,
                code="validation-error",
                title="Request validation failed",
                detail="; ".join(issues) or "The request body or query is invalid.",
            ),
        )

    @app.exception_handler(Exception)
    async def _handle_unexpected(request: Request, exc: Exception) -> JSONResponse:
        # Starlette logs the traceback; the response says nothing about it, so a
        # message cannot become a channel for internal state.
        return _document(
            request,
            Problem(
                status=500,
                code="internal-error",
                title="Internal Server Error",
                detail="The request failed and was logged.",
            ),
        )


PROBLEM_SCHEMA_REF = {"$ref": "#/components/schemas/ProblemDetail"}


def response_document(description: str) -> dict[str, object]:
    """An OpenAPI response object for a problem of the given kind."""
    return {
        "description": description,
        "content": {PROBLEM_MEDIA_TYPE: {"schema": PROBLEM_SCHEMA_REF}},
    }


def hoist_schema(document: dict[str, object]) -> dict[str, object]:
    """Register :class:`ProblemDetail` as a component instead of inlining it.

    Every operation returns problems, so an inline copy would repeat the same
    twenty lines about forty times and bury the parts of the contract that differ.
    Idempotent: the document is cached by FastAPI and may pass through twice.
    """
    components = document.setdefault("components", {})
    assert isinstance(components, dict)
    schemas = components.setdefault("schemas", {})
    assert isinstance(schemas, dict)
    schemas["ProblemDetail"] = ProblemDetail.model_json_schema()

    paths = document.get("paths", {})
    assert isinstance(paths, dict)
    for item in paths.values():
        if not isinstance(item, dict):
            continue
        for operation in item.values():
            if not isinstance(operation, dict):
                continue
            for response in operation.get("responses", {}).values():
                content = response.get("content", {}) if isinstance(response, dict) else {}
                if PROBLEM_MEDIA_TYPE in content:
                    content[PROBLEM_MEDIA_TYPE]["schema"] = PROBLEM_SCHEMA_REF
    return document


# Declared on every router so the contract says what a client actually receives.
COMMON_RESPONSES: dict[int | str, dict[str, object]] = {
    401: response_document("The bearer token is missing or does not match this launch."),
    403: response_document("The caller is not a loopback peer or sent a browser Origin header."),
    422: response_document("A path, query, or body value did not validate."),
    500: response_document("An unexpected failure. The detail is deliberately empty."),
}
