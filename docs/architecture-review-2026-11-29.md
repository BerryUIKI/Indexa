# Indexa Architecture Review

**Reviewed document:** `Indexa — Architecture & Engineering Direction` v0.1 (2026-11-29)
**Review date:** 2026-11-29
**Review type:** Architecture review (read-only; no implementation)
**Inputs:** handoff document, `docs/indexa-repo-audit-2026-11-29.md`, audit findings from the six existing repositories

> **No implementation was performed in this round.** No code, directory skeleton, dependency manifest, or database schema was created. This review document is the only artifact.

---

## 0. Summary

### 0.1 Overall verdict

**The direction is sound, but the document is not yet precise enough to freeze the data model.** The product principles — evidence grounding, Knowledge Base isolation, versioning, modular monolith — are correct, and the document usefully separates confirmed product decisions from candidate technologies. However, it currently stops at the level of principles and lacks enforceable mechanisms and invariants. Implementing it literally would create expensive rework in three areas.

### 0.2 Three blocking issues (resolve before schema freeze)

| # | Issue | Document section | Consequence if implemented as written |
|---|---|---|---|
| B1 | **KB isolation is stated as a principle but has no storage/index mechanism**; global deduplication also creates a cross-KB existence side channel | §2.1, §3.3, §4 | A single query missing a `kb_id` filter breaches isolation; hash-based dedup can reveal that a file exists in another KB |
| B2 | **Linked Storage does not copy files** directly conflicts with **historical versions must remain accessible** | §4.2, §5.2 | Once the source file changes or is deleted, old citations cannot be resolved and the traceability promise fails |
| B3 | **"Claim" means both a source author's assertion and an AI-generated assertion**; evidence relations and AI inference are conflated in one layer | §7 | Generated answers can present AI inference as source support; contradiction detection and citation metrics cannot be defined |

### 0.3 High-risk issues (resolve before MVP-0)

- **File identity** relies on path and hash only; there is no native file ID or move-detection algorithm, so a rename creates a new Source and breaks the version chain (§5.1).
- **SQLite and Qdrant have no consistency mechanism.** "Idempotent indexing" is a principle without an outbox or reconciliation design (§13).
- **The parsing/embedding/reranking stack is unvalidated.** Docling, BGE-M3, and BGE-Reranker-v2-M3 may exceed acceptable desktop resource budgets (§11).
- **MVP scope is too large.** The 20 must-haves include "Basic Deep Research", which depends on Claim–Evidence, cross-document comparison, and conflict detection — not a basic capability (§12).

### 0.4 What is sound

- Explicit statement that "UI-level separation alone is insufficient": isolation is a system property, not a UI property.
- "Deleting an index must not delete the original source" and "missing or offline files must retain metadata".
- "Do not silently replace historical evidence with new content."
- "Modular monolith initially; avoid premature microservice decomposition."
- Evaluation (Recall@K, citation accuracy) is a quality requirement, and the evaluation corpus comes before optimization.

### 0.5 Verdict by area

| Area | Verdict | Severity | Decision required before implementation |
|---|---|---|---|
| Product direction and layering | Feasible | — | None |
| KB hard isolation | Principle correct, mechanism missing | **Blocking** | Metadata isolation, vector isolation, dedup scope, agent scope, negative tests |
| File identity and versioning | Direction correct, model incomplete | **Blocking** | Identity chain, linked-history policy, native file ID, citation anchors |
| Claim–Evidence | Direction correct, concepts conflated | **Blocking** | Claim origin, evidence anchors, relation vocabulary, inference steps, verification gate |
| Technology choices | Candidates reasonable, risks unvalidated | High | Spikes for Docling / LlamaIndex / BGE / local Qdrant |
| MVP scope | Too large | High | Split into MVP-0 / MVP-1 / MVP-2 |
| Server evolution | Deferrable | Medium | Reserve tenant/principal fields and an RLS path |

---

## 1. Overall Architecture Review

### 1.1 Internal consistency issues

| # | Section | Issue | Recommendation |
|---|---|---|---|
| 1 | §4.2 vs §5.2 | "Linked Storage does not copy files" conflicts with "historical document versions must remain accessible" | Decide whether history preserves extracted text or original bytes; see §3.6 |
| 2 | §5 lifecycle | "Document Version Creation → Indexing and Embedding" merges content versioning and index versioning into one chain | Split into ContentVersion → Extraction → IndexGeneration; see §3.5 |
| 3 | §7 diagram | "AI Inference" is drawn as a peer of Claim | AI inference is a property of a generated claim plus inference steps, not an evidence type; see §4.1 |
| 4 | §2 vs §9 vs §12 | "Agent-first ingestion" is not reconciled with "L0/L1 only" and "agent recommendations" | Define ingestion as deterministic; the agent only recommends and orchestrates |
| 5 | §2.2 | Workspace is drawn inside a KB but is not declared KB-scoped | Add an invariant: a Workspace belongs to exactly one KB |
| 6 | §10 | Missing SourceLocation, ContentVersion, Extraction, IndexGeneration, Principal, Grant, AuditEvent, JobAttempt | Add them; see §1.4 |
| 7 | §7 | "Every evidence reference should **ideally** contain…" weakens a core requirement | Separate mandatory from optional fields; missing mandatory fields must block publication |
| 8 | §4.3 | "Original files are the source of truth" is ambiguous for Managed Storage copies | State that the managed copy is authoritative for that Source; the external file is authoritative in Linked mode |
| 9 | §12 | "Basic Deep Research" is listed alongside deferred "fully automated research planning", yet still depends on complex capabilities | Move Deep Research to MVP-2; MVP-0 is single-turn grounded Q&A |
| 10 | §13 | "Indexing must be idempotent **where practical**" has no mechanism | Deterministic point IDs, outbox, startup reconciliation; see §1.5 |
| 11 | §5.1 | "File relocation: attempt identity resolution" does not define ambiguity or confidence | Define the resolution algorithm and confirmation threshold; see §3.3 |
| 12 | §3.3 | Correctly rejects the original directory as taxonomy, but the model has no path history | Add SourceLocation; see §3.2 |
| 13 | §11 | Candidate technologies sit next to §15's "do not assume approved" without per-item status | Add an explicit state: approved / spike required / fallback / rejected; see §5 |
| 14 | §6.3 vs §12 | Cross-document comparison and conflict detection appear both as MVP "foundational" and as future work | State that MVP-0 excludes them and MVP-2 delivers them; see §8 |

### 1.2 Confirmed decisions vs technical proposals

The document already makes this distinction; execution needs a status table so engineering does not treat candidates as commitments.

| Class | Content | Review treatment |
|---|---|---|
| **Confirmed product decisions** (§2) | Universal Library + Workspace; KB hard isolation; agent-first ingestion; L0/L1; Managed + Linked storage; directory preservation; exact + probable dedup; version history; RAG + document understanding + cross-document intelligence; Chat + Deep Research; Claim–Evidence | Not changed; the review only identifies implementation gaps |
| **Technical candidates** (§11) | Tauri 2, Vue 3, Rust, Python/FastAPI, Docling, LlamaIndex, Qdrant, SQLite, PostgreSQL, BGE-M3, BGE-Reranker-v2-M3, Ollama/vLLM, Docker | Each receives a status: approved / spike required / fallback / rejected; see §5 |
| **Needs product decision** | Linked-storage history policy, Deep Research activation, default state of agent recommendations | Listed as decisions; engineering must not decide unilaterally |

### 1.3 Module boundaries and dependency rules

The component diagram in the document is a logical layering, not an enforceable dependency rule. Add the following constraints. The modular monolith remains the right choice.

```text
Desktop Shell (Tauri + Vue)
        │  HTTP + token
        ▼
API Layer (FastAPI routers)
        │
        ▼
Application use cases
  Ingestion / Retrieval / Research / Agent / Library
        │
        ├── domain/        entities, invariants, pure functions (no infrastructure imports)
        └── ports/         repositories, vector store, parsers, providers, job queue
                ▲
                │ implemented by
        adapters/          sqlite / qdrant / docling / ollama / ...
```

Rules:

