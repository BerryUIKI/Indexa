# ADR-002: Knowledge Base Metadata Isolation

- **Status:** Accepted (approved 2026-12-01)
- **Date:** 2026-12-01
- **Issue:** [#1](https://github.com/BerryUIKI/Indexa/issues/1)
- **Related:** ADR-003 (vector isolation), ADR-012 (server tenancy)

## Context

The Knowledge Base (KB) is the primary data and security boundary. The desktop product is single-user; the Server Edition will be multi-tenant. SQLite has no row-level security, while PostgreSQL does.

Two enforcement models were considered:

- **A. One SQLite database per KB.** Physical isolation; delete/export is a file operation; corruption is contained. But migrations must run across N databases, connections and cross-KB administration grow with KB count, and the model does not map to a multi-tenant PostgreSQL deployment.
- **B. One database per installation with row-level KB scoping.** One migration path, one connection pool, simple cross-KB administration, and a direct mapping to PostgreSQL with row-level security later. Isolation depends on the storage layer enforcing a scope.

The architecture review recommended B, with structural constraints and negative tests.

## Decision

Adopt **option B**: a single SQLite database per installation, with KB scoping enforced by schema and the storage layer.

### Schema rules

1. Every user-data table has `kb_id TEXT NOT NULL`.
2. Business keys are unique on `(kb_id, id)`; a table's primary key is either `(kb_id, id)` or `id` with a unique constraint on `(kb_id, id)`.
3. Every reference uses a composite foreign key that includes `kb_id`, for example:

   ```sql
   CREATE TABLE documents (
     id      TEXT NOT NULL,
     kb_id   TEXT NOT NULL,
     title   TEXT NOT NULL,
     PRIMARY KEY (kb_id, id)
   ) STRICT;

   CREATE TABLE chunks (
     id          TEXT NOT NULL,
     kb_id       TEXT NOT NULL,
     document_id TEXT NOT NULL,
     text        TEXT NOT NULL,
     PRIMARY KEY (kb_id, id),
     FOREIGN KEY (kb_id, document_id)
       REFERENCES documents (kb_id, id) ON DELETE CASCADE
   ) STRICT;
   ```

4. `PRAGMA foreign_keys = ON` is set on every connection.
5. Deleting a KB is a scoped transaction plus an outbox event. It removes the KB's rows, vectors, and managed blobs; it never touches source files or other KBs.

### Scope rules

1. The storage layer exposes repositories constructed with an explicit `Scope(tenant_id, kb_id, principal_id)`. There is no unscoped constructor and no default scope.
2. Every repository method uses the scope's `kb_id` in its predicates and writes.
3. SQL is written only inside `storage/`. An architecture test fails if SQL appears outside that package.
4. A startup schema audit introspects `sqlite_master` and fails if any user-data table lacks `kb_id` or any reference lacks `kb_id` in its foreign key.

### Deduplication rules

1. Deduplication is strictly per KB: `content_blobs` is keyed by `(kb_id, content_hash)` and blobs live under `blobs/{kb_id}/{hash[:2]}/{hash}`.
2. No cross-KB hash lookup is exposed. Importing content that exists in another KB creates a new Source in the target KB and does not reveal the other KB's existence.
3. Error messages are uniform ("not accessible") and do not distinguish "missing" from "belongs to another KB".

### Export and backup

- Per-KB export is a logical operation: a manifest plus rows and blobs filtered by `kb_id`.
- A full backup may contain all KBs, but restore and export are always scoped.
- Per-KB encryption is not part of this decision; see the revisit condition.

### Server Edition

The same schema shape is retained with `tenant_id` added. PostgreSQL row-level security will be a second line of defense (ADR-012). The composite foreign key and `Scope` rules remain.

## Rationale

- One migration path and one connection pool; no N-database migration runner.
- Composite foreign keys make cross-KB references impossible at the schema level.
- The model maps directly to PostgreSQL with tenant/KB scoping and RLS.
- Cross-KB administration (listing, storage statistics, deletion confirmation) is simple.
- The residual risk is a storage-layer bug that omits a predicate; this is mitigated by scoped repositories, SQL confinement, schema audits, and canary tests.

## Alternatives considered

**A. Database per KB.** Rejected for the MVP. It offers the strongest physical isolation and per-KB encryption, but requires cross-database migrations and connections, complicates cross-KB administration, and does not map to the Server Edition. It remains a valid export form and a revisit option.

**C. Shared database without composite keys.** Rejected. Relying only on repository filters without schema-level constraints is too weak for a "hard isolation" requirement.

## Consequences

### Positive

- One schema version per installation; simpler upgrades and backups.
- Foreign keys prevent cross-KB references.
- Server migration is a configuration and RLS change, not a data-model rewrite.
- Per-KB export and deletion are well-defined logical operations.

### Negative

- Isolation is enforced by the storage layer, not by the database engine; a bug inside that layer can cross KBs.
- SQLite cannot provide row-level security; the Server Edition must add RLS.
- A single database file contains all KBs, so per-KB file-level encryption is not available.

### Revisit condition

Revisit option A if any of the following becomes a requirement:

- per-KB encryption at rest with independent keys
- physical separation of KB data for compliance
- a deployment where the application process must not be able to open another KB's data at all

## Verification

1. **Schema audit:** startup and CI fail if a user-data table lacks `kb_id` or a foreign key omits it.
2. **Composite FK test:** inserting a chunk whose `kb_id` differs from its document's `kb_id` fails.
3. **Scope test:** constructing a repository without a scope fails at the type level; a missing scope at runtime is an error, never a default.
4. **Canary suite:** two KBs contain unique canary strings; every surface (API, repository, search, export, logs, errors, agent tools) is tested to ensure no canary crosses.
5. **Deletion test:** deleting KB A leaves KB B intact and never touches source files.
6. **Dedup test:** identical content in two KBs is deduplicated within each KB only; no cross-KB existence signal is observable.

## Invariants

| ID | Invariant |
|---|---|
| I1 | Every user-data table has `kb_id NOT NULL` |
| I2 | Every cross-table reference includes `kb_id` in a composite foreign key |
| I3 | Every repository method requires an explicit `Scope` |
| I4 | SQL exists only in the storage layer |
| I5 | Cross-KB references are impossible at the schema level |
| I6 | Deduplication and hash queries never cross KBs |
| I7 | Per-KB export and deletion are logically scoped |
| I8 | Error messages do not reveal the existence of other KBs |

## Open questions

1. Is per-KB encryption at rest a near-term requirement? If yes, option A should be reconsidered before schema freeze.
2. Should the full backup be encrypted at the file level, and who holds the key?
3. What is the retention policy for deleted KB rows and blobs before physical purge?

## Approval

Accepted on 2026-12-01 by the product owner in issue #1. This decision is binding; changing it requires a superseding ADR.
