# Schema v1

- **Status:** implemented 2026-12-02 on `main`
- **Source of truth:** [`src/indexa/storage/migrations/0001_schema_v1.sql`](../src/indexa/storage/migrations/0001_schema_v1.sql)
- **Gates:** G3 Engineering base

Schema v1 turns the accepted data-model decisions into tables, keys, and
constraints. It is the first application code in the repository.

## How it is applied and checked

```powershell
uv sync --locked
uv run pytest
```

The migration runner applies numbered `.sql` files forward only, records each
version with a SHA-256 checksum in `schema_migrations`, and refuses to start if an
already-applied migration was edited.

At startup and in CI, the schema audit introspects `sqlite_master` and fails on any
isolation violation. It checks the database that exists, not the migration text, so
anything a future migration adds is audited too.

## Additive migrations

- `0002_ingest_observations.sql` — adds nullable `size_bytes` and `mtime_ns` to
  `source_locations`, so a manual rescan can skip hashing a file whose metadata is
  unchanged. No table or constraint changes; the audit covers the table unchanged.
- `0003_extraction_sections_and_immutability.sql` — adds `sections_json` to
  `extractions` for the Markdown section tree and adds an `extractions_immutable`
  trigger that refuses every change except `is_current`, so re-parsing must
  insert a new row (ADR-006).