1. `domain/` must not import infrastructure libraries (sqlite, qdrant, fastapi).
2. Every repository and vector query takes an explicit `Scope` (at minimum `kb_id`); no default.
3. **Retrieval goes through a Retrieval Gateway only.** Business code must not hold a Qdrant client.
4. **Ingestion state is written only by the Ingestion Orchestrator.** Other modules read state or submit commands.
5. The desktop shell calls the API only; it never touches the database or vector store directly.
6. Providers (LLM, embedding, rerank) are obtained from a `ProviderRegistry`; no ad-hoc clients.

These four structural devices — Scope, Gateway, Orchestrator, Registry — are more reliable than a coding convention for preventing isolation bypass.

### 1.4 Missing domain concepts

The entity table in §10 covers the main business objects but omits concepts that are essential for isolation, versioning, and auditability.

| Missing entity | Purpose | Why it must exist now |
|---|---|---|
| `Principal` / `User` | Acting subject | Can be a fixed local principal on desktop, but cannot be retrofitted cleanly for the server edition |
| `Tenant` | Organizational boundary (server) | Two-level boundary with KB; desktop defaults to `local` |
| `Grant` / `Permission` | Cross-KB authorization, future sharing | "Explicit authorization" needs a record and an audit trail |
| `SourceLocation` | Path/volume/file-ID history | Basis for rename, move, and offline identity resolution |
| `ContentVersion` | Byte-content version | Separates content change from parser change |
| `Extraction` | Parsed output (text, page map, tables) | Basis for citation anchors and re-parse stability |
| `IndexGeneration` | Embedding model / chunker generation | Rebuild the index without creating a new document version |
| `JobAttempt` | Per-retry record | Retry, backoff, observability, idempotency key |
| `AuditEvent` | Agent actions, cross-KB access, deletion, export | Required for the product's auditability promise |
| `RetentionPolicy` / `DeletionRequest` | Version retention and purge | Citation integrity and storage growth control |
| `EvaluationSet` / `Query` / `Judgment` | Evaluation corpus | §13 requires an evaluation corpus before optimization |
| `Notification` | User-visible ingestion failures | "Failures must be visible and retryable" |

### 1.5 Storage topology and consistency

Proposed source-of-truth / derived relationship:

```text
SQLite (source of truth)  ── documents, versions, extractions, jobs, config, audit
Blob store                ── managed original bytes / extracted text (per-KB namespace)
Qdrant                    ── derived index (rebuildable; never a source of truth)
```

Required mechanisms:

1. **Outbox.** Within the SQLite transaction, write `index_outbox(chunk_id, generation_id, op)`; a worker consumes it, applies to Qdrant, and marks `applied_at`. Crash recovery resumes from the outbox.
2. **Deterministic point IDs.** `uuid5(namespace=generation_id, name=chunk_id)` makes repeated writes idempotent.
3. **Startup reconciliation.** Compare expected chunks in SQLite with points in Qdrant; rebuild missing points for that generation.
4. **Backup.** Back up SQLite, blobs, and configuration only. Qdrant can be rebuilt; never treat it as a backup target.
5. **Index generations.** When the embedding model or chunker changes, create a new `IndexGeneration`, dual-write or blue/green switch, and keep the old generation until the new one is validated.
6. **SQLite concurrency.** WAL plus `busy_timeout`; serialize writes (single-writer queue) so background workers do not deadlock against user operations.
7. **Blob namespace.** `blobs/{kb_id}/{hash[:2]}/{hash}`; no cross-KB directory sharing (see §2.5).

### 1.6 Local resource budget (estimates; must be measured)

| Component | Disk (estimate) | Resident memory (estimate) | Note |
|---|---|---|---|
| Tauri shell + WebView | 20–60 MB | 80–200 MB | Platform-dependent |
| Python + FastAPI + ONNX Runtime | 150–300 MB | 150–300 MB | Excluding models |
| Docling + PyTorch (if adopted) | 2–3 GB | 1–2 GB peak | Largest uncertainty |
| BGE-M3 (ONNX fp32 / int8) | 2.2 GB / 0.6 GB | 1–2 GB / 0.5–1 GB | Dense + sparse |
| BGE-Reranker-v2-M3 (fp32 / int8) | 2.2 GB / 0.6 GB | 1–2 GB / 0.5–1 GB | Loaded at query time |
| Qdrant (100k chunks, 1024 dims) | ~0.4–0.8 GB | 0.3–0.8 GB | Including index overhead |
| **Total (models + runtime)** | **5–8 GB** | **2–4 GB** | Excluding user documents |

> These are budget assumptions, not measurements. If Docling and PyTorch both ship in the desktop installer, installer size and cold start may exceed what the product can accept. This is exactly what spikes S1 and S10 in §5 must answer.

### 1.7 Security and prompt injection

Agent-first ingestion and a proactive agent significantly expand the attack surface; the document does not cover this.

1. **Documents are untrusted input.** PDFs, web pages, and Office files may contain instructions aimed at the model. Extracted text must be wrapped in explicit delimiters, and the system prompt must state that evidence is data, not instructions.
2. **Agent tools must not execute instructions found in documents.** Tool calls originate from user intent and agent policy, never from document content.
3. **Parser sandboxing.** Malicious PDFs or archives can exploit parser bugs. Parsing processes need CPU/memory/time limits and timeouts, ideally in a separate process.
4. **Path traversal and symlinks.** Linked Storage must be confined to registered roots; reject `..`, absolute-path injection, and symlink escapes.
5. **Local API.** Random port plus a per-launch token and an origin allowlist. The AI-Studio pattern identified in the audit can be reused.
6. **Secrets.** API keys belong in the OS keychain, not plaintext SQLite; logs must be redacted.
7. **Model downloads.** Verify hashes or signatures and record provenance.

### 1.8 Observability and evaluation

The document lists what to record but not where, for how long, or how to query it. Recommended:

- `jobs` / `job_attempts`: state, duration, error code, retry count.
- `retrieval_traces`: query, filters, candidate counts, pre/post-fusion scores, final evidence IDs (optional; mind privacy and size).
- `audit_events`: agent actions, cross-KB access, deletion, export.
- `citation_verifications`: per-citation consistency check result and method version.
- Evaluation sets and results live separately (`eval/`), never in the user database.

### 1.9 MVP scope review

The 20 must-haves in §12 actually span three product stages. Reordered by dependency:

| Priority | Content | Rationale |
|---|---|---|
| **MVP-0 (vertical slice)** | KB creation; local folder import; recursive scan; directory preservation; Managed + Linked; exact dedup; change detection; version tables and minimal history; PDF/Markdown; hybrid retrieval + rerank; citations and navigation; single-turn chat; job status and retry | Proves the "import → version → index → retrieve → cite" loop |
| **MVP-1** | Office parsing; URL import; folder watching; probable duplicates; history UI; basic document understanding (summary, entities, source-claim extraction); agent classification suggestions | Expands input surface and understanding depth |
| **MVP-2** | Cross-document comparison; conflict detection; Deep Research; full research-artifact editing/versioning; proactive association; Claim–Evidence visualization | Depends on a mature Claim–Evidence model and evaluation |

Conclusion: **"Basic Deep Research" does not belong in MVP-0.** It requires multi-document synthesis, conflict detection, and citation verification — MVP-2 work. Otherwise the team will rush the most fragile part of the data model.

### 1.10 Revised phase plan

| Phase | Document plan | Review recommendation |
|---|---|---|
| Phase 0 | Architecture and requirements | Keep; this review is part of Phase 0 |
| Phase 1 | Repository audit | **Complete** (see `docs/indexa-repo-audit-2026-11-29.md`). Finding: no reusable RAG core; only AI-Studio's runtime infrastructure is directly reusable |
| Phase 2 | Technical spikes | Run S1–S10 in §5. **S2, S7, S1, and S10 are blocking**; schema must not freeze until they pass or a fallback is chosen |
| Phase 3 | Vertical slice MVP | Reduce to MVP-0 (§8) |
| Phase 4 | Productization | Keep |

---

## 2. Focus Area 1: Knowledge Base Hard Isolation

### 2.1 The threat model must be defined first

"Hard isolation" means different things in different deployments. The document places desktop single-user and future multi-user requirements in one list, which tends to produce over-engineering now and rework later.

