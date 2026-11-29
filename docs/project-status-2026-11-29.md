# Indexa — Project Status and Context Handoff

**Date:** 2026-11-29
**Repository:** https://github.com/BerryUIKI/Indexa (public)
**Phase:** Pre-implementation. Architecture review complete. No application code has been written.

---

## 1. Product in one paragraph

Indexa is a local-first AI knowledge workspace. It imports heterogeneous documents, understands their structure and claims, retrieves evidence with hybrid search, compares claims across documents, and produces answers and research artifacts in which every important conclusion traces back to a source location. The Knowledge Base is the primary data and security boundary. The confirmed product decisions are in the product handoff document (v0.1, 2026-11-29).

## 2. What has been completed

- **Phase 0 — architecture review:** completed, with three blocking findings.
- **Phase 1 — repository audit:** completed across six repositories.
- **Repository:** initialized under Apache-2.0, public on GitHub.
- **Engineering process:** defined, with gates G0–G5.
- **Issue backlog:** nine issues opened for decisions, spikes, and tracking.

## 3. Repository audit — conclusions

| Repository | Verdict | What it contributes |
|---|---|---|
| OmniGraph | Reference only; no code reuse | Only complete hybrid RAG (RRF, rerank, ACL, index generations), but under AFFiNE EE plus AGPL/unlicensed crates |
| Omera | Borrow designs; no direct code reuse | Tauri 2 + Vue 3 + SQLite; incremental scan, watcher journal, migrations, ONNX inference |
| AI-Studio | Reuse infrastructure code (Apache-2.0) | Rust `desktop-runtime`/`launcher` process lifecycle; local token + origin middleware |
| MediaArchiving | Reference only | Magic-byte probing; size-collision-then-hash dedup; resumable scan |
| BerryAI | Do not adopt | DeepSeek Harness fork; Electron/Node; domain mismatch |
| tcm-retrieval-bench | Reference only | BM25/dense baselines and Recall/nDCG/MRR metrics; no license |

Key fact: Qdrant, LlamaIndex, BGE-M3, and sqlite-vec appear **nowhere** in the six repositories. Indexa's retrieval core must be built from scratch.

## 4. Architecture review — blocking findings

1. **Knowledge Base hard isolation has no storage/index mechanism.** Isolation must be default-deny at the data layer. Global deduplication also creates a cross-KB existence side channel.
2. **Linked Storage contradicts historical versions.** "Do not copy files" and "historical versions must remain accessible" cannot both hold when the source changes or disappears.
3. **Claim–Evidence conflates source claims and AI-generated claims.** Origin, evidence anchors, relation types, and inference steps must be separated.

High-risk items: native file identity, SQLite/Qdrant dual-write consistency, Docling/BGE desktop resource footprint, and an oversized MVP.

## 5. Proposed architecture (not yet approved)

- **Desktop:** Tauri 2 + Vue 3 shell; Rust only for OS integration, process lifecycle, and updates.
- **Core:** one Python FastAPI service shared by desktop and server; no second business-logic implementation.
- **Storage:** SQLite as the source of truth; Qdrant as a rebuildable derived index; blob store for managed bytes.
- **Index consistency:** SQLite outbox, deterministic point IDs, startup reconciliation.
- **Identity:** `Source → SourceLocation → ContentVersion → Extraction → IndexGeneration`; citations anchor to immutable Extraction spans, not chunks.
- **Claims:** `origin` (source/ai/user) mandatory; relation vocabulary `supports/contradicts/qualifies/cites/mentions`; `InferenceStep` for multi-hop conclusions; verification gate before rendering citations.
- **Server Edition:** the same core image, PostgreSQL with tenant/principal fields and RLS, object storage, Qdrant server mode.

## 6. Engineering conventions