- `0004_index_jobs.sql` — adds `jobs`, the persisted state for import, parse,
  and index jobs: immutable `payload`, resumable `checkpoint`, visible
  `progress`/`total`, `result`, and `error` (ADR-008, issue #16). The audit covers
  the new KB-scoped table unchanged.

## Tables

| Group | Tables | ADR |
|---|---|---|
| Tenancy | `tenants`, `principals` | 012 |
| Knowledge Base | `knowledge_bases` | 002, 012 |
| Identity chain | `sources`, `source_locations`, `documents`, `content_versions`, `extractions` | 004 |
| Index | `index_generations`, `chunks`, `index_outbox` | 008 |
| Jobs | `jobs` | 008 |
| Deduplication | `content_blobs` | 002 |
| Claims | `claims`, `evidence_spans`, `claim_occurrences`, `claim_evidence_spans`, `claim_evidence_claims`, `claim_relations`, `inference_steps` | 007 |
| Artifacts | `artifacts`, `artifact_versions`, `artifact_claims`, `verifications` | 007 |
| Audit | `audit_events` | 012 |
| Infrastructure | `schema_migrations` | — |

Every table is `STRICT`. Every table that holds Knowledge Base data carries
`tenant_id` and `kb_id`, and every reference to it is a composite foreign key over
both columns.

## Enforcement matrix

Structural means the database rejects the operation. Audited means CI and startup
check it. Deferred means the constraint needs code that does not exist yet.

| Invariant | Enforcement |
|---|---|
| ADR-002 I1 — every user-data table has `kb_id NOT NULL` | Audited (`schema_audit`) |
| ADR-002 I2 — every reference includes `kb_id` in a composite FK | Structural + audited |
| ADR-002 I3 — every repository method requires a `Scope` | Structural (`ScopedRepository` has no unscoped constructor) + audited (`test_repositories`) |
| ADR-002 I4 — SQL exists only in `storage/` | Audited (`test_sql_confinement`) |
| ADR-002 I5 — cross-KB references impossible | Structural (`test_isolation`) |
| ADR-002 I6 — deduplication never crosses KBs | Structural (`content_blobs` key) |
| ADR-002 I7 — export and deletion are scoped | Deferred |
| ADR-002 I8 — errors do not reveal other KBs | Deferred |
| ADR-007 C1 — AI claim records model and prompt version | Structural (`CHECK`) |
| ADR-007 C3, C9 — evidence anchors an immutable extraction; referenced evidence cannot be deleted | Structural (`ON DELETE RESTRICT`) |
| ADR-007 C4 — a generated claim is never rendered as a source claim | Structural (trigger on `artifact_claims`) |
| ADR-007 C7 — artifact versions are immutable | Structural (trigger allows only `is_stale`) |
| ADR-007 C8 — claim, evidence, and artifact share a KB | Structural (composite FKs) |
| ADR-007 C2 — every source claim has an occurrence | Deferred (needs the ingestion order) |
| ADR-007 C5 — contradictions are explicit | Deferred (policy, not schema) |
| ADR-007 C6 — multi-hop conclusions have an inference step | Deferred (needs the generation pipeline) |
| ADR-007 C10 — every published citation has a verification | Deferred (needs the rendering gate) |
| ADR-008 S2 — every outbox row carries `kb_id` and `generation_id` | Structural |
| ADR-008 S3 — deterministic point ids | Implemented (`point_id`, `chunks` ids; see [Indexing v1](indexing-v1.md)) |
| ADR-008 S5 — queries read only the active generation | Structural (partial unique index + `CHECK (is_active = 0 OR state = 'ready')`); queries resolve the active generation in code |
| ADR-008 S1, S4, S6, S7, S8 — commit ordering, idempotency, rebuild, reconciliation, dead letters | Implemented (`indexing` package and `jobs` table; see [Indexing v1](indexing-v1.md)) |
| ADR-012 — tenant boundary and principal identity | Structural + audited |

## Decisions taken while writing schema v1

These are choices the ADRs left open or could not express. Each is visible in the
migration file with a comment.

1. **Source location uniqueness** — ADR-004 says both "only one row per Source is
   current" and "hard links: one Source with several current locations". The schema
   makes uniqueness per path and allows several current rows per Source. Resolved by
   [ADR-014](adr/0014-source-location-uniqueness.md).
2. **`content_versions` belongs to both a Source and a Document.** ADR-004 draws
   it under Source; multi-document containers require a per-document version. Both
   foreign keys exist and a composite key pins the document to its source, so the
   two can never disagree.
3. **`index_outbox` carries `tenant_id`.** ADR-008's DDL predates ADR-012, which
   requires a tenant on every scoped table.
4. **`audit_events` is tenant-scoped, not KB-scoped.** A KB deletion is itself an
   audit event, so `kb_id` is nullable and carries no foreign key.
5. **Deleting a Knowledge Base is two-phase.** The outbox cascades from
   `knowledge_bases`; deleting rows first would discard a pending `drop_collection`
   event and leak the Qdrant collection.
6. **`grants`, `roles`, `tenant_memberships`, and `jobs` are not in schema v1.**
   The first three are Server Edition (ADR-012); `jobs` belongs to the ingestion
   pipeline and will be designed with it. Adding a table later is a forward
   migration; adding `tenant_id` to twenty existing tables is not, which is why the
   tenancy columns are reserved now and these tables are not.

## Repository layer

`indexa.storage.repositories` binds every read to a scope. The isolation guarantee
comes from the class shape rather than from each method remembering a predicate:

- Constructing a repository without a real scope raises.
- Every read goes through `_select`, which prepends `tenant_id = ? AND kb_id = ?`.
  A subclass cannot return another KB's rows without bypassing the base class.
- A test fails the build if a concrete repository calls `.execute(` itself.

There are two bases. `ScopedRepository` takes a `Scope(tenant_id, kb_id,
principal_id)` and is what almost everything uses. `TenantScopedRepository` takes a
`TenantScope(tenant_id, principal_id)` and exists for `knowledge_bases`, which has
no `kb_id` column because it is the thing KB scoping points at.

Schema v1 ships `KnowledgeBaseRepository`, `SourceRepository`,
`DocumentRepository`, `ContentRepository`, `ExtractionRepository`, and
`EvidenceRepository`; issue #16 adds `JobRepository`, `GenerationRepository`,
`ChunkRepository`, and `IndexOutboxRepository`. `EvidenceRepository.resolve`
joins an anchor to its extraction, document, and source in one scoped read; it
is the storage half of the citation-resolution endpoint. The ingestion service
owns import/rescan write transactions, the parsing service owns extraction write
transactions, and the indexing service owns generation and outbox write
transactions; all use scope-bound repositories. `ExtractionRepository` has no
statement that changes extraction content, and the database trigger enforces the
same rule.

## Not yet implemented

Schema v1 and the repository base are one part of G3. G4 adds the vertical-slice
services; see [Import](api-v1.md#importing-and-rescanning),
[Parsing v1](parsing-v1.md), and [Indexing v1](indexing-v1.md). Still open in G4:

- Retrieval over the active generation (issue #17).
- Answer generation and citation verification (issues #18, #19).

OpenAPI v1 and the service boundary are implemented; see [API v1](api-v1.md) and
[ADR-015](adr/0015-local-service-boundary.md). Sidecar supervision is implemented;
see [Desktop supervision](desktop-supervision.md).