| Deployment | Primary adversary | What isolation defends against | Failure impact |
|---|---|---|---|
| Desktop, single user | Accidental bugs, malicious documents, other OS users on a shared machine, backups/sync, crash reports | Cross-KB data, cache, agent memory, and log leakage | A user sees content from another KB; trust collapses |
| Self-hosted, single user | The above plus other local processes and LAN access | Unauthorized local API access, path traversal | Data read by a local malicious program |
| Multi-user server | Malicious tenants, stolen accounts, misconfiguration, IDOR, side channels | Cross-tenant/cross-KB read/write, retrieval leakage, export leakage | Security incident; compliance failure |

State explicitly in the architecture: **hard isolation means default-deny at the data layer; authorization is an explicit, auditable, revocable exception.** The UI reflects state; it never enforces isolation.

### 2.2 Isolation surfaces

The document lists storage, indexing, retrieval, agent-tool, and authorization. There are at least twenty surfaces. Each needs an enforcement point and a test.

| # | Surface | Enforcement | Test |
|---|---|---|---|
| 1 | Metadata rows | `kb_id NOT NULL`, composite foreign keys, scoped repositories | Reading another KB's ID returns 404 |
| 2 | Blob paths | `blobs/{kb_id}/...` | Reading another KB's hash fails |
| 3 | Vector collection/filter | One collection per KB, or a mandatory payload filter | Search without a scope throws |
| 4 | Full-text index (if separate) | Same as above | Same |
| 5 | Embedding cache | Key includes `kb_id`, or cache access is ACL-controlled | Cache hits never cross KBs |
| 6 | Extraction cache | Same | Same |
| 7 | Job queue | Jobs carry `kb_id`; worker validates | Forged jobs are rejected |
| 8 | Agent session/memory | Session bound to a KB; no global memory | A new session cannot inherit another KB's memory |
| 9 | Tool registry | Scope injected by the runtime; the model cannot pass `kb_id` | Forged scope is rejected |
| 10 | Prompt assembly | Assert every evidence item has the active `kb_id` | Injecting foreign evidence fails |
| 11 | Citation resolution | evidence → version → source all within one KB | Cross-KB citation returns 404 |
| 12 | Export/backup | Per-KB manifest | Tampered manifest cannot escape scope |
| 13 | Logs/telemetry/crash reports | Redacted; no titles or paths | Canary strings never appear in another KB's logs |
| 14 | Search suggestions, recents, command palette | Current KB only | Same |
| 15 | LLM provider requests | Context contains only the current KB; BYOK keys scoped per KB or user | Inspect request logs |
| 16 | Connectors/credentials | Credentials bound to a KB or user | Other KBs cannot reuse them |
| 17 | Watch roots | Root bound to a KB; overlapping roots fan out separately | A change in one root never writes to another KB |
| 18 | Temp files/thumbnails | Per-KB directories | Cleanup never crosses KBs |
| 19 | Response cache | Key includes `kb_id` | Same |
| 20 | Evaluation data | Separate from user data | Evaluation cannot read user KBs |

### 2.3 Metadata isolation: database per KB vs shared database with `kb_id`

| Option | Advantages | Disadvantages | Fit |
|---|---|---|---|
| A. One SQLite file per KB | Physical isolation; simple export/delete/encryption; small corruption blast radius | Migrations across N databases; cross-KB administration is hard; connections grow with KB count | Desktop, few KBs |
| B. One database with `kb_id` + composite FKs + scoped repositories | One migration; simple transactions; easy cross-KB administration | Isolation depends on the application layer; one missing `WHERE` leaks | Desktop and server |

**Recommendation: B by default; A as an export/backup form.**

Rationale:

1. The product requires a document to be referenced by multiple Workspaces and Collections; cross-KB administration (listing, statistics, deletion confirmation) is simpler in one database.
2. Server Edition will converge on one database plus row-level security; using the same model early avoids a migration.
3. "Hard" is achieved through **composite foreign keys + mandatory Scope + negative tests**, not physical files:
   - Every scoped table has `kb_id TEXT NOT NULL`.
   - Business keys are unique on `(kb_id, id)`.
   - References use composite foreign keys such as `(kb_id, document_id) REFERENCES documents(kb_id, id)`, which makes cross-KB links impossible at the schema level.
   - Repository constructors require a `Scope`; there is no unscoped overload.
   - CI runs a schema audit that lists any user-data table without `kb_id` and fails.

> SQLite has no row-level security. If "database-enforced" is a hard requirement, A (physical databases) is the only stronger option; the cost is migration and cross-KB complexity. This trade-off must be decided in ADR-002.

### 2.4 Vector isolation: collection per KB vs shared collection with a filter

| Option | Advantages | Disadvantages | Risk |
|---|---|---|---|
| A. One Qdrant collection per KB | Physical isolation; delete = drop collection; queries cannot cross | Collection overhead at high KB counts; cross-KB authorized search needs explicit multi-collection queries | Low |
| B. Shared collection with a `kb_id` payload filter | Fewer collections; better resource utilization | Every query must carry the filter; Qdrant has no RLS | **High: one missing filter is a breach** |

**Recommendation: A for the MVP, hidden behind a `VectorStore` port.**

Rationale:

1. A personal desktop deployment has tens of KBs, not thousands; collection overhead is acceptable.
2. A makes "forgot the filter" structurally impossible.
3. If Server Edition reaches thousands of KBs, evaluate B with a mandatory gateway and a per-tenant payload index; the migration happens only in the adapter.

In either case:

- Business code must not hold a Qdrant client; only `RetrievalGateway.search(scope, query, ...)`.
- The gateway asserts that `scope.kb_id` is present.
- Point IDs use `uuid5(generation_id, chunk_id)` for idempotency.
- Collection names use opaque IDs, never KB names, to avoid name leakage.

### 2.5 Deduplication and the existence side channel (not covered by the document)

This is the most easily missed isolation issue:

- A **global content-addressed blob store** or **global hash index** answers "does this file already exist?" across KBs. In a multi-user deployment, an attacker can upload a file and observe the dedup result to infer whether the same content exists in another KB.
- The same side channel exists in embedding-cache hits, extraction-cache hits, error messages ("duplicate of document X in KB Y"), logs, and search suggestions.

Recommendations:

1. **Deduplicate strictly within the current KB**; never perform a cross-KB hash lookup.
2. If shared physical storage is needed later, use **opaque blob IDs + per-KB reference counts + ACLs**, never a globally queryable hash index. Tell the user only "already exists in this KB".
3. Embedding and extraction cache keys must include `kb_id`, or the cache itself must authorize by KB.
4. Error messages should be uniform ("not accessible") and must not distinguish "does not exist" from "belongs to another KB".

### 2.6 Agent scope and tool authorization

The document requires the agent to respect KB isolation but does not say how scope reaches a tool call. Recommended:

```text
AgentSession(kb_id, workspace_id, principal_id)
        │
        ▼
ToolContext(scope)  ← injected by the runtime; not visible or writable by the model
        │
        ▼
Tool.execute(args)  ← the argument schema has no kb_id
```

Rules:

1. **Tool arguments must not contain `kb_id`.** Scope is injected by the runtime.
2. Agent memory, sessions, and tool-result caches are partitioned by KB. There is no global agent memory.
3. A cross-KB capability is a **separate tool** (for example `request_cross_kb_access`) that triggers user confirmation and a Grant check. Do not add a `kb_id` parameter to existing tools.
4. Every tool call writes an `audit_events` row (tool, scope, argument summary, result summary).
5. The system prompt states that retrieval results come only from the current KB and that the model must not speculate about other KBs.

### 2.7 The correct shape of cross-KB authorization

Implementing "cross-KB access requires explicit authorization" as a boolean flag would destroy hard isolation. Recommended:

- `Grant(grantee, kb_id, permission, expires_at, granted_by, reason)`.
- Grants are per-KB, time-bounded, and revocable.
- Cross-KB retrieval is a **federated query**: query each KB separately, tag every result with its KB, and preserve provenance when merging. **Never build a global index.**
- The UI explicitly shows which KBs were searched.
- Cross-KB migration is **copy + re-register the Source**, not move; the original KB keeps an audit record.
- All cross-KB operations are audited and included in exports/backups.