- **Language:** English for all project artifacts — documentation, comments, commits, issues, pull requests, ADRs.
- **Workflow:** trunk-based development. `main` is the only long-lived branch and must stay releasable; small commits; no long-lived feature branches.
- **Commits:** Conventional Commits in English.
- **License:** Apache-2.0. Third-party reuse is recorded in `THIRD_PARTY_NOTICES.md`.
- **Decisions:** irreversible or costly choices are recorded as ADRs in `docs/adr/`.

## 7. Repository contents

```text
README.md
CONTRIBUTING.md
LICENSE
NOTICE
THIRD_PARTY_NOTICES.md
.editorconfig
.gitattributes
.gitignore
docs/indexa-repo-audit-2026-11-29.md
docs/architecture-review-2026-11-29.md
docs/engineering-process.md
```

## 8. Issue backlog

| # | Title | Type | Status / recommendation |
|---|---|---|---|
| 1 | Choose the KB isolation enforcement model | Blocking decision | Metadata option B (single DB + `kb_id` + composite FKs + Scope); vectors collection-per-KB; per-KB dedup |
| 2 | File identity chain and historical versions for Linked Storage | Blocking decision | Adopt identity chain; persist Extraction text; native file ID spike S2 |
| 3 | Separate source claims from generated claims | Blocking decision | Adopt origin separation, span anchors, InferenceStep, verification gate |
| 4 | SQLite/Qdrant consistency: outbox and deterministic point IDs | Decision | Approve outbox + `uuid5(generation_id, chunk_id)` + reconciliation |
| 5 | Validate Docling vs specialized parsers and LlamaIndex | Spike | Run S1/S1b before ADR-009 |
| 6 | Split MVP into MVP-0/1/2; exclude Deep Research from MVP-0 | Product decision | Approve the split |
| 7 | Define the retrieval and citation evaluation baseline | Quality decision | Gold set + metric definitions |
| 8 | Reserve tenant and principal model for Server Edition | Decision | Reserve fields now; RLS later |
| 9 | Architecture gates G0–G5 | Tracking | Stays open until G5 |

## 9. Gates and status

| Gate | Status | Evidence required |
|---|---|---|
| G0 Scope | Open | Issue #6 |
| G1 Decisions | Open | Issues #1–#3, ADR-002 to ADR-007 |
| G2 Spikes | Not started | S2, S7, S1, S10 (blocking); then S4/S5/S6 |
| G3 Engineering base | Not started | OpenAPI v1, schema v1, migration tests, CI gates |
| G4 Vertical slice | Not started | MVP-0 acceptance criteria |
| G5 Release | Not started | Signed installers, beta/stable, rollback drill |

## 10. Next actions, in order

1. Resolve **#1** (KB isolation), then **#2** (identity/versioning), then **#3** (Claim–Evidence).
2. Write and approve **ADR-002 to ADR-007**; close the corresponding issues.
3. Resolve **#6** (MVP scope) and **#7** (evaluation baseline).
4. Run the blocking spikes **S2** (native file identity) and **S7** (SQLite/Qdrant consistency), then **S1** and **S10**.
5. Build the G3 engineering base: OpenAPI, schema v1, migrations, CI gates.
6. Start the MVP-0 vertical slice only after G3.

## 11. Resume checklist on a new device

```bash
git clone https://github.com/BerryUIKI/Indexa.git
cd Indexa
gh auth status
```

Then:

1. Read `README.md`, `docs/architecture-review-2026-11-29.md`, and `docs/engineering-process.md`.
2. Open issues #1–#3 and add a decision or comment.
3. Do not write application code before G3 closes.
4. No local-only state is required: all project artifacts are in the repository.
5. The original product handoff was stored at `C:\Users\ArtSu\Downloads\writing-block.md` on the previous device; copy it to the new device if it is still needed.

## 12. Caveats

- The audit used the GitHub `origin` HEAD of each repository because `F:\dev` was not mounted; unpushed local changes were not covered.
- The audit and review are static: no audited code was executed.
- The repository is public. It contains no secrets; keep it that way.
- GitHub CLI is authenticated as `BerryUIKI`; the repository is public and pushes go to `origin/main`.
