# ADR-012: Server Tenancy Evolution

- **Status:** Accepted (approved 2026-12-01)
- **Date:** 2026-12-01
- **Issue:** [#8](https://github.com/BerryUIKI/Indexa/issues/8)
- **Related:** ADR-002 (KB metadata isolation), ADR-007 (Claim–Evidence), ADR-011 (evaluation)

## Context

The desktop product is single-user. The Server Edition will be multi-tenant: one
deployment serves multiple organizations, each with users, Knowledge Bases, and
permissions.

The current schema decisions (ADR-002) scope data by `kb_id`. That is sufficient
for a single-user desktop, but it does not express the boundary above the
Knowledge Base: a tenant. Adding a tenant column later would require:

- a table rebuild in SQLite for every scoped table,
- backfilling every row,
- rebuilding composite keys and indexes,
- re-validating every foreign key and query,
- a full index rebuild.

The product also needs an auditable actor for Agent actions, deletions, exports,
and cross-KB grants. That actor does not exist in the desktop model today.

Two questions must be separated:

1. **Tenant isolation** — which organization owns this data?
2. **Principal identity** — who performed this action?

Conflating them leads either to a weak tenant boundary or to a principal column
on every content row, which adds cost without improving isolation.

## Decision

Reserve the tenancy and principal model now, without implementing multi-user
authentication in the MVP.

### Tenant boundary

1. Add `tenants(id, name, created_at)`.
2. Every Knowledge Base belongs to exactly one tenant. The Knowledge Base table
   uses a composite key `(tenant_id, id)`.
3. Every scoped table carries `tenant_id TEXT NOT NULL` in addition to `kb_id`.
4. References use composite foreign keys that include both `tenant_id` and
   `kb_id`, so a row cannot point at a Knowledge Base in another tenant.
5. The desktop application uses a fixed tenant id `local`; the desktop is a
   single-tenant deployment.
6. Cross-tenant access is prohibited. There is no tenant-switching UI and no
   cross-tenant grant in the MVP.

### Principal identity

1. Add `principals(id, tenant_id, kind, display_name, created_at)`.
2. `principal_id` is recorded on ownership and provenance fields:
   - `created_by`, `updated_by` on user-editable records,
   - `audit_events.actor_id`,
   - `artifacts.created_by`,
   - `grants.granted_by`.
3. `principal_id` is **not** added to every content row. Chunks, vectors, and
   extractions are derived data and do not need an actor column; their
   provenance comes from the Source, Document, and Artifact that own them.
4. The desktop uses one fixed principal, `local-user`. The value is not
   user-editable and is not an authentication claim.

### Scope

1. Every repository and service operation takes an explicit
   `Scope(tenant_id, kb_id, principal_id)`.
2. The storage layer writes `tenant_id` and validates that the `kb_id` belongs
   to it.
3. The retrieval gateway and vector adapter receive the same scope; a search
   cannot omit the tenant.
4. The ingestion worker validates the tenant and KB before applying any job.

### Server Edition (not in MVP)

1. Add tenant membership and roles (`tenant_memberships`, `roles`,
   `role_assignments`).
2. Add authentication; `principal_id` becomes a real authenticated user or
   service principal.
3. Add PostgreSQL row-level security with `SET LOCAL app.tenant_id` as a second
   line of defense.
4. Partition object storage and vector collections by tenant/KB.
5. Keep the desktop and server code paths identical below the assembly layer;
   only the scope source and auth middleware differ.

## Rationale

- The tenant boundary is cheaper to reserve now than to retrofit into every
  table and index later.
- Composite keys make cross-tenant references impossible at the schema level,
  matching the ADR-002 approach for Knowledge Bases.
- `principal_id` is placed where it is auditable and useful, not on derived
  content where it adds cost without isolation value.
- The desktop remains single-user and simple: fixed tenant and principal values,
  no login, no membership management.
- The Server Edition can reuse the same schema and ports; tenancy becomes an
  assembly and authorization concern, not a data-model rewrite.

## Alternatives considered

**Defer tenancy until the Server Edition.** Simpler now, but requires rebuilding
every scoped table, backfilling rows, and rebuilding indexes. Rejected because
the migration is expensive and risks breaking citation and version integrity.

**Implement full multi-user authentication now.** Not required for the desktop
MVP and would add login, sessions, memberships, roles, and recovery flows before
the core product works. Rejected for MVP-0.

**One database per tenant.** Provides physical isolation but repeats the
migration and connection problems of database-per-KB, and the desktop does not
need it. Rejected as the default; it remains an optional deployment mode.

**Add `principal_id` to every row.** Rejected: derived chunks and vectors do not
benefit, and the storage cost and write complexity are unnecessary.

## Consequences

### Positive

- The tenant boundary exists before the first schema is created.
- Cross-tenant references are rejected by composite foreign keys.
- Audit and ownership fields have a stable principal identity.
- Server Edition is a migration of authentication and RLS, not a schema rewrite.
- Desktop behavior is unchanged: one tenant, one principal, no login.

### Negative

- Every scoped table carries an extra `tenant_id` column and participates in
  composite keys.
- The desktop must not expose the fixed tenant/principal as user-editable
  settings.
- A false sense of security is possible if the team treats the reserved fields
  as authentication; documentation and tests must be explicit.
- Server Edition still requires authentication, membership, and RLS work.

## Verification

1. Schema audit: every scoped table has both `tenant_id` and `kb_id`, and every
   KB reference uses a composite key that includes both.
2. Cross-tenant test: inserting a child row whose `tenant_id` differs from its
   Knowledge Base's tenant is rejected.
3. Scope test: constructing a repository without a tenant fails; there is no
   tenant-less query path.
4. Desktop test: all rows use the fixed `local` tenant and `local-user`
   principal; no login is required.
5. Audit test: Agent actions, deletions, exports, and grants record the
   principal.
6. Server dry run (later): a second tenant cannot read the first tenant's data
   through any surface, including search, export, and logs.

## Open questions

1. Should `tenant_id` be a stable string (`local`, UUID) or a numeric id? The
   current decision uses TEXT for portability.
2. Should the desktop principal be a fixed string or a generated per-install
   UUID? A generated UUID improves audit uniqueness but complicates reset and
   migration.
3. Which tables require `created_by`/`updated_by` versus only audit events?
4. What is the RLS policy shape for server-side reads and writes?
5. How should tenant deletion and export work, and who may authorize them?

## Approval

Accepted on 2026-12-01 by the product owner in issue #8. This decision is binding for schema v1; changes require a superseding ADR.