### 2.8 Invariants (write into ADRs and tests)

| ID | Invariant |
|---|---|
| I1 | Every user-data table has `kb_id NOT NULL` |
| I2 | Every cross-table reference includes `kb_id` in a composite foreign key |
| I3 | Every repository method requires an explicit `Scope`; no default |
| I4 | Vector search is available only through the Retrieval Gateway, which validates scope |
| I5 | Every evidence item entering an LLM context belongs to the active KB |
| I6 | The citation chain (artifact → claim → evidence → extraction → source) is entirely within one KB |
| I7 | Background jobs carry `kb_id`; workers validate it before execution |
| I8 | Every cache key includes `kb_id` |
| I9 | Logs, telemetry, and error messages contain no other KB's titles, paths, or hashes |
| I10 | Deduplication and hash queries never cross KBs |
| I11 | Deleting a KB removes only that KB's metadata, index, and caches; it never touches source files or other KBs |
| I12 | Agent tools cannot choose a KB |

### 2.9 Failure modes and negative tests

Build an **isolation negative-test suite** that blocks CI. At minimum:

1. Call KB B's detail/download/citation endpoints with KB A's document ID → 404.
2. Call retrieval without a scope → error (never a default all-KB search).
3. Tamper with `kb_id` in the request → rejected.
4. Access KB B's blob using KB A's hash → rejected.
5. Request a KB B document from a KB A agent session → rejected and audited.
6. Resolve a cross-KB citation → 404.
7. Mix another KB's IDs into an export manifest → rejected.
8. Search KB B's canary string in KB A's logs and error messages → absent.
9. Delete KB A; KB B's data and index remain intact.
10. Cache hits never cross KBs (create identical content in two KBs with different metadata).
11. Inject a forged `kb_id` job into the queue → rejected.
12. Search suggestions and recents return only the current KB.

Seed a canary document (a unique string) in each KB and assert that it never appears through another KB's surfaces. This catches omissions better than testing endpoints one by one.

### 2.10 Server evolution

- Carry `tenant_id` (desktop default `local`) and `principal_id` from day one.
- Server Edition uses PostgreSQL row-level security with `SET LOCAL app.tenant_id` as a second line of defense.
- Qdrant uses either collection-per-tenant or a shared collection with a tenant payload plus a mandatory gateway.
- Object storage uses per-tenant prefixes and pre-signed URLs.
- Authentication/authorization is a separate service boundary, but Scope is still injected at the business entry point.

### 2.11 Conclusion

**The principle is correct; the mechanism is missing. This is blocking.** Decisions required before schema freeze:

1. Metadata: database per KB or shared database with composite FKs and Scope (B recommended; A if database-level enforcement is mandatory).
2. Vectors: collection-per-KB (recommended for MVP) or shared collection with a filter.
3. Dedup scope: strictly per KB (recommended); cross-KB only through explicit grants and opaque IDs.
4. Agent scope: injected by the runtime; tools have no `kb_id` parameter.
5. Isolation negative-test suite and canary mechanism.

---

## 3. Focus Area 2: File Identity and Version Management

### 3.1 The four proposed IDs are insufficient

§4.3 proposes `Source ID`, `File Fingerprint`, `Original Path`, and `Document Version ID`. The direction is right, but there are four gaps:

1. **A path is not an identity.** `Original Path` is an observation; without location history, moves and renames cannot be represented.
2. **Content identity and source identity are mixed.** A hash identifies content; a Source identifies a logical origin. One content can belong to two Sources (two copies), and one Source can have multiple content versions.
3. **Versioning conflates content change with parsing change.** Parser upgrades and chunker changes should not create user-visible document versions.
4. **There is no index generation.** Changing the embedding model requires rebuilding the index but must not change document versions or citations.

### 3.2 Proposed identity chain

```text
Source (logical origin: file / URL / connector object)
  │
  ├── SourceLocation (observations: path, volume_id, file_id, first_seen, last_seen, is_current)
  │
  ├── ContentVersion (bytes: hash_algo, content_hash, size, captured_at)
  │       │
  │       └── Extraction (parser, parser_version, config_hash,
  │                        text, page_map, tables, text_hash)
  │               │
  │               └── Chunk (generation_id, char_start, char_end, page, section_path)
  │
  └── Document (logical document; one Source may produce 1..n Documents,
                e.g. an archive or an email with attachments)
```

Notes:

- **DocumentVersion (user-visible)** is the combination of `Document` + `ContentVersion` + `Extraction`. The user sees "a version of this document"; internally, content and parse versions are separate.
- **IndexGeneration** is `embedding_model_id + dimensions + chunker_version`. It is not a document version; it is an index generation.
- **ContentVersion bytes** live in the blob store for Managed mode; see §3.6 for Linked mode.
- **SourceLocation** supports multiple paths: hard links, the same file in two directories, and the old path after a move.

### 3.3 Rename/move detection requires native file IDs

The document says identity must not depend solely on paths but does not provide a mechanism. Cross-platform options:

| Platform | Mechanism | Stability | Caveats |
|---|---|---|---|
| Windows (NTFS) | `GetFileInformationByHandleEx(FileIdInfo)`: volume serial + 128-bit file ID | Stable across rename/move within a volume | Changes across volumes; drive letters change — resolve via Volume GUID paths |
| Windows (ReFS) | Same | Same | Some network shares do not support it |
| macOS (APFS/HFS+) | `stat` `st_dev + st_ino` | Stable within a volume | APFS clones have distinct inodes; Unicode NFD needs normalization |
| Linux | `stat` `st_dev + st_ino` | Stable within a volume | Bind mounts and overlay filesystems affect device numbers |
| SMB / network share | Server-dependent, may be unstable | Low | Fall back to content hash |
| Cloud placeholder (OneDrive, etc.) | File may be dehydrated | Medium | Reading content triggers download; defer hashing |

**Identity resolution algorithm (proposed):**

```text
1. Watcher event with old/new path → record a location move (highest confidence)
2. Same file_id within the KB → same Source moved
3. Otherwise match a missing Source by content_hash → move (content unchanged)
4. Same content_hash with multiple candidates → ambiguous; ask the user
5. Only size+mtime match → never auto-merge; at most a probable-duplicate hint
```

**Edge cases that must be handled:**

- Copy + delete: file ID changes, hash is the same. It may be a move, but if the copy still exists it is a duplicate.
- Hard links: multiple paths share one file ID → one Source, multiple Locations.
- Symlinks/junctions: decide whether to follow; prevent cycles; record the link target.
- Case and Unicode: Windows is case-insensitive but case-preserving; macOS defaults to case-insensitive. Compare with NFC-normalized keys; display the original string.
- Drive-letter changes: store a volume GUID and a relative path, not just `X:\...`.
- Offline/unmounted: retain the Source and Location, set state to `offline`, never delete.

### 3.4 Fingerprinting and change detection

Recommendations:

1. **Content hash:** SHA-256 (best compatibility) or BLAKE3 (faster). Choose one and record `hash_algo` and algorithm version in `ContentVersion` for future migration.
2. **Timing:** compute asynchronously after registration; stream large files, support cancellation and progress.
3. **Change trigger:** use `size + mtime_ns` as a trigger and **confirm with a hash** before creating a new ContentVersion. mtime is unreliable (copies preserve it, some tools do not update it, FAT has 2-second resolution, clocks drift). It is a trigger, never an identity.
4. **Hash race:** stat before and after reading; if size or mtime changed, retry. Lock per Source so two jobs cannot parse the same file concurrently.
5. **Dedup before parsing:** exact dedup within the KB (same hash) before parsing and embedding. The MediaArchiving strategy — group by size, hash only collisions — is a good optimization.
6. **Periodic deep verification:** an optional low-frequency full re-hash (monthly or manual) catches the rare "same size and mtime, different content" case.
7. **URLs:** canonical URL + redirect chain + ETag/Last-Modified + content hash; define a fetch policy for dynamic pages.

### 3.5 Three-layer versioning (the key gap in the document)

The §5 lifecycle chains "version creation" to "indexing and embedding", which causes two errors:

