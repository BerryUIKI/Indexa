# API v1

- **Status:** implemented 2026-12-03 on `main`
- **Contract:** [`openapi/indexa-v1.json`](../openapi/indexa-v1.json)
- **Decision:** [ADR-015](adr/0015-local-service-boundary.md)
- **Gates:** G3 Engineering base

The Python core serves a JSON API on a loopback socket. The Tauri shell calls it;
the renderer never does. The same routes will be called by the evaluation harness
and, later, by the Server Edition.

## Running it

The process reads its configuration from the environment and nothing else:

| Variable | Required | Meaning |
|---|---|---|
| `INDEXA_API_TOKEN` | yes | Bearer token for this launch. At least 32 characters. |
| `INDEXA_DB_PATH` | yes | Path to the SQLite file. Created and migrated if absent. |
| `INDEXA_API_HOST` | no | Loopback host. Default `127.0.0.1`. |
| `INDEXA_API_PORT` | no | Port. Default `0`, meaning the operating system assigns one. |
| `INDEXA_SHUTDOWN_ON_STDIN` | no | When `1`, exit cleanly as soon as stdin closes. The shell sets it; a hand-started process should not. |

```powershell
$env:INDEXA_API_TOKEN = [Convert]::ToBase64String([Security.Cryptography.RandomNumberGenerator]::GetBytes(32))
$env:INDEXA_DB_PATH = "$PWD\indexa.db"
uv run python -m indexa.api
```

It prints one line when it is ready to serve, after the database has been migrated
and audited:

```text
INDEXA_API_READY port=51234
```

## Calling it

Every request needs the bearer token, health included:

```powershell
curl.exe -H "Authorization: Bearer $env:INDEXA_API_TOKEN" "http://127.0.0.1:51234/v1/health"
```

The guard refuses a request for any of these reasons, in this order:

| Condition | Status | `type` |
|---|---|---|
| The peer is not loopback | 403 | `urn:indexa:problem:non-local-caller` |
| `Host` is not `127.0.0.1`, `localhost`, or `::1` | 403 | `urn:indexa:problem:unexpected-host` |
| The request carries `Origin` | 403 | `urn:indexa:problem:browser-origin` |
| The token is missing or wrong | 401 | `urn:indexa:problem:unauthorized` |

The `Origin` rule is not decoration: it is why the token can stay out of the
renderer. See ADR-015.

## Errors

Every error — including a validation failure the framework would normally render
itself — is an RFC 9457 problem document:

```json
{
  "type": "urn:indexa:problem:knowledge-base-not-found",
  "title": "Knowledge Base not found",
  "status": 404,
  "detail": "No Knowledge Base with that id exists in this installation.",
  "instance": "/v1/knowledge-bases/nope"
}
```

Branch on `type`. `instance` echoes the path the caller sent; `detail` never names
anything the caller did not already name, so a missing row and an out-of-scope row
are indistinguishable (ADR-002 invariant I8).

## Routes

| Method | Path | Returns |
|---|---|---|
| GET | `/v1/health` | `status`, application `version`, `schema_version` |
| GET | `/v1/knowledge-bases` | Page of Knowledge Bases |
| GET | `/v1/knowledge-bases/{kb_id}` | One Knowledge Base |
| GET | `/v1/knowledge-bases/{kb_id}/sources` | Page of Sources, optional `state` filter |
| GET | `/v1/knowledge-bases/{kb_id}/sources/{source_id}` | One Source with its current locations |
| GET | `/v1/knowledge-bases/{kb_id}/documents` | Page of Documents, optional `source_id` filter |
| GET | `/v1/knowledge-bases/{kb_id}/documents/{document_id}` | One Document |
| GET | `/v1/knowledge-bases/{kb_id}/evidence/{evidence_span_id}` | An anchor resolved to text |

List endpoints take `limit` (1–200, default 50) and `offset` and return
`{"items", "total", "limit", "offset"}`.

Timestamps are RFC 3339 in UTC. The database stores epoch milliseconds; that is a
storage detail.

## Resolving a citation

`GET /v1/knowledge-bases/{kb_id}/evidence/{evidence_span_id}` is the primitive
behind ADR-006 and the CIT-1 gate. It returns the sliced quote, the hash algorithm,
and whether the quote still matches:

```json
{
  "evidence_span_id": "…",
  "status": "ok",
  "invalid_reason": null,
  "quote": "the exact text the anchor names",
  "quote_hash": "…",
  "hash_algo": "sha256",
  "char_start": 120,
  "char_end": 152,
  "extraction_id": "…",
  "content_version_id": "…",
  "document_id": "…",
  "source_id": "…",
  "offset_encoding_version": "unicode-code-point-v1",
  "page_start": null,
  "page_end": null,
  "section_path": null
}
```

Offsets are Unicode code points, not bytes and not UTF-16 units. A tampered
extraction returns `status: "invalid"` with `invalid_reason: "quote-hash-mismatch"`
and the slice the anchor now points at — never a redirect to newer text. A span
that falls outside the extraction returns `invalid_reason: "span-out-of-range"` and
`quote: null`.

## Changing the contract

The document is generated from the application and committed. After changing a
route:

```powershell
uv run python tools/export_openapi.py
uv run pytest tests/test_openapi.py
```

The test fails when the committed file and the code disagree, so a contract change
cannot arrive without a diff.

Within `/v1` the rules are additive only: a new route, an optional query
parameter, a new response field. Removing a field, changing a type, or changing
what an operation means requires `/v2`.

## What is not here yet

- Write routes. They arrive with the ingestion service that owns their transaction
  boundaries.
- Search and answer endpoints. They need the retrieval pipeline from G4.
- Per-principal authorization. The desktop has one principal (ADR-012); the token
  carries no scopes.

## References

- [ADR-015: Local service boundary and HTTP API v1](adr/0015-local-service-boundary.md)
- [ADR-002: Knowledge Base metadata isolation](adr/0002-kb-metadata-isolation.md)
- [ADR-006: Citation anchors and versioning](adr/0006-citation-anchors.md)
- [Schema v1](schema-v1.md)
