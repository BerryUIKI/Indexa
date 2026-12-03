# ADR-015: Local Service Boundary and HTTP API v1

- **Status:** Accepted (approved 2026-12-03)
- **Date:** 2026-12-03
- **Issue:** [#9](https://github.com/BerryUIKI/Indexa/issues/9) (G3)
- **Related:** ADR-001 (single core), ADR-002 (KB isolation), ADR-006 (citation anchors), ADR-012 (tenancy)

## Context

The desktop application is a Tauri 2 shell and one Python core, running as separate
processes. ADR-001 makes that core the only implementation, shared with the
Server Edition, so whatever boundary sits between them becomes a public contract
rather than an internal detail.

Three properties make the choice expensive to reverse:

1. **It is a security boundary.** A loopback socket is reachable by every process
   on the machine and by any web page the user's browser loads. "Local" is not
   "private".
2. **It carries the corpus.** Every Knowledge Base, Source, and Evidence anchor
   is reachable through it. ADR-002's isolation guarantees have to survive the
   boundary, not stop at the repository layer.
3. **It is the first thing a second client depends on.** The evaluation harness
   from ADR-011 and the future Server Edition will call the same routes, so
   versioning and error shape have to be decided before anything ships against
   them.

The renderer also handles untrusted content: documents are data, but a document
can drive a bug in the webview. Any secret the renderer can read is one bug away
from leaving the machine.

## Decision

### Transport and binding

1. JSON over HTTP/1.1 on a loopback socket.
2. The host must be `127.0.0.1`, `::1`, or `localhost`. The core refuses to start
   with any other value. Remote binding is a Server Edition decision and is not
   anticipated here.
3. The port defaults to `0`, so the operating system assigns a free one. When the
   database is migrated, audited, and the socket is accepting, the process prints
   exactly one line to stdout:

   ```text
   INDEXA_API_READY port=51234
   ```

   That line is the entire handshake. The shell parses it and nothing else.

### Authentication

4. One bearer token per launch. The shell generates it with
   `secrets.token_urlsafe(32)`, passes it in `INDEXA_API_TOKEN`, and never writes
   it to disk or puts it in `argv` — `argv` is visible to every process listing on
   the machine.
5. The token is required on **every** route, health included. There is no
   unauthenticated surface to enumerate.
6. Only the shell holds it. The renderer calls Tauri commands; Rust makes the HTTP
   calls. This is what allows a single launch-scoped secret to be sufficient: it
   is never in the same origin as untrusted content.

### Request guard

7. Four checks run before any handler, in this order: loopback peer, loopback
   `Host`, no `Origin` header, valid token.
8. Rejecting every request that carries `Origin` is deliberate. Nothing at the API
   origin serves HTML, so a request with an origin came from somewhere else.
9. No CORS headers are emitted, and no preflight is answered.

### Errors

10. Every error is an RFC 9457 `application/problem+json` document, including the
    ones the framework would otherwise generate itself.
11. `type` is `urn:indexa:problem:<code>`, for example
    `urn:indexa:problem:knowledge-base-not-found`. Clients branch on it.
12. `detail` never names an entity the caller did not name. A missing row and an
    out-of-scope row produce byte-identical problems apart from `instance`, which
    echoes the caller's own path (ADR-002 invariant I8).

### Contract and versioning

13. The path prefix is `/v1`.
14. The document is generated from the application, committed as
    `openapi/indexa-v1.json`, and a test fails when the committed copy is stale. A
    route change that is not accompanied by a regenerated document does not merge.
15. Within `/v1` the contract changes **additively only**. Adding a route, an
    optional query parameter, or a response field is compatible. Removing a field,
    changing a type, or changing what an operation means requires `/v2`.
16. The server serves no `/docs`, `/redoc`, or `/openapi.json`. The contract is a
    file in this repository; the API origin serves JSON and nothing else.

### Scope at the boundary

17. Every `/v1/knowledge-bases/{kb_id}/…` route resolves the Knowledge Base in the
    tenant before looking at anything inside it, so a missing KB is a 404 rather
    than an empty list.
18. The API package contains no SQL. It receives a session that hands out
    scope-bound repositories, so the boundary cannot introduce a query that omits
    its scope.

## Rationale

**Why HTTP rather than stdio.** The same core must later be reachable over a
network by the Server Edition. An HTTP boundary keeps one contract for both
deployments, lets the evaluation harness drive the real code path, and can be
inspected with ordinary tools. A stdio protocol would bind the contract to the
shell's process management.

**Why a token even on loopback.** DNS rebinding lets a web page reach `127.0.0.1`
under a name the attacker controls; the `Host` check stops that case, and the token
stops a direct fetch from any local process. The token is per launch because it
must not outlive the process that owns it.

**Why the renderer never holds it.** Documents are untrusted input. In a webview,
untrusted input plus a secret in the same origin is one bug away from exfiltration.
Moving the token to Rust removes the class rather than reducing the odds.

**Why a committed document rather than only runtime generation.** A document that
exists only at runtime is not reviewed. Committing it turns every contract change
into a diff, and the drift test makes the two impossible to separate.

## Alternatives considered

**stdio JSON-RPC.** Rejected: binds the contract to the shell, is unusable by the
harness or the Server Edition, and is harder to inspect.

**Unix domain socket or named pipe.** Rejected: better loopback semantics, but
platform-specific and not portable to the Server Edition. A revisit option if local
port squatting becomes a demonstrated problem.

**No token, loopback only.** Rejected: any local process, and any rebinding page,
could read the corpus.

**Token available to the renderer.** Rejected: puts the secret in the same origin
as untrusted content.

**Hand-written OpenAPI.** Rejected: it drifts from the implementation, and the
failure mode is a document that lies.

**Serve `/docs` for convenience.** Rejected: it serves HTML from the API origin,
which undermines the no-browser-origin rule and adds an unauthenticated surface.

## Consequences

### Positive

- One contract serves the shell, the evaluation harness, and the Server Edition.
- The launch token is unreachable from web content.
- Errors are uniform and machine-branchable.
- The contract is reviewed because it is a file.
- The API cannot bypass Knowledge Base scoping: it has no SQL and receives only
  scoped repositories.

### Negative

- A SQLite connection is opened per request. This is right for one local user and
  should be revisited if a request path appears in a latency budget.
- There is no HTML API explorer on the running server; developers read the
  committed document.
- The additive-only rule will eventually force a `/v2` and a period of two
  supported versions. That is the intended cost of not breaking clients.
- One token has no scopes. Per-principal authorization is Server Edition work and
  is not created here.

### Revisit conditions

- Server Edition, which needs remote binding, per-principal authorization, and
  row-level security.
- A demonstrated local port-squatting problem.
- A second local client that cannot plausibly go through the shell.

## Verification

1. `tests/test_api_security.py` — each of the four guard conditions fails on its
   own, and a failure never echoes the token.
2. `tests/test_api_process.py` — a real process starts, announces a port, answers
   health with the token, refuses without it, and refuses to start when no token is
   configured.
3. `tests/test_api_isolation.py` — canaries never cross Knowledge Bases through any
   route, and a foreign-KB 404 is identical to an unknown-KB 404.
4. `tests/test_api_evidence.py` and `tests/test_anchors.py` — anchors resolve by
   code point for CJK and emoji; a tampered extraction is reported invalid with its
   new slice, never redirected.
5. `tests/test_openapi.py` — the committed document equals the generated one; every
   operation declares security and its failure modes; every error response is
   `application/problem+json`; every `$ref` resolves.
6. `tools/check_dependencies.py` — both runtime dependencies have a recorded
   licence.

## Open questions

1. Is one token per launch enough, or should it also rotate on a timer?
2. Should the shell receive the port on a duplicated file descriptor instead of a
   stdout line? stdout is simpler and observable; a descriptor is harder to
   interleave with log output.
3. When Server Edition adds principals, does `/v1` gain an acting-principal header,
   or does the route set change?
4. Do problem documents need a request id, given telemetry is off by default?

## Approval

Accepted on 2026-12-03 by the product owner in issue #9. This decision is binding;
changing it requires a superseding ADR.

The open questions above do not change the decision. They are refinements that can
be settled by implementation, and the ones that would alter the contract — a
rotating token, an acting-principal header — would be visible as an additive change
to `/v1` or as a `v2`.