- A parser upgrade looks like a document update.
- An embedding-model change looks like a document update.

Separate the layers explicitly:

| Layer | Trigger | User-visible new version? | Affects citations? |
|---|---|---|---|
| **ContentVersion** | Source bytes change | Yes (new version) | No (old citations keep pointing at old versions) |
| **Extraction** | Parser/config upgrade, or content change | No (internal parse version) | Yes for new evidence; old citations keep pointing at old extractions |
| **IndexGeneration** | Embedding model/dimensions/chunker change | No | No (citations anchor to extractions, not vectors) |

Consequences:

- The user-visible version history grows only with content changes; parser upgrades do not spam it.
- Citations always reference immutable extraction text and offsets, never chunks or vectors.
- Rebuilding the index does not affect citations; re-extracting only affects future evidence.

### 3.6 Linked Storage vs historical versions (blocking)

The document requires both:

- §4.2: Linked Storage **does not copy** files.
- §5.2: historical versions must be **accessible** and historical citations must **resolve**.

If the external file is modified or deleted, the old bytes no longer exist. Three options:

| Option | Approach | Storage cost | Citations resolve? | Notes |
|---|---|---|---|---|
| A. Persist extracted text (recommended default) | Store immutable `Extraction.text` + page map per ContentVersion | Small (typically 5–20% of source) | Yes (citations point to text) | Old bytes are unavailable, but citations remain locatable and displayable |
| B. Persist a byte snapshot | Compress and store the original per version | Large (~source size) | Yes | Suitable for small files or explicit user opt-in |
| C. Keep no history | Only the latest version | Minimal | No | **Violates a confirmed product requirement; unacceptable** |

**Recommendation: A by default, with B as an optional "keep original snapshot"; Managed mode always keeps bytes.**

Product copy must state that, in Linked mode, if the source is deleted and no snapshot was kept, historical citations can display the extracted text but cannot re-parse the original file. This is an inherent constraint of the storage mode, not an implementation defect.

### 3.7 Citation anchors: spans, not chunks

§7 says "paragraph or chunk reference", but chunks are derived and change when the chunking strategy changes. Recommended:

```text
EvidenceAnchor = (
  extraction_id,      -- immutable extraction
  char_start,
  char_end,
  quote_hash,         -- detects text drift
  page,               -- display only (nullable)
  section_path        -- display only (nullable)
)
```

- `chunk_id` is for retrieval and indexing only; it never enters the citation model.
- `page` comes from that Extraction's page map; it is not a cross-version stable anchor.
- If an Extraction is deleted, `Evidence` must use `ON DELETE RESTRICT`; never cascade-delete citations.
- Re-parsing creates a new Extraction; old evidence still points to the old one and does not "drift" to new text.

### 3.8 Deletion, offline, and retention

Proposed state machine:

```text
discovered → probing → registered → hashing → parsing → extracting → indexing → active
                                                                           │
      ┌────────────────────────────────────────────────────────────────────┘
      ▼
   active ──(content changed)──> superseded (old ContentVersion retained)
      │
      ├──(file disappeared, grace period)──> missing ──(reappears/identity resolved)──> active
      ├──(drive offline)───────────────────> offline ──(remounted)────────────────────> active
      └──(user confirms deletion)──────────> tombstoned (metadata retained; index may be purged)
```

Rules:

- `missing` and `offline` never delete versions or indexes (they may be marked non-retrievable or retained with a warning).
- Deleting a source **never deletes the original file**; only Indexa's managed copy can be deleted, with explicit user confirmation.
- Purging a version requires impact analysis: list research artifacts and claims that reference it; `RESTRICT` or require confirmation.
- Show storage usage per KB to help users choose a retention policy.

### 3.9 Duplicate detection

- **Exact duplicates:** same `content_hash` within the KB. On import, offer "already in this library" and either link to the existing Source or create a separate Source that shares the ContentVersion.
- **Probable duplicates:** metadata similarity plus text/embedding similarity. Advisory only, **never auto-merge**; record the threshold and algorithm version.
- **Never cross-KB** (see §2.5).
- **Hard links:** one file ID with multiple paths → one Source, multiple Locations; not duplicates.
- **Copies:** different file IDs, same hash → two Sources may share a ContentVersion if the product allows, but identities remain separate.

### 3.10 URL and folder identity

- **URL Source:** canonical URL (strip tracking parameters, define case/trailing-slash rules) + redirect chain + ETag/Last-Modified + content hash. Dynamic pages need a defined "content unchanged" test. Failed fetches retain history.
- **Folder:** a folder is an `ImportRoot` / `WatchRoot`, not a Document Source. `FolderSnapshot` may be a derived view for audit or display, but it is **not** the source of truth for identity or versions.
- **Directory structure:** reconstruct the original hierarchy from `SourceLocation.relative_path` plus the ImportRoot; do not make it an immutable document attribute.

### 3.11 Invariants (proposed)

| ID | Invariant |
|---|---|
| F1 | Indexa never modifies or deletes original files (both Linked and Managed; deleting a managed copy requires explicit user confirmation) |
| F2 | Source identity does not depend on paths; a path is only a Location |
| F3 | One Source + one content + one hash algorithm yields one ContentVersion |
| F4 | Extractions are immutable; re-parsing creates a new Extraction |
| F5 | IndexGeneration is decoupled from document versions |
| F6 | Evidence anchors to character spans in an Extraction, never to chunks or vectors |
| F7 | Referenced Extractions and ContentVersions cannot be deleted (RESTRICT) |
| F8 | Deduplication is scoped to the current KB |
| F9 | Offline/missing states retain metadata and history |
| F10 | Ingestion jobs are idempotent on `(source_id, content_hash, parser_version)` |

### 3.12 Conclusion

**The direction is correct; the model is incomplete. This is blocking.** Decisions required before schema freeze:

1. Adopt the Source / Location / ContentVersion / Extraction / Document / IndexGeneration chain.
2. Linked-history policy: A (persist extracted text) by default, B (byte snapshot) optional.
3. Cross-platform native file ID implementation (Windows FileIdInfo, macOS/Linux inode).
4. Citation anchors become span + quote_hash; chunks are retrieval-only.
5. Deletion/offline state machine and RESTRICT retention policy.

---

## 4. Focus Area 3: Claim–Evidence Data Model

### 4.1 Three conflations in the document

The §7 diagram:

```text
AI Conclusion
  ├── Claim A
  │     ├── Evidence A1
  │     └── Evidence A2
  ├── Claim B
  │     └── Evidence B1
  └── AI Inference
        ├── Supporting Evidence
        ├── Reasoning Explanation
        └── Uncertainty
```

Problems:

1. **Claim does not distinguish origin.** `Claim A` may be asserted by a source author or generated by the AI; the evidence semantics differ completely.
2. **Evidence does not distinguish a source span from a source claim.** A span is evidence; a source claim is a proposition extracted from a span. Calling both "Evidence" creates a confused hierarchy.
3. **AI Inference is treated as a peer of Claim.** Inference is a property of a generated claim plus a set of reasoning steps, not an evidence relation.

In addition, "Direct support" implies that the source supports the proposition as true. Strictly, the text supports **"the author asserted X"**, not "X is true". This distinction must appear in the model and the UI; otherwise author opinion is packaged as fact.

### 4.2 Proposed model

```text
Extraction ──span──> EvidenceSpan (immutable text range)
                          │
                          │ occurrence
                          ▼
                    SourceClaim (origin=source, asserted by an author)
                          │
                          ├── ClaimRelation (supports / contradicts / qualifies)
                          │
GeneratedClaim (origin=ai|user) ──EvidenceLink──> EvidenceSpan or SourceClaim
                          │
                          ├── InferenceStep (premises → conclusion, model/prompt version)
                          │
                    ArtifactClaim (position and rendering in an artifact version)
                          │
                    ArtifactVersion (immutable)
```

Core entities:

| Entity | Key fields | Purpose |
|---|---|---|
| `Claim` | `id, kb_id, text, normalized_text, origin(source/ai/user), confidence, temporal_scope, created_at` | A proposition |
| `ClaimOccurrence` | `claim_id, extraction_id, char_start, char_end, quote_hash, page, section_path` | Where a source claim appears |
| `EvidenceSpan` | `id, extraction_id, char_start, char_end, quote_hash` | Immutable evidence range |
| `EvidenceLink` | `claim_id, target_type(span/claim), target_id, relation, strength, basis(explicit/inferred), confidence, method_version` | Generated claim → evidence |
| `ClaimRelation` | `source_claim_id, target_claim_id, relation, confidence, method_version` | Claim-to-claim relation |
| `InferenceStep` | `conclusion_claim_id, premise_refs, reasoning_text, model, prompt_version` | Reasoning chain |
| `ArtifactVersion` | `artifact_id, version, content, created_at, created_by` | Immutable research output |
| `ArtifactClaim` | `artifact_version_id, claim_id, position, rendered_as` | Claim presence in an artifact |
| `Verification` | `claim_id, evidence_id, verdict, score, method_version` | Citation consistency check |

### 4.3 Three kinds of claims

| Type | Asserted by | Evidence shape | Mandatory fields |
|---|---|---|---|
| **SourceClaim** | A source author | Must have an occurrence span in an Extraction | Author/document version, span, extraction confidence |
| **GeneratedClaim** | Indexa (AI) | EvidenceLink to spans or source claims; may include InferenceStep | Model, prompt version, generation time, confidence |
| **UserClaim** | The user | Optional evidence; may cite anything visible in the current KB | User ID, edit time |

**Hard rule: a generated claim must never be presented as a source claim.** The UI must show origin, the API must return `origin`, and exports must preserve it.

### 4.4 Evidence anchors and citation integrity

- `EvidenceSpan` references `extraction_id + character offsets`, not chunks.
- `quote_hash` detects text drift; if an Extraction is immutable (as required), a mismatch indicates corruption and the citation is marked invalid.
- Multi-hop evidence: a GeneratedClaim may link to a SourceClaim, which links to a span; citation resolution must expand the full chain.
- Resolution path:
  `ArtifactVersion → ArtifactClaim → GeneratedClaim → EvidenceLink → (EvidenceSpan | SourceClaim → Occurrence → EvidenceSpan) → Extraction → ContentVersion → Source`
  Every step must be in the same `kb_id`.
- A missing link (for example, a purged Extraction) must make the citation **unresolvable**, never silently redirect to new content.

### 4.5 Relation vocabulary and confidence

Recommended relation types (strength is separate):

| Relation | Definition | Example |
|---|---|---|
| `supports` | The text or claim supports the conclusion | A paper's data supports a conclusion |
| `contradicts` | The text or claim conflicts with the conclusion | Two reports give opposite figures for the same metric |
| `qualifies` | Provides a condition, scope, or exception | "Holds only under condition X" |
| `cites` | A claim cites another claim | A review cites a primary study |
| `mentions` | Mentions without support or refutation | Background context |

Keep three distinct confidences:

1. `extraction_confidence`: whether the span text was extracted accurately.
2. `relation_confidence`: whether the support/contradiction judgment is reliable.
3. `claim_confidence`: whether the proposition itself is likely true.

Do not collapse them into one "score". Model-reported confidence must carry a `method_version` and be presented as a model judgment, not as fact.

**"AI inference" is not a relation type.** It is `Claim.origin=ai` plus an `InferenceStep`. `EvidenceLink.basis=inferred` can indicate that the support relation is inferred by the model rather than explicit in the text.

### 4.6 Contradiction, temporal validity, and entity resolution

The document requires "identify conflicting evidence" but does not define when a conflict exists. At minimum:

1. **Temporal scope** (`temporal_scope`, e.g. "2024", "as of 2025-Q3"). "Revenue was X in 2024" and "revenue was Y in 2025" do not contradict.
2. **Entity resolution** (NVIDIA / NVIDIA Corp / Nvidia Corporation) before comparison; otherwise both false negatives and false positives follow.
3. **Numeric and unit normalization:** currency, units, basis (YoY vs QoQ, GAAP vs non-GAAP).
4. **Negation and qualification:** explicit negation, conditions, ranges.
5. **Contradiction types:** direct negation, numeric conflict, temporal conflict, definitional difference, perspective difference.
6. **Presentation:** a contradiction is a candidate with confidence and method version; high-impact cases require user confirmation. Never auto-assert that one side is wrong.

### 4.7 Inference steps

Without inference steps, "trace a conclusion to evidence" stops at evidence and cannot explain "why". Recommended:

- `InferenceStep(conclusion_claim, premises[], reasoning_text, model, prompt_version, created_at)`.
- Premises may be `EvidenceSpan`, `SourceClaim`, or `GeneratedClaim`.
- Multi-hop conclusions in answers must have at least one InferenceStep.
- The UI can expand "reasoning basis" and must label it as AI inference, not source text.
- Evaluation can sample and score reasoning chains separately.

### 4.8 Generation pipeline: structured output + verification gate

The document demands that citation accuracy not be sacrificed for fluency but does not specify a mechanism. Use two phases:

```text
1) Generation: the model returns structured output
   { answer_sections[], claims[{text, origin, evidence_refs[], inference?}] }
2) Verification: check every claim-evidence pair
   - Structural: refs exist, same KB, spans resolve
   - Semantic: NLI/LLM judge asks whether the evidence supports the claim
   - Failures: mark unsupported / drop / downgrade to speculation
3) Rendering: render only verified citations; label inference explicitly
```

Key points:

- Do not rely on the model writing `[1][2]` in prose; citations must come from structured fields.
- Make `citation_completeness` a publication gate: every factual sentence must have evidence or an explicit AI-inference marker.
- Persist verification results in `Verification` for audit and regression tests.
- Treat document content as untrusted data (see §1.7).

### 4.9 Versioning and source updates

- `ArtifactVersion` is immutable; user edits create a new version.
- Generated claims are bound to an `ArtifactVersion`; source updates never silently rewrite old artifacts.
- When a new `ContentVersion` appears for a `Source` referenced by an artifact, mark the artifact `stale` and offer re-evaluation. Old citations still point to the old `Extraction` and remain resolvable.
- Query "which artifacts are affected by this source update":
  `Source → ContentVersion → Extraction → EvidenceSpan → EvidenceLink → Claim → ArtifactClaim → ArtifactVersion`.
- Before deleting a source version, list affected artifacts; `RESTRICT` or require confirmation.

### 4.10 Evaluation definitions

The document lists metrics but not definitions.

| Metric | Definition | Data source |
|---|---|---|
| Citation Accuracy | Proportion of cited spans that actually support the attributed claim (human or NLI) | Gold citation pairs |
| Citation Completeness | Proportion of factual sentences with a citation or an explicit AI-inference marker | Gold answers |
| Faithfulness | Proportion of answer claims entailed by cited evidence | NLI/human |
| Claim Extraction P/R | Overlap between extracted source claims and human annotations | Annotated corpus |
| Contradiction P/R | Precision and recall of conflict detection | Contradiction gold set |
| Cross-doc Synthesis Quality | Coverage, balance, and citation completeness of multi-source synthesis | Human rating |
| Latency/Resource | End-to-end and per-stage time, memory, disk | Runtime metrics |

Build a gold set first: 50–100 documents, 100–200 claims, 50 queries, plus an annotation guide and inter-annotator agreement. Without gold data, these metrics cannot be compared across iterations.

### 4.11 Invariants (proposed)

| ID | Invariant |
|---|---|
| C1 | Every AI claim has an `origin`, model, and prompt version |
| C2 | Every SourceClaim has an occurrence span |
| C3 | Evidence anchors to an immutable Extraction character range |
| C4 | Generated claims are never presented as source claims |
| C5 | Contradictions are explicit; never silently hidden |
| C6 | Multi-hop conclusions have InferenceSteps |
| C7 | ArtifactVersions are immutable |
| C8 | Claim, evidence, and artifact share the same KB |
| C9 | Referenced evidence and versions cannot be deleted (RESTRICT) |
| C10 | Every citation has a Verification record before publication |

### 4.12 Conclusion

**The direction is correct; the concepts are conflated. This is blocking.** Decisions required before schema freeze:

