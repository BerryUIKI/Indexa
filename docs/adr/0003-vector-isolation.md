# ADR-003: Vector Index Isolation

- **Status:** Accepted (approved 2026-12-01)
- **Date:** 2026-12-01
- **Issue:** [#1](https://github.com/BerryUIKI/Indexa/issues/1)
- **Related:** ADR-002 (metadata isolation), ADR-008 (index consistency)

## Context

Qdrant has no row-level security. KB isolation at the vector layer can be enforced in two ways:

- **A. One Qdrant collection per KB.** Physical separation: a query against one collection cannot return points from another. Deleting a KB is a collection drop. Cross-KB search requires explicit multi-collection queries.
- **B. One shared collection with a mandatory `kb_id` payload filter.** Fewer collections and better resource utilization, but every query must carry the filter; one missing predicate is a breach.

The desktop MVP has tens of KBs, not thousands, so collection overhead is acceptable. Server Edition may reach a scale where B or a tenant-level hybrid is preferable.

## Decision

Adopt **option A** for the MVP: one Qdrant collection per KB, behind a `VectorStore` port.

### Naming and metadata

1. Collection names are opaque: `kb_<uuid>`. Never use KB names, to avoid name leakage.
2. Every point payload includes `kb_id`, `generation_id`, `doc_id`, `chunk_id`, and `content_hash`.
3. Payload indexes are created on `generation_id` and `doc_id` for filtering and reconciliation.

### Access rules

1. Business code never holds a Qdrant client. All vector access goes through `VectorStore` methods that take a `Scope`.
2. The port has no unscoped search: `search(scope, query, filter)`, `upsert(scope, points)`, `delete(scope, ids)`, `drop(scope)`.
3. The adapter asserts that `scope.kb_id` is present and that every point's payload `kb_id` matches the scope before writing.
4. Point IDs are deterministic: `uuid5(generation_id, chunk_id)`, which makes retries idempotent and supports reconciliation.

### Cross-KB access

1. Cross-KB retrieval is prohibited by default.
2. An explicitly granted federated search is a separate service: it queries each authorized KB's collection, merges results with the same RRF policy used for hybrid retrieval, tags every result with its KB, and writes an audit event.
3. There is no global collection or global index that unions KBs.

### Deletion and rebuild

1. Deleting a KB removes its metadata in SQLite and emits an outbox event; the worker drops the collection. The metadata transaction is the source of truth.
2. Vectors are derived and never backed up as a source of truth. Rebuilding an `IndexGeneration` recreates points from SQLite.
3. A failed collection drop is retried from the outbox; it never blocks the metadata deletion.

### Server Edition

Collection-per-KB remains the default until measurement (spike S6) shows that collection overhead is material. At that point, a shared collection per tenant with a mandatory `kb_id` payload filter and the same gateway/tests may be adopted through a new ADR. The `VectorStore` port keeps this change inside the adapter.

## Rationale

- A missing filter cannot cause a cross-KB read if there is no shared collection to read from.
- Collection-per-KB makes deletion, export, and per-KB diagnostics straightforward.
- The desktop scale (tens of KBs) makes the overhead negligible.
- The `VectorStore` port preserves a migration path to a shared or tenant-level layout for the Server Edition.

## Alternatives considered

**B. Shared collection with a mandatory payload filter.** Rejected for the MVP. It is more resource-efficient at large KB counts but depends on every query path applying the filter; Qdrant provides no RLS. A single missed predicate is a security incident.

**C. Shared collection per tenant with a `kb_id` filter.** A middle ground for the Server Edition. Deferred until S6 provides collection-overhead data.

## Consequences

### Positive

- Structural prevention of cross-KB vector reads.
- Deleting a KB is a collection drop; a partial failure is recoverable from the outbox.
- Per-KB snapshots and diagnostics are possible.
- Deterministic point IDs make retries idempotent.

### Negative

- Collection count grows with KB count; monitoring is required.
- Cross-KB authorized search needs explicit multi-collection queries and merge logic.
- Some Qdrant operational settings apply per collection, not globally.

### Revisit condition

Revisit when any of the following holds:

- a single tenant has more than a few hundred KBs
- collection overhead or memory is measured as material in S6
- the Server Edition requires a different sharding model

## Verification

1. **No default scope:** a search without a scope fails; there is no all-KB query path.
2. **Payload assertion:** writing a point whose payload `kb_id` differs from the scope fails.
3. **Canary suite:** a canary chunk in KB A never appears in KB B's search, export, or diagnostics.
4. **Deletion:** dropping KB A removes its collection and leaves KB B intact.
5. **Rebuild:** deleting the collection and rebuilding from SQLite restores the same point set for the active generation.
6. **Idempotency:** replaying the same outbox event produces no duplicate points.

## Open questions

1. What is the measured collection overhead in Qdrant local mode at 100 and 500 KBs? (Spike S6.)
2. Should the Server Edition use collection-per-KB or collection-per-tenant? (New ADR after S6.)
3. What is the retention window for a dropped collection's snapshot before permanent deletion?

## Approval

Accepted on 2026-12-01 by the product owner in issue #1. This decision is binding; changing it requires a superseding ADR.
