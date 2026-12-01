# ADR-008: Index Consistency Between SQLite and Qdrant

- **Status:** Accepted (approved 2026-12-01)
- **Date:** 2026-12-01
- **Issue:** [#4](https://github.com/BerryUIKI/Indexa/issues/4)
- **Related:** ADR-002 (metadata isolation), ADR-003 (vector isolation), ADR-006 (citation anchors)

## Context

SQLite is the source of truth for documents, versions, extractions, chunks, jobs, and configuration. Qdrant is a derived index used for retrieval. The two stores cannot share a transaction, so any write that changes searchable state has a crash window between the SQLite commit and the Qdrant write.

The handoff requires that indexing be idempotent where practical, that background processing survive restarts, and that interrupted imports be recoverable. Without an explicit protocol, the following failures are possible:

- SQLite commits a new chunk, but Qdrant never receives it: search silently misses content.
- Qdrant receives a point, but SQLite never records it: an orphan point survives until a rebuild.
- A retry writes the same point twice under different IDs: duplicate or stale results.
- A new index generation is built while queries still read the old one: inconsistent results.
- Qdrant is restored from a backup taken at a different time than SQLite: citations and vectors disagree.

## Decision

Adopt a **transactional outbox in SQLite**, **deterministic Qdrant point IDs**, and **reconciliation** as the consistency protocol.

### Source of truth

1. SQLite is the only source of truth for searchable state.
2. Qdrant is derived and rebuildable; it is never backed up as a source of truth.
3. A search result is valid only when it resolves to a SQLite chunk in the active `IndexGeneration`.

### Outbox

Every transaction that creates, updates, or deletes searchable chunks also writes to `index_outbox`.

```sql
CREATE TABLE index_outbox (
  id            INTEGER PRIMARY KEY,
  kb_id         TEXT NOT NULL,
  generation_id TEXT NOT NULL,
  op            TEXT NOT NULL CHECK (op IN ('upsert', 'delete', 'drop_collection')),
  chunk_id      TEXT,
  payload_hash  TEXT,
  state         TEXT NOT NULL CHECK (state IN ('pending', 'leased', 'applied', 'dead')),
  attempts      INTEGER NOT NULL DEFAULT 0,
  available_at  INTEGER NOT NULL,
  lease_owner   TEXT,
  lease_until   INTEGER,
  created_at    INTEGER NOT NULL,
  applied_at    INTEGER
) STRICT;

CREATE INDEX index_outbox_pending
  ON index_outbox (state, available_at, id);
```

Rules:

1. The outbox row is inserted in the **same SQLite transaction** as the metadata or chunk change.
2. `kb_id` is mandatory; the worker validates it before applying (ADR-002).
3. `op = 'upsert'` carries a `chunk_id` and `payload_hash`; `op = 'delete'` carries a `chunk_id`; `op = 'drop_collection'` carries a `generation_id` and no `chunk_id`.
4. The outbox is append-only until applied; it is not edited to change meaning.

### Deterministic point IDs

A Qdrant point ID is computed as:

```text
point_id = uuid5(namespace = generation_id, name = chunk_id)
```

Consequences:

- Replaying an `upsert` writes the same point, not a duplicate.
- Replaying a `delete` is a no-op if the point is already absent.
- Reconciliation can compute the expected point ID from SQLite without reading Qdrant.

### Worker protocol

1. Claim a batch inside a short SQLite write transaction:
   `SELECT` pending rows whose `available_at <= now`, ordered by `id`, then `UPDATE` them to `leased` with an owner and `lease_until`.
2. For each row, apply to Qdrant:
   - `upsert`: write the point with its payload and vector; payload includes `kb_id`, `generation_id`, `doc_id`, `chunk_id`, and `payload_hash`.
   - `delete`: delete by deterministic point ID.
   - `drop_collection`: drop the collection if it exists.
3. On success, mark the row `applied` with `applied_at` in a separate SQLite transaction.
4. On failure, increment `attempts`, compute an exponential backoff `available_at`, and return the row to `pending`. After a configured attempt limit, move it to `dead` and surface it in the index status.
5. Lease expiry allows another worker to reclaim the row. Because application is idempotent, duplicate work is safe.
6. A crash after the Qdrant write but before the `applied` mark causes a replay; the deterministic ID makes the replay harmless.

### Reconciliation

Reconciliation is a safety net, not the primary path.

1. Maintain an active generation pointer in SQLite.
2. On startup, and periodically, compare the active generation's expected chunks in SQLite with Qdrant:
   - cheap check: count plus a rolling checksum over sorted `chunk_id`s;
   - full check: paginated scroll over Qdrant points.
3. Enqueue missing chunks as `upsert` outbox rows.
4. Optionally delete points that no longer exist in SQLite after a grace period.
5. Reconciliation never switches the active generation; it only repairs the active one.

### Index generations

1. A rebuild creates a new `IndexGeneration` and enqueues all chunks for it.
2. The worker fills the new generation while the old one remains active.
3. After verification, the active pointer switches atomically in SQLite.
4. The old generation is retained for rollback and removed only after the retention window.
5. Queries read only the active generation; outbox rows carry their generation.

### Backup and restore

1. Back up SQLite and blobs only.
2. On restore, mark all generations dirty and run reconciliation or a rebuild before serving search.
3. Qdrant snapshots are optional operational aids, never the recovery source of truth.

### Observability

Expose per-KB and per-generation:

- outbox depth, oldest pending age, retry count, dead-letter count
- indexing state (`pending`, `indexing`, `ready`, `degraded`)
- reconciliation results (missing, orphaned, repaired)

## Rationale

- The outbox makes the SQLite commit the single decision point; Qdrant converges.
- Deterministic IDs make retries and crash recovery idempotent without coordination.
- Reconciliation repairs drift caused by crashes, manual operations, or Qdrant loss.
- Generations allow rebuilds and model changes without disturbing active search.
- The protocol works for Qdrant local mode and server mode, and for a future PostgreSQL metadata store.

## Alternatives considered

**Synchronous dual write with retry.** The request writes SQLite and Qdrant in sequence. Rejected: a crash between the two writes loses the index update, and retries cannot distinguish a missing write from a duplicate.

**Qdrant as the source of truth.** Rejected: vectors do not contain document structure, versions, claims, or citations, and Qdrant cannot serve as the metadata store.

**Rebuild the index on every startup.** Rejected: too slow for large libraries and unnecessary when reconciliation can repair drift.

**A distributed transaction or two-phase commit.** Rejected: Qdrant does not support it, and the operational complexity is disproportionate for a local-first product.

## Consequences

### Positive

- Crash recovery is well-defined and testable.
- Retries are idempotent; duplicate points do not accumulate.
- Qdrant loss is recoverable from SQLite.
- Index rebuilds are isolated by generation and reversible.
- Per-KB isolation is preserved in the outbox.

### Negative

- Search is eventually consistent with the latest SQLite commit; the UI must show indexing state.
- The outbox adds a write per chunk change and requires cleanup.
- Reconciliation has a cost; it must be scheduled and bounded.
- Dead-letter rows need a user-visible recovery path.

## Verification

Spike S7 must demonstrate:

1. Kill the process after the SQLite commit but before the Qdrant write; on restart, the point is applied exactly once.
2. Kill the process after the Qdrant write but before marking `applied`; on restart, the replay is idempotent.
3. Kill during a batch; completed rows stay applied, pending rows resume, and no point is missing.
4. Delete the Qdrant data directory; rebuild from SQLite and obtain the same point set.
5. Expire a lease and confirm another worker reclaims the row without duplicating effects.
6. Force repeated failures and confirm the row reaches `dead` with a visible status.
7. Verify the active-generation pointer never exposes a partially built generation.

## Invariants

| ID | Invariant |
|---|---|
| S1 | A searchable chunk is committed in SQLite before any Qdrant write for it |
| S2 | Every outbox row carries `kb_id` and `generation_id` |
| S3 | Point IDs are deterministic: `uuid5(generation_id, chunk_id)` |
| S4 | Replaying any outbox operation is idempotent |
| S5 | Queries read only the active generation |
| S6 | Qdrant loss is recoverable from SQLite alone |
| S7 | Orphan points are detectable and repairable |
| S8 | Dead-letter rows are visible and actionable |

## Open questions

1. Batch size, lease duration, and backoff parameters need defaults from S7 measurements.
2. Should reconciliation run on every startup, or on a schedule plus after unclean shutdown?
3. What is the outbox retention window after `applied`?
4. How should dead-letter rows be surfaced and retried in the UI?
5. Does Qdrant local mode recover cleanly after a kill, or does it require a rebuild? (S7.)

## Approval

Approved on 2026-12-01 as part of the agreed G2 sequence (#4 → S7) directed by the product owner.