1. Distinguish SourceClaim / GeneratedClaim / UserClaim; `origin` is mandatory.
2. Evidence anchors to spans, not chunks; `quote_hash` verifies drift.
3. Fix the relation vocabulary (supports / contradicts / qualifies / cites / mentions) and separate basis from confidence.
4. Introduce InferenceStep for multi-hop conclusions.
5. Adopt structured generation plus a citation verification gate, with results persisted.
6. Define Citation Accuracy / Completeness / Faithfulness and build a gold set.

---

## 5. Technology Validation and Spike Plan

### 5.1 Technology validation matrix

| Candidate | Role | Existing evidence | Main risk | Review verdict |
|---|---|---|---|---|
| Tauri 2 | Desktop shell | Production use in Omera and AI-Studio | Packaging/signing with a Python sidecar | **Approved** (S10) |
| Vue 3 | UI | Omera | None | **Approved** |
| Rust | Shell, process, OS integration | AI-Studio Job Objects | Do not put business logic in Rust | **Approved (shell only)** |
| Python + FastAPI | Core business logic | AI-Studio | Sidecar size, startup, AV false positives | **Approved** (S10) |
| Docling | PDF/Office parsing | No internal evidence | PyTorch dependency, size, speed, table quality | **Spike required (S1)** |
| Specialized parsers (pypdf/pdfplumber/python-docx/openpyxl/python-pptx) | Lightweight parsing | None | Layout/table quality | **Fallback (S1 comparison)** |
| LlamaIndex | RAG orchestration | None | Abstraction leakage, version churn, span-level citation control | **Spike required (S1b); may be rejected** |
| Qdrant | Vector store | None | Local-mode concurrency/crash recovery, collection overhead | **Spike required (S6)** |
| SQLite | Metadata | Omera, AI-Studio | Concurrent writes, WAL locking | **Approved** (S7) |
| PostgreSQL | Server metadata | OmniGraph | Migration cost | **Approved (later phase)** |
| BGE-M3 | Embeddings | Only bge-small in tcm | Size, CPU latency, ONNX quality, sparse output | **Spike required (S4)** |
| BGE-Reranker-v2-M3 | Reranking | None | Query latency, memory | **Spike required (S5); needs fallback** |
| Ollama | Local LLM | AI-Studio uses a similar llama.cpp setup | Process management, resource use | **Approved (optional in MVP)** |
| vLLM | Server LLM | None | Deployment complexity | **Later** |
| Docker | Server deployment | AI-Studio | None | **Approved (later)** |

### 5.2 Spike plan

| ID | Hypothesis | Method | Pass criteria | Blocking |
|---|---|---|---|---|
| S1 | Docling can parse PDF/Office within desktop-acceptable size and time | 100 samples (PDF 40, DOCX 20, XLSX 10, PPTX 10, MD 20); measure text accuracy, table accuracy, time, install size, peak memory | Text extraction ≥95% (born-digital PDF); tables ≥80%; ≤2s/page CPU; added install ≤1.5 GB | **Yes** |
| S1b | LlamaIndex does not block span-level citations or version control | Same retrieval task, LlamaIndex orchestration vs direct Qdrant plus custom orchestration | Equal citation precision; acceptable dependency delta; chunk→span mapping not hidden | No |
| S2 | Native file IDs reliably detect renames/moves | 1,000 files: same-volume rename/move, cross-volume move, drive-letter change, OneDrive placeholder, SMB | ≥99% same-volume detection; no false merges; documented fallback across volumes | **Yes** |
| S3 | Watching plus periodic reconciliation covers 100k files | Drop events, change files while the app is closed, change files offline | No misses after reconciliation; acceptable full-scan time and memory | No |
| S4 | BGE-M3 ONNX is acceptable on CPU/GPU | Embed 10k chunks; throughput, memory, dense+sparse quality on 50 queries | CPU ≥20 chunks/s; memory ≤2 GB; quality within 5% of the sentence-transformers baseline | **Yes** |
| S5 | Reranking latency is acceptable | Top-50 candidates; CPU/GPU; fp32/int8 | P95 ≤300 ms (GPU) / ≤1.5 s (CPU); measurable quality gain | No (can be disabled) |
| S6 | Qdrant local mode supports desktop and 100 KBs | 100 collections; concurrent read/write; kill -9 recovery; snapshots | No corruption; consistent index after recovery; acceptable collection overhead | No |
| S7 | SQLite/Qdrant dual writes stay consistent after a crash | kill -9 during indexing; restart reconciliation; injected write failures | No orphaned or missing points; reconciliation repairs; idempotency verified | **Yes** |
| S8 | Citation anchors survive parser upgrades | Extract one document with two parser versions; compare old citations | Old citations still point to the old Extraction; new extraction does not affect them | No |
| S9 | Claim extraction and contradiction detection reach usable precision | Gold set of 100 claims and 30 contradictions | Claim P ≥0.8; contradiction P ≥0.7, R ≥0.6 (first version) | No (MVP-2) |
| S10 | Python sidecar packaging is acceptable | Installer size, cold start, AV scan, signing | Installer ≤500 MB (excluding models); ≤3 s to UI; ≤8 s to ready | **Yes** |

**Execution order:** S2 → S7 → S1 → S10 (blocking first), then S4/S5/S6, then S8/S9.

### 5.3 Note on LlamaIndex

The audit confirms that none of the existing repositories has LlamaIndex experience. It may offer convenience for connectors and chunking, but it can also hide the `chunk → span` mapping, increase citation anchoring difficulty, and change default chunking/retrieval behavior across versions, hurting reproducibility.

Recommendation: **treat LlamaIndex as a replaceable orchestration library, not as the architectural core.** If S1b cannot show that it preserves citation precision and control, use the Qdrant client with custom orchestration.

---

## 6. Risk Register (Architecture Review)

| # | Risk | Type | Severity | Likelihood | Trigger | Mitigation |
|---|---|---|---|---|---|---|
| R1 | KB isolation bypassed by a missing filter | Security | Critical | High | New query or tool | Scope type, gateway, composite FKs, canary negative tests |
| R2 | Linked Storage breaks historical citations | Data integrity | Critical | High | Source modified/deleted | Persist Extraction text, optional byte snapshot, RESTRICT |
| R3 | File identity false merge/split | Data integrity | High | High | Rename/move/copy | Native file ID, hash fallback, ambiguity confirmation |
| R4 | SQLite/Qdrant inconsistency | Reliability | High | High | Crash or write failure | Outbox, deterministic IDs, startup reconciliation |
| R5 | Claim-origin confusion produces false citations | Product/compliance | High | High | Generation pipeline | Mandatory origin, verification gate, UI labels |
| R6 | Docling/PyTorch packaging infeasible | Engineering | High | Medium | Installer/cold start | S1/S10; specialized parser fallback; on-demand model download |
| R7 | BGE-M3/reranker latency on desktop | Performance | High | Medium | 100k-chunk library | Quantization, batching, optional GPU, disable rerank |
| R8 | Prompt injection from documents | Security | High | Medium | Agent reads documents | Evidence isolation, tool policy, parser sandbox |
| R9 | MVP scope too large | Delivery | High | High | 20 must-haves | Split MVP-0/1/2; defer Deep Research |
| R10 | No evaluation baseline | Quality | High | High | RAG tuning | Build gold set and metrics; CI regression |
| R11 | Server multi-tenancy rework | Architecture | Medium | Medium | Server Edition | tenant/principal fields now; RLS path |
| R12 | Model/dependency licensing | Legal | Medium | Medium | Distributing installers | License gate; model provenance records |

---

## 7. ADR Backlog (write and approve before implementation)

| ADR | Decision | Review recommendation | Status |
|---|---|---|---|
| ADR-001 | Single Python core plus a Tauri shell; desktop and server share business logic | Adopt | Approve |
| ADR-002 | KB metadata isolation: shared DB + `kb_id` + composite FKs + Scope (fallback: DB per KB) | Adopt B; A if database-level enforcement is mandatory | **Decision required (blocking)** |
| ADR-003 | Vector isolation: collection per KB (MVP) | Adopt A | **Decision required (blocking)** |
| ADR-004 | File identity chain: Source / Location / ContentVersion / Extraction / IndexGeneration | Adopt | **Decision required (blocking)** |
| ADR-005 | Linked Storage history: persist Extraction text plus optional byte snapshot | Adopt A + optional B | **Product decision required (blocking)** |
| ADR-006 | Citation anchors: Extraction + character span + quote_hash; chunks are retrieval-only | Adopt | **Decision required (blocking)** |
| ADR-007 | Claim–Evidence: separate origin, fixed relation vocabulary, InferenceStep, Verification | Adopt | **Decision required (blocking)** |
| ADR-008 | Index consistency: SQLite outbox + deterministic point IDs + startup reconciliation | Adopt | Approve |
| ADR-009 | Parsing stack: Docling plus specialized parser routing | Pending S1 | Spike required |
| ADR-010 | Provider abstraction and local model execution | Adopt | Approve |
| ADR-011 | Evaluation: gold set, metrics, CI regression | Adopt | Approve |
| ADR-012 | Server evolution: tenant/principal/RLS/object storage | Adopt, phased | Approve |
| ADR-013 | Retention and purge: RESTRICT plus impact analysis | Adopt | Approve |

---

## 8. Revised MVP Roadmap

### MVP-0: Vertical slice (estimate 8–10 weeks)

**Scope**

- KB creation and switching (single-user desktop, but schema carries tenant/principal).
- Local folder import (Managed + Linked), recursive scan, directory hierarchy preserved.
- Exact deduplication, change detection, version tables and minimal history (view and navigate).
- PDF and Markdown parsing; immutable Extractions.
- Hybrid retrieval plus reranking (rerank can be disabled).
- Single-turn chat with structured citations and click-through to the source.
- Job status, visible failures, retry, and recovery.

**Out of scope:** Office, URL, watching, probable duplicates, Deep Research, cross-document comparison, agent suggestions, Claim–Evidence.

**Exit criteria**

- 1,000-document import success ≥98%; second scan ≤10% of the first scan time.
- 100% of citations resolve (while the referenced version exists).
- Jobs recover after a crash; the index can be rebuilt.
- A Recall@10 baseline is established on 50 queries (no absolute threshold yet; measure first).

### MVP-1: Input surface and understanding (estimate 8–12 weeks)

- Office (DOCX/XLSX/PPTX), URL import.
- Folder watching plus periodic reconciliation.
- Probable-duplicate suggestions.
- History UI and diff overview.
- Document-level understanding: summary, entities, keywords, source-claim extraction.
- Agent classification suggestions (L1, recommend only).

**Exit criteria**

- Office parsing success ≥95%; zero missed changes after reconciliation.
- Source-claim extraction P ≥0.8 on the gold set.
- Historical citations remain resolvable after a source update (Linked mode).

### MVP-2: Cross-document and Deep Research (estimate 12–16 weeks)

- Cross-document comparison, conflict detection, multi-source synthesis.
- Deep Research: question decomposition, evidence collection, structured report, citation verification.
- Research Artifact editing/versioning/linking.
- Claim–Evidence visualization and audit.
- Proactive association (still L1).

**Exit criteria**

- Citation accuracy ≥0.9 (human gold set).
- Contradiction detection P ≥0.7, R ≥0.6 (gold set).
- 100% of factual sentences in Deep Research reports have citations or inference labels.

---

## 9. Gate Checklist Before Implementation

Before the first line of business code:

1. **ADR-002/003/004/005/006/007 approved** (KB isolation, vector isolation, identity chain, linked history, citation anchors, Claim–Evidence).
2. **KB isolation threat model and negative-test plan** reviewed; canary approach defined.
3. **Identity state machine** (discovered → active → missing/offline → tombstoned) frozen.
4. **ERD v1** frozen: every business table has `kb_id`; references use composite FKs; evidence anchors to Extractions.
5. **Blocking spikes S2/S7/S1/S10 passed**, or a documented fallback is approved.
6. **Evaluation corpus and metrics** defined: 50–100 documents, 100–200 claims, 50 queries, annotation guide.
7. **Retention/purge policy** confirmed by product (Linked history, version purge, RESTRICT).
8. **Parsing and model resource budgets** confirmed by S1/S4/S5 measurements (installer size, memory, latency).
9. **MVP-0 scope** confirmed by product (Deep Research, Office, URL, and agent suggestions are excluded).

Entering implementation before these conditions are met concentrates rework in the three most expensive places: data-model migration, citation reconstruction, and isolation repair.

---

## Appendix A: Handoff Document Issue List

| # | Section | Issue | Suggested change |
|---|---|---|---|
| A1 | §2.2 | Workspace spanning KBs is not prohibited | Add: a Workspace belongs to exactly one KB |
| A2 | §3.3 | Directory preservation, but no path history in the model | Add SourceLocation |
| A3 | §4.2 | Linked storage does not copy files, yet history must be accessible | Define the Extraction-text retention policy |
| A4 | §4.3 | Four IDs cannot express identity, parsing, and indexing | Add Location / Extraction / IndexGeneration |
| A5 | §5 diagram | Document version and index generation are coupled | Split into three layers; see §3.5 |
| A6 | §5.1 | "Attempt identity resolution" has no algorithm | Define file ID + hash + human confirmation |
| A7 | §5.2 | "Historical versions accessible" does not say what is accessible | Specify text/bytes/metadata |
| A8 | §7 diagram | AI Inference is a peer of Claim | Replace with origin + InferenceStep |
| A9 | §7 | "Ideally contain" weakens citation fields | Separate mandatory/optional; block publication if mandatory fields are missing |
| A10 | §7 | "Direct support" implies truth | Distinguish "the author asserts" from "the proposition is true" |
| A11 | §9 | L0/L1 versus agent-first ingestion is undefined | Define the agent as advisory/orchestrating only |
| A12 | §10 | Missing entities | Add Principal/Tenant/Grant/AuditEvent/JobAttempt, etc. |
| A13 | §11 | Candidate technologies have no status | Add approved/spike/fallback/rejected |
| A14 | §11 | LlamaIndex citation controllability is unassessed | Add S1b; it may be rejected |
| A15 | §12 | 20 must-haves are too broad | Split MVP-0/1/2 |
| A16 | §12 | "Basic Deep Research" is not basic | Move to MVP-2 |
| A17 | §13 | Idempotent indexing has no mechanism | Outbox + deterministic IDs + reconciliation |
| A18 | §13 | Evaluation requirements lack definitions | Define metrics and the gold set |
| A19 | §14 | Phase 1 is complete | Reference the audit report and update the status |
| A20 | §15 | "Do not modify existing repositories" is satisfied | Record audit completion and move to Phase 2 |

---

## Appendix B: Core Tables (conceptual fields, not final schema)

> These fields exist to test the model's internal consistency; they are not DDL.

**Source**

```text
id, kb_id, kind(file|url|connector), display_name, status,
created_at, updated_at, current_content_version_id, deleted_at
```

**SourceLocation**

```text
id, kb_id, source_id, path, volume_id, file_id,
is_current, first_seen_at, last_seen_at, missing_since
```

**ContentVersion**

```text
id, kb_id, source_id, hash_algo, content_hash, size_bytes,
captured_at, blob_id, origin(managed|linked|snapshot)
```

**Extraction**

```text
id, kb_id, content_version_id, parser, parser_version, config_hash,
text_blob_id, text_hash, page_map_json, tables_json, created_at
```

**IndexGeneration**

```text
id, kb_id, embedding_model_id, dim, chunker_version,
created_at, status(building|active|retired)
```

**Claim**

```text
id, kb_id, text, normalized_text, origin(source|ai|user),
author_ref, confidence, temporal_scope, created_at
```

**EvidenceLink**

```text
id, kb_id, claim_id, target_type(span|claim), target_id,
relation(supports|contradicts|qualifies|cites|mentions),
strength(strong|moderate|weak), basis(explicit|inferred),
confidence, method_version, created_at
```

**InferenceStep**

```text
id, kb_id, conclusion_claim_id, premise_refs_json,
reasoning_text, model, prompt_version, created_at
```

**ArtifactVersion**

```text
id, kb_id, artifact_id, version, content, created_by, created_at
```

---

*This is an architecture review only. No implementation has begun. Blocking decisions must be approved by the product owner before schema design and spikes proceed.*
