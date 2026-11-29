# Indexa — Existing Codebase and Architecture Audit

- **Audit date:** 2026-11-29
- **Audit role:** Senior Software Architect / Codebase Auditor
- **Repositories audited:** OmniGraph, Omera, AI-Studio, MediaArchiving, BerryAI, tcm-retrieval-bench
- **Audit type:** Read-only. No audited repository was modified, deleted, or renamed.

---

## 0. Scope, Method, and Limitations

### 0.1 Audit source

`F:\dev`, the external development drive, was not mounted during the audit (the machine had only the C: and D: physical disks). With the owner's confirmation, the audit used the default-branch HEAD of each repository's GitHub `origin`, cloned shallowly into a temporary directory. Nothing was written into the project.

| Repository | Snapshot commit | Snapshot date | Notes |
|---|---|---|---|
| OmniGraph | `ea93d85` | 2026-09-03 | `main`; last GitHub push 2026-09-03 |
| Omera | `8bdd80e` | 2026-11-03 | `main`; other refs active until 2026-11-28 |
| AI-Studio | `cf8e3d7` | 2026-11-29 | `main` |
| MediaArchiving | `3190780` | 2026-11-19 | `main` |
| BerryAI | `9fefcd43` | 2026-11-01 | `dev` |
| tcm-retrieval-bench | `1da5621` | 2026-09-22 | `main` |

### 0.2 Method and status definitions

- Read source files, dependency manifests (`Cargo.toml`, `package.json`, `requirements.txt`), database schemas, test directories, CI workflows, and license files.
- **README claims were not taken at face value.** Conflicts between README and code are called out explicitly.
- Capability status:
  - ✅ **Fully implemented**: production call path exists, not a placeholder, with tests or a clear runtime entry point
  - 🟡 **Partially implemented**: usable but scoped (only some file types / server-side only / key step missing / weak tests)
  - ⛔ **Skeleton or placeholder**: only types, interfaces, or scaffolding
  - ❌ **Not implemented / not found**

### 0.3 Limitations (must be understood)

1. **Unpushed local changes were not covered.** GitHub HEAD may differ from the `F:\dev` working copies; local uncommitted experiments are outside these conclusions.
2. **Shallow clones do not include full history.** Commit counts come from the GitHub API; branch evolution and rollback cost were not assessed.
3. **No repository was run** (read-only audit). Conclusions are based on static reading; "fully implemented" does not mean "verified runnable".
4. The full third-party dependency closure was not audited; only key dependencies and license risk points were checked.

---

## 1. Executive Summary

### 1.1 One-sentence conclusion

**Indexa should be built as a new repository with selective code reuse and extensive design borrowing — not derived from any existing repository.** None of the six repositories provides the document-RAG engine Indexa needs. The only complete hybrid-retrieval implementation is OmniGraph's, and its relevant code sits under the **AFFiNE Enterprise Edition (EE) directory** while depending on **AGPL-3.0** and **unlicensed** crates. It cannot be reused.

### 1.2 Key findings

**Finding 1: The target retrieval stack barely exists in the existing repositories.**
A full-text search across all six repositories (all file types) found:

| Target technology | Occurrences |
|---|---|
| Qdrant | **0** |
| LlamaIndex | **0** |
| BGE-M3 | **0** |
| BGE-Reranker | Only one Cloudflare-hosted `@cf/baai/bge-reranker-base` reference in OmniGraph (cloud model, not local v2-m3) |
| sqlite-vec | **0** |
| pgvector | OmniGraph only (30 files) |
| Rerank | OmniGraph only (36 files) |
| BM25 | OmniGraph and tcm-retrieval-bench only |
| Hybrid | OmniGraph only (real RRF fusion) |

In other words, Indexa's retrieval core (BGE-M3 dense+sparse, Qdrant, local reranking, hybrid retrieval) **must be built from scratch**. The existing repositories can provide design and evaluation references, not an engine.

**Finding 2: The only complete RAG implementation is doubly license-encumbered.**
OmniGraph's hybrid retrieval lives in `packages/backend/server/src/plugins/copilot/`, which is governed by the **AFFiNE Enterprise Edition License** (production use without a subscription and redistribution are prohibited). Its retrieval and LLM dependencies `memory-indexer` and `llm_adapter` are explicitly allowlisted as **AGPL-3.0** in `deny.toml`, and `safefetch` has **no upstream license declaration**. Any code reuse would import both the EE and AGPL constraints.

**Finding 3: Omera is the closest match to Indexa's desktop stack.**
Omera is Tauri 2 + Vue 3 + Rust + SQLite, Apache-2.0, with 728 commits, 108 stars, three-platform CI, and 113 test-related files. Its file scanning, incremental indexing, SHA-256 deduplication, filesystem watcher journal, SQLite migration discipline, and ONNX local inference (CLIP/WD14) are high-quality references. However, all business logic is in Rust, and it only handles images — no document parsing, full-text search, or hybrid retrieval.

**Finding 4: AI-Studio provides the most mature "desktop shell + local Python service" runtime pattern.**
AI-Studio is FastAPI + Tauri 2 (React) + a Rust launcher/desktop-runtime, Apache-2.0, with 493 commits. Its Rust `desktop-runtime` implements Windows Job Objects, health checks, graceful shutdown, and single-instance locking. `backend/app/core/session.py` implements a per-launch ephemeral token plus an origin allowlist for the local service. Both match Indexa's "desktop-managed local backend" requirement, and the license is clean — **the only code this audit recommends reusing directly**.

**Finding 5: The other three repositories have no code-reuse value (but some reference value).**
- **MediaArchiving:** 3,124 lines of Rust, only 6 commits, stage 2 explicitly unimplemented. Its magic-byte probing and size-collision-then-hash dedup strategy are worth borrowing, but the code is a media-archiving CLI, not a knowledge-base component.
- **BerryAI:** a mirror/lightly modified fork of DeepSeek Harness (MIT); all 24,924 commits and 51 contributors come from upstream. The domain is a coding-agent harness on Electron + Node, incompatible with Tauri + Python + Vue.
- **tcm-retrieval-bench:** research benchmark scripts with **no LICENSE file** (all rights reserved by default) and one commit. Its BM25/dense retrieval and Recall/nDCG/MRR metrics are useful method references; the code is not reusable.

**Finding 6: None of the repositories solves "desktop + server with a single business logic".**
- OmniGraph maintains two implementations (local nbstore + NestJS/Postgres server) — exactly the duplication Indexa must avoid.
- Omera is desktop-only; its `DatabaseDialect` enum (SQLite/MySQL/Postgres) has **only a SQLite implementation**, a false portability signal.
- AI-Studio's Python backend can run both locally and in Docker — the only near-example of a single business logic — but it is tightly coupled to image generation.

This drives Indexa's core architecture decision: **there must be exactly one copy of business logic from day one**, and the data model must reserve `workspace_id`.

### 1.3 Reuse summary

| Repository | Overall recommendation | Reusable code | Reference only |
|---|---|---|---|
| OmniGraph | **Reference only (avoid code reuse)** | None | Hybrid RRF, ACL filtering, index generations/leases |
| Omera | **Borrow + selective port** | No direct Python reuse; designs are portable | Scanner, watcher journal, SQLite migrations, ONNX inference |
| AI-Studio | **Reuse infrastructure code** | `desktop-runtime`, `launcher`, `session.py` (Apache-2.0) | Process supervision, task registry, provider broker |
| MediaArchiving | **Reference only** | None | Magic-byte probing, size-collision + BLAKE3 dedup, resumable scan |
| BerryAI | **Do not adopt** | None | Provider-neutral LLM service, job abstraction |
| tcm-retrieval-bench | **Reference only** | None (no license) | Retrieval metrics and benchmark methodology |

---

## 2. Repository Inventory

### 2.1 OmniGraph

| Item | Content |
|---|---|
| Positioning | "Multimodal knowledge base + infinite canvas" derived from AFFiNE / BlockSuite |
| Stack | TypeScript 5/6, React 19, NestJS, Electron 39, Rust (NAPI-RS/UniFFI), Tauri 2 (prototype), PostgreSQL + pgvector, Redis + BullMQ |
| Size | 10,135 tracked files; 5,845 `.ts`, 1,126 `.tsx`, 565 `.swift`, 237 `.rs`; ~64,230 lines of server-side TypeScript |
| Commits | **13** (snapshot import of AFFiNE, not a long-running project); 0 stars, 0 forks |
| Structure | `packages/backend/{server,native}`, `packages/frontend/{core,apps,component,...}`, `blocksuite/`, `tools/`, `tests/` |
| Entry points | Server `packages/backend/server/src/index.ts`; production desktop `packages/frontend/apps/electron/`; Tauri prototype `packages/frontend/apps/tauri/src-tauri/src/main.rs` |
| Database | PostgreSQL + pgvector (Prisma 6); Redis (BullMQ / socket.io adapter) |
| Build | pnpm workspaces + Turborepo + Cargo workspace; `.docker/dev/compose.yml.example` (Postgres/Redis/Mailpit) |
| Tests | 921 test-related files (Vitest/Rust) |
| License | Root LICENSE: MIT + **AFFiNE EE License for `packages/backend/server` and `packages/common/native`**; BlockSuite is MPL-2.0 |
| Main risks | EE production restriction; `deny.toml` allowlists AGPL (`memory-indexer`, `llm_adapter`, `path-ext`); `safefetch` unlicensed; 13 commits imply very high upstream-sync cost |

**README vs implementation:** the README claims a "Desktop Client (Electron / Tauri)" and a "High-Performance Rust Core". The Tauri app is actually **351 lines** (`commands.rs` 71 + `storage.rs` 249 + `lib.rs` 25 + `main.rs` 6) with seven commands (`get_system_info`, `save_canvas_nodes`, `load_canvas_nodes`, `search_canvas_nodes`, `save_graph_links`, `get_all_graph_links`, `greet`) — a SQLite graph-node prototype. The production desktop is Electron.

### 2.2 Omera

| Item | Content |
|---|---|
| Positioning | Local asset manager and prompt studio for AI-generated images |
| Stack | Tauri 2, Vue 3.5, Vite 6, Rust 2021, SQLite (rusqlite bundled), ONNX Runtime (`ort`), `notify` file watching |
| Size | 619 files; ~44,800 lines of Rust; 52 Vue files; 113 test-related files |
| Commits | **728**, 2 contributors; 108 stars, 6 forks; three-platform CI plus a macOS App Store release workflow |
| Structure | `crates/{omera-domain,omera-metadata,omera-scan,omera-storage,omera-tagger,omera-clip,omera-comfy}` + `src-tauri/` + Vue frontend |
| Entry points | `src-tauri/src/main.rs` → `omera_lib::run()`; state in `src-tauri/src/lib.rs::AppState` |
| Database | SQLite; append-only `MIGRATIONS: &[&str]` (`crates/omera-storage/src/migrations.rs`) driven by `PRAGMA user_version` |
| Key modules | `omera-scan/src/scanner.rs::Scanner::scan_folder`; `omera-scan/src/pipeline.rs::compute_file_hash`; `src-tauri/src/watcher.rs::LibraryWatcher`; `omera-storage/src/db.rs::Database::search_similar_files`; `omera-clip/src/model.rs::ClipEngine` |
| License | Apache-2.0 (clean) |
| Main risks | No user/auth model; no full-text search; `commands.rs` is 5,378 lines with 169 Tauri commands |

### 2.3 AI-Studio

| Item | Content |
|---|---|
| Positioning | Creative workspace for image generation (cloud APIs or local ComfyUI/SD WebUI) |
| Stack | Python 3.11 + FastAPI + aiosqlite; React 18 + Tauri 2.6; Rust launcher/desktop-runtime; Docker |
| Size | 527 files; 190 `.py`, 85 `.tsx`, 20 `.rs`; 91 files under `backend/tests` |
| Commits | **493**; 3 stars, 12 open issues (active) |
| Structure | `backend/app/{api,core,runtime,runners,storage,schemas,nodes}`, `frontend/`, `desktop-runtime/`, `launcher/` |
| Entry points | `backend/app/main.py` (FastAPI, 1,364 lines, 88 endpoints); `launcher/src/main.rs`; `frontend/src/main.tsx` |
| Database | SQLite (`backend/app/storage/db.py`; tables: projects/assets/runs/tasks/task_events/workflow_events/cache_entries/agent_conversations) |
| Key modules | `backend/app/runtime/supervisor.py::ComfySupervisor`; `backend/app/runtime/llama_server/llama_supervisor.py`; `backend/app/runtime/engine_manager.py`; `backend/app/core/task_registry.py::TaskLifecycleRegistry`; `backend/app/core/provider_broker.py::ProviderBroker`; `backend/app/core/session.py`; `desktop-runtime/src/lib.rs::spawn_backend` |
| Deployment | `Dockerfile` + `docker-compose.yml` (the same FastAPI service runs locally or in a container) |
| License | Apache-2.0 (full `LICENSE`); GitHub metadata says NOASSERTION (a metadata issue, not a licensing issue) |
| Main risks | Monolithic `main.py` (1,364 lines / 88 endpoints); business logic tightly coupled to ComfyUI/image generation; no user model |

### 2.4 MediaArchiving

| Item | Content |
|---|---|
| Positioning | Scan-assess-plan-report workflow for large media libraries (stage 2 destructive operations are not implemented) |
| Stack | Rust 2021; `rusqlite`, `blake3`, `clap`, `walkdir`, `kamadak-exif`, `imagesize` |
| Size | 3,124 lines of Rust; 20 files; one integration test file |
| Commits | **6**; 0 stars |
| Structure | `crates/mediaarchiving_core/{probe,inventory,scan,analysis,plan,policy,report,stage2}.rs` + `crates/mediaarchiving_cli` |
| Entry point | `crates/mediaarchiving_cli/src/main.rs` (`ma scan` / `ma plan` / `ma status`) |
| Database | SQLite (`files`: path primary key, size, mtime, container, width/height/duration, hash) |
| Key modules | `probe.rs::sniff` (magic-byte detection), `scan.rs::hash_size_collisions` (BLAKE3 only for size collisions), `inventory.rs::size_collisions` |
| License | `Cargo.toml` declares "MIT OR Apache-2.0", but the repository has **no LICENSE file** and GitHub metadata says none (add the file or it defaults to all rights reserved) |
| Main risks | Stage 2 is interfaces only (`stage2.rs` begins "Status: interfaces only"); no retrieval or embeddings |

### 2.5 BerryAI

| Item | Content |
|---|---|
| Positioning | **A mirror/lightly modified fork of DeepSeek Harness (`@deepseek-ai/dsh`)** — a coding-agent harness, unrelated to this project's domain |
| Stack | TypeScript, Node ≥24, Electron, pnpm workspaces, Cordis plugin framework |
| Size | 20,233 files; 6,042 `.ts`, 821 `.tsx`; 343 MB |
| Commits | **24,924**, 51 contributors (all upstream history); the default branch's latest commit is a local merge (`chore/pin-node-24`) |
| Structure | `apps/{cli,desktop,desktop-host,web}`, `packages/{llm,jobs,fs,session,storage,sandbox,host,...}`, `python/sdk`, `native/system` |
| Entry points | `apps/cli`, `apps/desktop` (Electron), `packages/host/webserver` |
| Database | Session JSONL + `packages/storage/storage-sqlite` |
| Key capabilities | Provider-neutral LLM service (`packages/llm/llm`), background jobs (`packages/jobs`), sandboxed filesystem (`packages/fs`) |
| License | MIT; `THIRD_PARTY_NOTICES.md` includes `@anthropic-ai/claude-agent-sdk` ("SEE LICENSE IN README.md") and an MPL-2.0 LibreOffice kit |
| Main risks | Domain mismatch; Node/Electron runtime conflicts with Tauri + Python; reuse means importing 20k files and a plugin framework |

### 2.6 tcm-retrieval-bench

| Item | Content |
|---|---|
| Positioning | "Facet-Bridged Retrieval (FBR)" research benchmark over classical Chinese medicine texts, targeting a SIGIR short/resource paper |
| Stack | Python 3 (standard library mostly); `jieba`, optional `sentence-transformers`, NumPy |
| Size | 29 files; seven `.py` files; one commit |
| Structure | `benchmark/{build_corpus,build_pool,check_pool_recall,check_terms,metrics,retrievers,run_baselines}.py`; `queries/`, `gold/`, `paper/`, `docs/` |
| Entry point | `python benchmark/run_baselines.py` |
| Storage | No database; in-memory BM25 + NumPy vectors + `.npy` cache; `data/` is gitignored |
| Key modules | `retrievers.py::BM25`, `retrievers.py::VectorRetriever`, `metrics.py::{recall_at_k,ndcg_at_k,mrr}` |
| License | **No LICENSE file** (all rights reserved by default); the corpus derives from MIT-licensed TCM-Library, but this repository declares no license |
| Main risks | Code is not reusable; only 56 queries with annotation in progress; no hybrid fusion or reranking |

### 2.7 External dependencies, build, and deployment

| Repository | Key external dependencies | Build | Deployment / distribution |
|---|---|---|---|
| OmniGraph | NestJS, Prisma 6, pgvector, BullMQ, ioredis, React 19, Electron 39, Tauri 2, NAPI-RS, `memory-indexer`, `llm_adapter`, `doc_extractor`, `affine_doc_loader` | pnpm workspaces + Turborepo + Cargo workspace; Node ≥22.12 | `.docker/dev/compose.yml.example` (Postgres/Redis/Mailpit); GitHub Actions `release-desktop*.yml` builds Electron desktop artifacts |
| Omera | `rusqlite` (bundled), `ort` (ONNX Runtime), `tokenizers`, `notify`, `tauri 2`, `keyring`, `ureq`, `sha2`, `walkdir` | pnpm + `tauri build` + `cargo`; Rust 1.75+ | GitHub Releases; `mas-release.yml` (Mac App Store), `signed-update-qualification.yml`, `windows-installer-size.yml` |
| AI-Studio | FastAPI, uvicorn, pydantic, aiosqlite, httpx, Pillow, quickjs-ng, React 18, Tauri 2.6, `ureq`, `windows-sys` | Vite + `tsc` + Cargo; `backend/requirements.txt` | `Dockerfile` + `docker-compose.yml`; the launcher discovers Python and supervises the backend (`desktop-runtime`) |
| MediaArchiving | `rusqlite`, `blake3`, `clap`, `walkdir`, `kamadak-exif`, `imagesize`, `rayon` | `cargo build --release` | Single-binary CLI; no server |
| BerryAI | Cordis, Electron, DeepSeek SDK, `@anthropic-ai/claude-agent-sdk`, LibreOffice kit, tsdown | pnpm + `tsc` + tsdown; Node ≥24.9 | Electron packaging scripts (win/mac), `package:*` |
| tcm-retrieval-bench | `jieba`, `sentence-transformers`, NumPy | `pip install -r benchmark/requirements.txt` | Research scripts; no deployment artifact |

### 2.8 Cross-repository comparison

| Dimension | OmniGraph | Omera | AI-Studio | MediaArchiving | BerryAI | tcm |
|---|---|---|---|---|---|---|
| Aligned with Indexa's desktop stack | Low (React/Electron) | **High (Tauri 2 + Vue 3)** | Medium (Tauri 2 + React + Python) | Low (CLI) | Low (Electron/Node) | None |
| Reusable code volume | 0 (license-blocked) | Medium (Rust, needs porting) | **Medium (Rust/Python infrastructure)** | Low | 0 (domain mismatch) | 0 (no license) |
| Engineering maturity | Low (13 commits) | **High (728)** | Medium-high (493) | Low (6) | High (upstream) | Low (1) |
| License cleanliness | **Very poor (EE + AGPL)** | **Good (Apache-2.0)** | **Good (Apache-2.0)** | Medium (declaration/file mismatch) | Good (MIT, special third parties) | **Poor (no license)** |
| Domain overlap with Indexa | Medium (knowledge base/RAG) | Low-medium (image assets) | Low (image generation) | Low (media archiving) | None | Low (retrieval evaluation) |

---

## 3. Verified Implementation Matrix

Legend: ✅ fully implemented / 🟡 partially implemented / ⛔ skeleton / ❌ not implemented or not found. Abbreviations: OM=OmniGraph, OMe=Omera, AIS=AI-Studio, MA=MediaArchiving, BA=BerryAI, TCM=tcm-retrieval-bench.

### 3.1 Summary table

| # | Capability | OM | OMe | AIS | MA | BA | TCM |
|---|---|---|---|---|---|---|---|
| 1 | File scanning | ❌ | ✅ | 🟡 | ✅ | ❌ | ❌ |
| 2 | Incremental indexing | 🟡 | ✅ | ❌ | ✅ | ❌ | ❌ |
| 3 | Fingerprinting and deduplication | 🟡 | 🟡 | ✅ | ✅ | ❌ | ❌ |
| 4 | Document parsing | 🟡 | 🟡 | 🟡 | 🟡 | 🟡 | 🟡 |
| 5 | Embedding generation | ✅ | ✅ | ❌ | ❌ | ❌ | ✅ |
| 6 | Vector storage | ✅ | 🟡 | ❌ | ❌ | ❌ | 🟡 |
| 7 | Full-text search | ✅ | ❌ | ❌ | ❌ | ❌ | ✅ |
| 8 | Hybrid retrieval | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ |
| 9 | Reranking | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ |
| 10 | Model routing | ✅ | ❌ | ✅ | ❌ | ✅ | ❌ |
| 11 | Local model execution | 🟡 | ✅ | ✅ | ❌ | ❌ | ✅ |
| 12 | Background task management | ✅ | 🟡 | ✅ | ❌ | ✅ | ❌ |
| 13 | Runtime process management | ❌ | ❌ | ✅ | ❌ | ✅ | ❌ |
| 14 | Authentication and authorization | ✅ | ❌ | 🟡 | ❌ | ❌ | ❌ |
| 15 | Multi-user data isolation | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ |
| 16 | Desktop–server communication | 🟡 | ❌ | ✅ | ❌ | ✅ | ❌ |

### 3.2 Evidence by capability

#### 1) File scanning

- **Omera ✅:** `crates/omera-scan/src/scanner.rs::Scanner::scan_folder` (line 232); recursive `walkdir`, hidden-file filtering, container detection; full `ScanStats{found,added,updated,unchanged,removed}`; test `incremental_scan_skips_unchanged_files`.
- **MediaArchiving ✅:** `crates/mediaarchiving_core/src/scan.rs::scan`; batched (default 2,000) transactional writes; `probe.rs::sniff` identifies containers from a 32-byte magic prefix.
- **AI-Studio 🟡:** model-directory scanning only (`/api/v1/models/scan`, `app/core/hub_inventory.py`), not user-document scanning.
- **OmniGraph / BerryAI / tcm ❌:** OmniGraph imports documents server-side but has no filesystem walker; BerryAI only has agent `glob/grep` tools; tcm exports a fixed corpus.

#### 2) Incremental indexing

- **Omera ✅:** `Scanner::scan_folder` loads `db.list_file_fingerprints(folder_id)` and skips files whose `(size, mtime)` match (scanner.rs:261-290); `ScanOptions.force` supports forced rebuilds.
- **MediaArchiving ✅:** compares `(size, mtime)` against the existing inventory (lines 133-145) and re-probes only changed files; `Inventory::prune_missing` handles deletions.
- **OmniGraph 🟡:** incremental embedding projections (`embedding_projections.status`, `content_revision`, `descriptor_revision`, `recipe_revision`, `next_attempt_at`, leases) in `packages/backend/native/src/runtime/sql/embedding.sql` and `backend_runtime/embedding/store.rs::claim_projection`; no filesystem incremental scan.
- **AI-Studio / BerryAI / tcm ❌.**

#### 3) Fingerprinting and deduplication

- **AI-Studio ✅:** `backend/app/core/content_identity.py::hash_file` (SHA-256, 1 MB chunks); `managed_asset_identity` verifies content has not changed; `app/core/cache.py::compute_content_hash` builds node-output cache keys.
- **MediaArchiving ✅:** `scan.rs::hash_size_collisions` — **BLAKE3 only for files whose size collides with another file**, avoiding a full-library hash pass; `Inventory::size_collisions` uses `GROUP BY size HAVING COUNT(*) > 1`.
- **Omera 🟡:** `crates/omera-scan/src/pipeline.rs::compute_file_hash` (SHA-256) and `files_have_identical_content` are used for the AIGC pipeline cleanup queue and source revalidation; **there is no library-wide dedup index**.
- **OmniGraph 🟡:** `embedding_indexes.fingerprint` (provider/model/endpoint fingerprint) and `content_revision` ensure index consistency; not file-level dedup.
- Others ❌.

#### 4) Document parsing

- **OmniGraph 🟡:** `packages/backend/native/src/doc_loader.rs` parses and chunks through the external `doc_extractor` crate (`Chunk{index, content}`); `doc.rs` uses `affine_doc_loader` to produce Markdown/search projections. **Key risk:** `doc_extractor` and `affine_doc_loader` have empty crates.io license metadata and originate from the AFFiNE repository (MIT + EE mixed).
- **Omera 🟡:** image/video metadata only — `crates/omera-metadata/src/{pnginfo,exif,comfyui,novelai,easydiffusion,fooocus,invokeai,sidecar,video}.rs` extract prompts/models/LoRAs/samplers; no text-document parsing.
- **AI-Studio 🟡:** `app/core/media_validator.py` validates image bytes and dimensions only; no PDF/Office parsing.
- **MediaArchiving 🟡:** `probe.rs` extracts container, dimensions, duration, EXIF orientation/ICC flags; no body-text extraction.
- **BerryAI 🟡:** `packages/document/office-to-pdf` converts through LibreOffice; no chunking or text indexing.
- **tcm 🟡:** `build_corpus.py` exports layered Markdown from TCM-Library frontmatter and its three layer markers (original text, classical commentary, modern paraphrase); not a general parser.

#### 5) Embedding generation

- **OmniGraph ✅:** `packages/backend/server/src/plugins/copilot/embedding/native.ts::NativeEmbeddingService` → `BackendRuntimeProvider.embedding*` → Rust `runtime/backend_runtime/embedding/worker.rs`; fixed **1024 dimensions**, cosine (`embedding.sql` has `CHECK (dimensions = 1024)`).
- **Omera ✅:** `crates/omera-clip/src/model.rs::ClipEngine`, using `ort` (ONNX Runtime) to load separate visual/textual models plus a tokenizer and emit normalized vectors; `crates/omera-tagger` is a WD14 tag model; models download from HuggingFace (`src-tauri/src/commands.rs::download_tagger_model`, with mirror support).
- **tcm ✅:** `benchmark/retrievers.py::VectorRetriever`, `sentence-transformers` + `BAAI/bge-small-zh-v1.5`, normalized vectors, `.npy` cache.
- **AI-Studio / MediaArchiving / BerryAI ❌.**

#### 6) Vector storage

- **OmniGraph ✅:** PostgreSQL + pgvector; `embedding_chunks` written as `::vector` (`embedding/store.rs:281-292`), with index-generation switching, lease-fenced commits, GC, and per-workspace isolation.
- **Omera 🟡:** `file_embeddings(file_id, model_id, dimensions, embedding BLOB)`; `db.rs::search_similar_files` (line 2758) does a **full table scan with cosine similarity computed in Rust**, using a `BinaryHeap` for top-K. Suitable for tens of thousands of images, not large-scale or concurrent use.
- **tcm 🟡:** in-memory NumPy matrix dot products (`retrievers.py::VectorRetriever.search`); no persistent vector store.
- Others ❌.

#### 7) Full-text search

- **OmniGraph ✅:** `packages/backend/native/src/search_index/` built on `memory-indexer` (in-memory full-text index with field schemas, queries, aggregations, sorting), plus a generation-based search runtime `runtime/backend_runtime/search/{generation,runtime,query_runtime}.rs` with high-water marks and snapshot consistency.
- **Omera ❌:** no FTS5; search is SQL `LIKE` concatenation (`db.rs:908` onward: `json_extract(metadata,'$.prompt') LIKE ?`, etc.) over prompts/models/samplers.
- **tcm ✅:** `retrievers.py::BM25` (k1=1.5, b=0.75; character bigrams or jieba tokens), pure in-memory.
- Others ❌.

#### 8) Hybrid retrieval

- **OmniGraph ✅:** `packages/backend/server/src/plugins/copilot/retrieval/document.ts::search` (lines 97-232) runs lexical (`searchDocsByKeyword`) and vector (`matchWorkspaceDocCandidates`) in parallel, reranks the vector side, then fuses with **RRF (`score = 1/(60+rank)`)**, deduplicating by `docId:unitId`, capping three hits per document, and returning `retrievalMode: 'hybrid'|'lexical'|'vector'` plus `degradedReason`.
- **tcm ❌:** each retriever is evaluated independently; no fusion.
- Others ❌.

#### 9) Reranking

- **OmniGraph ✅:** `packages/backend/server/src/plugins/copilot/embedding/rerank.ts::CopilotRerankService.rerank` calls the runtime through `EMBEDDING_RERANK_RUNTIME`; on a score-count mismatch or error it **falls back to distance ordering** rather than failing.
- Others ❌.

#### 10) Model routing

- **OmniGraph ✅:** `packages/backend/native/src/llm/route/catalog.rs` defines `RouteOperation{Chat,Structured,Embedding,Rerank,Image,Transcription}` and `CatalogSlot`; `llm/byok/*` supports bring-your-own-key; `QuotaPolicy` distinguishes system/internal/metered.
- **AI-Studio ✅:** `app/runtime/engine_manager.py` (751 lines) manages `managed_comfyui`, `managed_webui`, `fal_ai`, `siliconflow`, and custom providers; `app/core/provider_broker.py::ProviderBroker` renders templates and maps responses; `app/core/llm_client.py` is an **OpenAI-compatible** client (embedded llama.cpp and cloud providers).
- **BerryAI ✅:** `packages/llm/llm` provides a provider-neutral streaming service with `llm-deepseek` and `llm-pi-ai` adapters; `llm-retry` handles retries.
- Others ❌.

#### 11) Local model execution

- **AI-Studio ✅:** `app/runtime/llama_server/llama_supervisor.py` manages embedded llama.cpp; `runtime/supervisor.py::ComfySupervisor` manages ComfyUI; `engine_manager` distinguishes managed/external engines and guarantees zero process ownership for external ones.
- **Omera ✅:** in-process ONNX Runtime inference (CLIP, WD14); no separate service.
- **tcm ✅:** in-process `sentence-transformers` (PyTorch).
- **OmniGraph 🟡:** calls through `llm_runtime` / `llm_adapter`, but server-side; no Ollama or vLLM adapter found.
- **BerryAI / MediaArchiving ❌.**

#### 12) Background task management

- **AI-Studio ✅:** `app/core/task_registry.py::TaskLifecycleRegistry` (cancel events, update/install locks), `app/core/workers.py`, `app/core/task_control.py`; task state persisted to SQLite `tasks`/`task_events` through `task_store.py`. Limitation: in-process asyncio scheduling, no cross-process queue.
- **OmniGraph ✅:** embedding worker (`embedding/worker.rs`) with leases/retries/GC; server-side BullMQ + Redis (`bullmq`, `ioredis` in `packages/backend/server/package.json`).
- **Omera 🟡:** `spawn_blocking`, threads, and cancellation flags (`clip_cancel`, `tagger_cancel` in `AppState`), plus `backup_scheduler.rs`; no general job queue or retry semantics.
- **BerryAI ✅:** `packages/jobs` (registry) + `jobs-local` (process-local storage, pump) + `tool-jobs` (model-facing read/wait/cancel).
- **MediaArchiving / tcm ❌.**

#### 13) Runtime process management

- **AI-Studio ✅:** `launcher/src/backend.rs` spawns/waits/shuts down the backend; `desktop-runtime/src/lib.rs::{spawn_backend, wait_for_backend_ready, shutdown_backend}`; `supervisor.rs::ComfySupervisor` uses PID files, **process identity verification** (`_verify_process_identity`), and owned-executable checks; Windows uses **Job Objects** (`Win32_System_JobObjects` in `desktop-runtime/Cargo.toml`) so children are reclaimed when the parent exits.
- **BerryAI ✅:** `packages/subprocess`, `apps/desktop/backend-controller.ts`.
- Others ❌ (Omera only invokes system `open`/`explorer` to open files/folders; it does not supervise dependency processes).

#### 14) Authentication and authorization

- **OmniGraph ✅:** AFFiNE auth and permissions — `packages/backend/server/src/core/auth/`, `core/permission/{policy,service,permission-map,resource}.ts`; retrieval results are filtered through `doc.readable(...)` with `Doc.Read` (`retrieval/document.ts::readable`).
- **AI-Studio 🟡:** no user model; `app/core/session.py` implements a **per-launch ephemeral token**, an origin allowlist, and sensitive-prefix checks (protection against local browsers/other processes), not user authentication.
- Others ❌.

#### 15) Multi-user data isolation

- **OmniGraph ✅:** `workspace_id` across embedding tables (`embedding_workspace_states`, `embedding_indexes`, `embedding_sources`, `embedding_projections`, `embedding_chunks`) and retrieval ACLs; the server has workspace membership/permissions.
- **Omera ❌:** `crates/omera-domain/src/collaboration.rs` defines change-log and OCC structures, and `engine.rs` defines `DatabaseDialect{SQLite,MySql,Postgres}`, but there is **no actual multi-user backend** (`db.rs:3659`'s `dialect()` always returns Sqlite).
- Others ❌.

#### 16) Desktop–server communication

- **AI-Studio ✅:** local HTTP (FastAPI) + SSE (`app/api/creative.py`, `text/event-stream`) + WebSocket (`app/main.py::websocket_run_workflow`); the Rust launcher handles port probing (`launcher/src/port.rs`), health checks, and token delivery (`desktop-runtime` reads `session-token`).
- **OmniGraph 🟡:** server GraphQL + socket.io; Electron calls nbstore over IPC (`packages/frontend/apps/electron/src/helper/nbstore/`); the Tauri prototype has only seven commands.
- **Omera ❌:** single process; 169 Tauri commands access `AppState` directly; no separate service.
- **BerryAI ✅:** Electron + `packages/host/webserver` + `apps/desktop/backend-controller.ts`.
- **MediaArchiving / tcm ❌.**

### 3.3 Matrix conclusions

1. **OmniGraph is the only repository with full retrieval coverage**, but every implementation sits in an EE directory and depends on AGPL/unlicensed crates. Its value is as a **design reference**, not a code source.
2. **Omera is the most complete on the "file enters the system" segment** (scan/incremental/fingerprint/watch/metadata/ONNX), but has no text understanding or retrieval.
3. **AI-Studio is the most complete on "process and local-service governance"**, and its license is clean — the only source of directly reusable code.
4. **MediaArchiving's dedup strategy** (hash only size collisions) and **resumable scan** are worth adopting in Indexa's ingest layer.
5. **No repository combines document parsing + embeddings + hybrid retrieval + multi-tenancy**; Indexa's retrieval core must be self-built.

---

## 4. Reusable Module Assessment

Scoring: coupling = dependence on the original application (lower is better); portability = can it be extracted independently (higher is better); compatibility = fit with Indexa's target architecture (Tauri 2 / Vue 3 / Python / FastAPI / Qdrant).

| # | Module | Source | Functionality | Coupling | Portability | Quality | Compatibility | Migration cost | Recommendation |
|---|---|---|---|---|---|---|---|---|---|
| 1 | `desktop-runtime` + `launcher` | AI-Studio | Backend spawn/health/graceful shutdown/Job Objects/single instance/port probing | Low | **High** | High (tested) | **High** | **Low** | **Reuse** |
| 2 | `core/session.py` local token and origin checks | AI-Studio | Local service access control | Low | High | Medium-high | **High** | **Low** | **Reuse/adapt** |
| 3 | `runtime/supervisor.py` supervision pattern | AI-Studio | PID ownership, identity verification, logs, status | Medium (path/engine conventions) | Medium | Medium-high | High | Medium | Reference + partial reuse |
| 4 | `core/task_registry.py` + `task_store` | AI-Studio | Task lifecycle, cancellation, persisted events | Medium | Medium | Medium | Medium | Medium | Reference (Indexa needs a pluggable queue) |
| 5 | `provider_broker.py` + `llm_client.py` | AI-Studio | OpenAI-compatible calls, templated custom providers | Medium (image-domain schemas) | Medium | Medium | Medium | Medium | Reference |
| 6 | `omera-scan` scanner | Omera | Recursive scan, incremental, container detection, stats | Medium (depends on omera-domain ImageFile) | Medium | **High** | Medium (Rust vs Python core) | Medium-high | Reference / rewrite in Python |
| 7 | `omera-storage` migrations and repositories | Omera | Append-only migrations, transactions, pagination, indexes | Medium (Omera domain model) | Medium | High | Medium | Medium-high | Reference |
| 8 | `watcher.rs` change journal | Omera | notify + 750 ms quiet period + persisted change log + retries | Medium | Medium | High | Medium | Medium-high | Reference |
| 9 | `omera-clip` / `omera-tagger` | Omera | ONNX loading, preprocessing, tokenizer, HF downloads | Low (only domain types) | High (as a standalone crate) | High | Medium (Indexa needs text embeddings, not CLIP) | Medium | Reference (reusable if Rust-side inference is kept) |
| 10 | `probe.rs` magic-byte detection | MediaArchiving | 32-byte signature detection, extension mismatch | Low | High | Medium-high | High | Low-medium | **Reuse algorithm** (rewrite) |
| 11 | `scan.rs` size-collision + BLAKE3 | MediaArchiving | Hash only same-size candidates; resumable batched writes | Low | High | Medium-high | High | Low-medium | **Reuse algorithm** |
| 12 | `retrieval/document.ts` hybrid fusion | OmniGraph | RRF, ACL, degraded mode, per-document cap | High (NestJS/Prisma/pgvector) | Low | High | Low (TS/server) | High | **Reference only (no copying)** |
| 13 | `embedding/*` index generations and leases | OmniGraph | Index versioning, projection state machine, GC | High | Low | High | Low | High | Reference only |
| 14 | `llm/route` capability routing | OmniGraph | Route models by operation, BYOK, quotas | High | Low | Medium-high | Medium (concept only) | High | Reference only |
| 15 | AFFiNE auth/permissions | OmniGraph | Users, workspaces, RBAC | Very high | Low | High | Low (EE) | — | **Avoid** |
| 16 | Provider-neutral LLM service | BerryAI | Unified call vocabulary, adapters, retries | High (Cordis plugin system) | Low | High (upstream) | Low (Node) | High | Reference only |
| 17 | Retrieval metrics | tcm | Recall@k, nDCG@k, MRR | None | High | Medium | High | **Low** | **Reuse algorithm** (rewrite) |

### 4.1 Code that should be reused (license-clean)

**A. AI-Studio `desktop-runtime` + `launcher` (Apache-2.0)**

- Source files: `desktop-runtime/src/{lib.rs,setup_process.rs,setup_progress.rs,environments.rs,bootstrap.rs}`, `launcher/src/{main.rs,backend.rs,port.rs,single_instance.rs,update.rs}`
- Dependencies: `ureq`, `serde_json`, `sha2`, `fs2`, Windows `JobObjects`
- Adaptation: generalize `berry-runtime`'s "start the Berry backend" into "start the Indexa Core sidecar"; change the health contract to Indexa's `/health`; change the token filename/path to Indexa conventions; remove environment installation/update logic (not needed for Indexa v1)
- Target: `apps/desktop/src-tauri/crates/runtime`
- Complexity: **Low** (~700 lines of portable code: 420 in `desktop-runtime/src/lib.rs` plus 265 in `launcher`)

**B. AI-Studio `backend/app/core/session.py` local access control (Apache-2.0)**

- Content: per-launch random token written to the app data directory; origin allowlist; mandatory check on non-GET requests under sensitive prefixes
- Dependencies: FastAPI/Starlette request objects
- Adaptation: replace `SENSITIVE_PREFIXES` with Indexa routes; set explicit Windows ACLs on the token file; replace with real user authentication for the Server Edition
- Target: `services/core/src/indexa/security/local_session.py`
- Complexity: **Low**

### 4.2 Designs to "reference, then rewrite" (no code copying)

**C. Omera scanning/watching/storage patterns**

- Evidence: `crates/omera-scan/src/scanner.rs` (incremental + stats), `src-tauri/src/watcher.rs` (quiet period, persisted change log, batch 512, storm limit 1024), `crates/omera-storage/src/migrations.rs` (append-only migrations, `PRAGMA user_version`)
- Why not reuse: business logic is in Rust, while Indexa's ingest must share transactions and job state with Python parsing/chunking/embedding; direct reuse creates a cross-language transaction boundary between "Rust scans" and "Python indexes"
- Approach: implement the same semantics in Python; if scanning later becomes a bottleneck, move it into a Rust sidecar without changing the interface

**D. MediaArchiving probing and deduplication**

- Evidence: `probe.rs::sniff`, `scan.rs::hash_size_collisions`, `inventory.rs::size_collisions`
- Approach: Indexa ingest groups by size first and computes BLAKE3/SHA-256 only for collision groups; magic-byte probing takes precedence over extensions

**E. OmniGraph retrieval design (strict clean-room)**

- Evidence: `retrieval/document.ts` (RRF k=60, `channels`, at most three hits per document, `degradedReason`), `embedding/store.rs` (projection state machine, leases, generations), `rerank.ts` (fallback on failure)
- Approach: reimplement the same semantics in Python; **do not copy files, function names, or comments**; record design provenance and an independent-implementation statement in `docs/adr/`

### 4.3 Modules to avoid

| Module | Reason |
|---|---|
| OmniGraph `packages/backend/server/**` | EE License: prohibits production use without a subscription and redistribution |
| OmniGraph `memory-indexer` / `llm_adapter` / `safefetch` | AGPL-3.0 / no license |
| OmniGraph Tauri prototype | 351-line skeleton; cannot carry a product |
| BerryAI (all) | Domain mismatch + Node/Electron runtime conflict |
| tcm (all) | No license; research scripts |
| Omera `commands.rs` | 5,378-line monolith with 169 commands; reuse would import its coupling |
| Omera `cloud_sync` / `cloud_backup` | Irrelevant to Indexa v1; introduces S3/WebDAV complexity |

---

## 5. Architecture Gap Analysis

### 5.1 Existing capabilities / needs refactoring / needs building from scratch

| Capability area | Current state | Indexa conclusion |
|---|---|---|
| Tauri 2 desktop shell | Omera (production), AI-Studio (production) | **Borrow structure, not UI**; Indexa uses Vue 3, and Omera is the only Vue reference |
| Local service hosting | AI-Studio (Job Objects/health/shutdown/token) | **Directly reusable** (see 4.1) |
| File scan/incremental/watch | Omera, MediaArchiving | **Rewrite in Python**, same semantics |
| Fingerprint/dedup | Omera (SHA-256), MediaArchiving (BLAKE3 + size collisions) | **Rewrite**, adopt the size-collision strategy |
| Document parsing | No general implementation (OmniGraph depends on an external crate) | **From scratch**: PDF/MD/TXT/DOCX/HTML; OCR later |
| Chunking | Only OmniGraph's `doc_extractor` (unusable) | **From scratch**: token-aware chunking with offsets |
| Embedding generation | Omera (CLIP/ONNX), tcm (bge-small) | **From scratch**: BGE-M3 (dense + sparse), ONNX Runtime |
| Vector storage | OmniGraph (pgvector), Omera (BLOB) | **From scratch**: Qdrant; embedded locally / server mode |
| Full-text search | OmniGraph (AGPL), tcm (in-memory BM25) | **From scratch**: Qdrant sparse or SQLite FTS5 (choose one, see 5.4) |
| Hybrid retrieval | OmniGraph (EE) | **Implement RRF from scratch** |
| Reranking | OmniGraph (EE) | **From scratch**: BGE-Reranker-v2-M3 ONNX |
| Model routing | AI-Studio, BerryAI, OmniGraph | **Build a unified Provider interface**, borrowing the "route by operation" concept |
| Local model execution | AI-Studio (llama.cpp), Omera (ORT) | **Borrow**; Indexa v1 uses Ollama + ONNX embeddings |
| Background jobs | AI-Studio (in-memory), OmniGraph (BullMQ) | **From scratch**: pluggable job queue (local asyncio / server Redis) |
| Process management | AI-Studio | **Reuse** |
| Authentication/authorization | OmniGraph only (EE) | **From scratch** (Server Edition phase), but design the data model now |
| Multi-tenant isolation | OmniGraph only (EE) | **From scratch**, `workspace_id` from the first table |
| Desktop–server communication | AI-Studio | **Borrow**: localhost + ephemeral token + SSE/WS |

### 5.2 Architectural conflicts

1. **Stack conflict:** OmniGraph (React 19 / Electron / NestJS / Postgres) has almost no intersection with Indexa (Vue 3 / Tauri / Python / SQLite). Reusing its code means migrating the entire stack to the AFFiNE family, contradicting Indexa's goals.
2. **Language-boundary conflict:** Omera's business logic is Rust, while Indexa's retrieval ecosystem is Python. Reusing Omera's Rust business layer would force rebuilding the LlamaIndex/BGE ecosystem in Rust or maintaining a dual Rust/Python core.
3. **License conflict:** OmniGraph's EE and AGPL dependencies directly conflict with "a commercial desktop product + a self-hosted Server Edition".
4. **Domain-coupling conflict:** AI-Studio's core modules (`creative_runner`, `workflow_service`, `engine_manager`) are bound to ComfyUI concepts; BerryAI is bound to agent sessions/tool loops. Neither can be transplanted wholesale.
5. **Runtime-model conflict:** BerryAI requires a Node ≥24 host; adding Node next to Indexa's Python sidecar would significantly increase installer and startup complexity.

### 5.3 Can one business logic support both desktop and server?

**Conclusion: none of the existing repositories provides this directly, but AI-Studio proves the pattern is feasible; Indexa must implement it itself.**

| Repository | Desktop | Server | Single business logic? |
|---|---|---|---|
| OmniGraph | Electron + local nbstore | NestJS + Postgres | **No** (two stores/two implementations) |
| Omera | Rust + SQLite | None | Not applicable (no server) |
| AI-Studio | Python backend hosted by the launcher | Same FastAPI in Docker | **Yes** (the only positive example) |
| MediaArchiving | CLI | None | Not applicable |
| BerryAI | Electron + Node host | Can run on the web | Yes, but Node ecosystem |
| tcm | Scripts | None | Not applicable |

**Recommended decision: a single Python core service.**

- Desktop: Tauri 2 shell + Vue 3 UI + an `indexa-core` (FastAPI) sidecar supervised by the Rust shell, bound to `127.0.0.1` with an ephemeral token.
- Server: the same `indexa-core` image in Docker, behind a reverse proxy and authentication.
- Differences live only in the assembly layer (configuration, storage drivers, auth middleware), not in business logic.
- The data model carries `workspace_id` from day one (desktop defaults to a local workspace), avoiding a full-table migration for the Server Edition.

**Cost and risk:** Python sidecar packaging size, startup latency, antivirus false positives, signing, and auto-update are the main desktop risks (risk R3). Mitigation: **use ONNX Runtime only, do not introduce PyTorch**; produce a single-directory sidecar with PyInstaller/Nuitka and sign it as part of the installer.

### 5.4 Key storage and retrieval trade-offs

1. **SQLite is the single source of truth; Qdrant is a rebuildable index.**
   - Documents, chunks, jobs, settings, and workspace metadata all live in SQLite.
   - Qdrant stores only vectors and minimal filter fields and can be rebuilt by `embedding_model_fingerprint`.
   - This prevents Qdrant from becoming an unrecoverable system of record.
2. **Full-text search placement must be decided early:**
   - Option A: Qdrant sparse vectors (BGE-M3 sparse output), co-located with dense vectors, naturally supporting hybrid search.
   - Option B: SQLite FTS5 (or a Tantivy sidecar) for BM25, then fuse with dense retrieval.
   - Recommended: **A by default** (consistent with the target stack, one fewer engine), **B as an offline/low-resource fallback**. Do not maintain both.
3. **Vector store deployment:** use Qdrant's local mode or a lightweight sidecar for the first desktop release; Qdrant server for the server edition. Isolate it behind a `VectorStore` port so business code never depends on qdrant-client details.

### 5.5 Technical debt lessons from the existing repositories

| Debt | Evidence | Warning for Indexa |
|---|---|---|
| Monolithic entry point | AI-Studio `backend/app/main.py`, 1,364 lines / 88 endpoints | Split routers from the start |
| God module | Omera `src-tauri/src/commands.rs`, 5,378 lines / 169 commands | Split Tauri commands by domain; keep the shell thin |
| False portability abstraction | Omera `DatabaseDialect` has only a SQLite implementation | Either implement both backends or do not introduce the enum |
| Frozen upstream | OmniGraph 13 commits, AFFiNE snapshot | Do not fork large upstreams; borrow designs only |
| License mixing | OmniGraph EE+AGPL; MediaArchiving declaration/file mismatch | Add a dependency license gate in CI |
| No evaluation baseline | All except tcm lack retrieval-quality metrics | Establish Recall@k / nDCG baselines in M1 |

### 5.6 Missing key abstractions (Indexa must build)

1. `Document` / `Chunk` / `Provenance`: a unified document model with source path, revision, offsets, and parser version.
2. `VectorStore` port: `upsert/delete/search/filter_by_workspace`, with local and server implementations.
3. `EmbeddingModel` / `Reranker` interfaces: `model_id`, dimensions, normalization, and a **fingerprint** (for index versioning).
4. `JobQueue` port: local asyncio implementation; server Redis/Celery implementation.
5. `MetadataRepository`: SQLite and PostgreSQL implementations behind one interface.
6. `ProviderRegistry`: capabilities and health checks for LLM/embedding/rerank.
7. `WorkspaceScope`: tenant context threaded through every query and write (desktop defaults to a single tenant).

---

## 6. Recommended Migration Strategy

### 6.1 Principles

1. **Create a new repository; do not fork any existing repository.**
2. **Code reuse is limited to Apache-2.0 infrastructure modules** (AI-Studio), with copyright notices and NOTICE preserved.
3. **Design borrowing always means a clean-room rewrite**, with provenance recorded in an ADR.
4. **Do not copy** EE/AGPL/unlicensed code; do not copy domain-coupled modules.
5. Migrate by **capability**, not by repository.

### 6.2 Phased plan

#### Phase 0: Repository and compliance baseline (1 week)

- Create the `indexa` repository (this directory) and initialize the monorepo skeleton.
- Add dependency license gates: Rust `cargo-deny`, Python `pip-licenses`, Node `license-checker`; block AGPL/SSPL/unlicensed dependencies from the runtime.
- Write `docs/adr/0001-architecture.md` recording the "single Python core + Tauri shell" decision and alternatives.
- Produce a `THIRD_PARTY_NOTICES` generation script.

#### Phase 1: Desktop runtime skeleton (2 weeks)

| Item | Content |
|---|---|
| Source | AI-Studio `desktop-runtime`, `launcher` |
| Files | `desktop-runtime/src/lib.rs`, `launcher/src/{backend,port,single_instance}.rs` |
| Dependencies | `ureq`, `serde_json`, `sha2`, `fs2`, `windows-sys` (JobObjects) |
| Changes | Generalize backend executable/arguments; health contract becomes `/health`; token path becomes an Indexa convention; remove installer/update logic |
| Target | `apps/desktop/src-tauri/crates/runtime` |
| Complexity | Low |

Also implement `local_session.py` (adapted from AI-Studio `session.py`) under `services/core/src/indexa/security/`.

**Acceptance:** Tauri starts → launches the Python sidecar → token handshake → health check → no orphan processes after the window closes (Windows Job Object works).

#### Phase 2: Ingest vertical slice (3–4 weeks)

| Item | Content |
|---|---|
| Reference | Omera `scanner.rs`, `watcher.rs`, `migrations.rs`; MediaArchiving `probe.rs`, `scan.rs` |
| Implementation | Python: directory scan, `(size, mtime)` increments, BLAKE3/SHA-256 (size-collision strategy), magic-byte probing, change log, resumable batches |
| Target | `services/core/src/indexa/ingest/` |
| Complexity | Medium |

**Acceptance:** first and second scan of 10k files; deletions/renames/content changes reflected correctly; interrupted scans resume; duplicates identified.

#### Phase 3: Parsing and chunking (3 weeks)

- From scratch: PDF (pypdf/pdfplumber), Markdown/TXT, DOCX (python-docx), HTML; unified `Document`/`Chunk`/`Provenance`.
- Chunking: token-aware (tiktoken), preserving page/offset; parser version stored in metadata.
- Target: `services/core/src/indexa/ingest/parsers/`, `chunking/`.
- Complexity: medium-high.

#### Phase 4: Retrieval core (4–5 weeks)

| Item | Content |
|---|---|
| Reference | OmniGraph `retrieval/document.ts` (RRF/ACL/degradation), `embedding/store.rs` (index generations), `rerank.ts` (fallback); tcm `metrics.py` |
| Implementation | BGE-M3 (ONNX, dense + sparse) → Qdrant; RRF fusion; BGE-Reranker-v2-M3 (ONNX, optional toggle); `VectorStore`/`EmbeddingModel`/`Reranker` ports |
| Target | `services/core/src/indexa/retrieval/` |
| Complexity | **High** |

**Acceptance:** Recall@10 / nDCG@10 baseline on a 50–100 query internal set; index rebuild is reproducible; model fingerprint changes trigger a full rebuild.

#### Phase 5: Providers and local models (2–3 weeks)

- `ProviderRegistry`: Ollama (local), vLLM/OpenAI-compatible, cloud APIs; separate registrations for embedding/rerank/chat.
- Reference AI-Studio `llm_client.py` for OpenAI-compatible handling; do not copy its image-domain schemas.
- Target: `services/core/src/indexa/providers/`.
- Complexity: medium.

#### Phase 6: Server Edition (later)

- Reuse the same `services/core` image; add a PostgreSQL repository implementation, auth middleware, workspace management, and Qdrant server mode.
- Switch only in the assembly layer; do not change business logic.
- Complexity: high (reduced by the Phase 0 `workspace_id` and port abstractions).

### 6.3 Module-level migration list

| Module | Source | Source path | Dependencies | Changes | Target | Complexity |
|---|---|---|---|---|---|---|
| Process lifecycle | AI-Studio | `desktop-runtime/src/*.rs`, `launcher/src/{backend,port,single_instance}.rs` | ureq, serde_json, sha2, fs2, windows-sys | Generalize backend/health contract/paths | `apps/desktop/src-tauri/crates/runtime` | Low |
| Local access control | AI-Studio | `backend/app/core/session.py` | FastAPI/Starlette | Route prefixes, token storage, Windows ACLs | `services/core/src/indexa/security/` | Low |
| Supervision pattern | AI-Studio | `backend/app/runtime/supervisor.py` | psutil/subprocess | Remove ComfyUI specifics | Reference | Medium |
| Task registry | AI-Studio | `backend/app/core/task_registry.py`, `storage/task_store.py` | aiosqlite | Convert to a JobQueue port | Reference | Medium |
| Provider calls | AI-Studio | `backend/app/core/llm_client.py`, `provider_broker.py` | httpx | Remove image schemas | Reference | Medium |
| Scan semantics | Omera | `crates/omera-scan/src/scanner.rs` | walkdir, rusqlite | Rewrite in Python | `services/core/src/indexa/ingest/` | Medium |
| Watch journal | Omera | `src-tauri/src/watcher.rs` | notify | Rewrite; persist to SQLite | `ingest/watcher.py` | Medium-high |
| SQLite migrations | Omera | `crates/omera-storage/src/migrations.rs` | rusqlite | Use Alembic or a custom runner | `storage/sqlite/` | Medium |
| ONNX inference | Omera | `crates/omera-clip/src/{model,preprocess,tokenizer}.rs` | ort, tokenizers | Reference; Indexa uses Python onnxruntime | Reference | Medium |
| Magic-byte probing | MediaArchiving | `probe.rs::sniff` | None | Rewrite in Python | `ingest/probe.py` | Low |
| Dedup strategy | MediaArchiving | `scan.rs::hash_size_collisions` | blake3 | Rewrite; SQL grouping | `ingest/dedup.py` | Low-medium |
| Hybrid retrieval | OmniGraph | `retrieval/document.ts` | — | **No copying**; clean-room | `retrieval/hybrid.py` | High |
| Index generations | OmniGraph | `embedding/store.rs`, `embedding.sql` | — | No copying; rewrite the state machine | `retrieval/index_version.py` | Medium-high |
| Retrieval metrics | tcm | `metrics.py` | None | Rewrite (simple algorithms) | `tests/eval/metrics.py` | Low |

### 6.4 Whole-repository paths explicitly rejected

- ❌ Rebuilding Indexa on top of OmniGraph: stack, license, and domain all mismatch, and its Tauri side is only a prototype.
- ❌ Moving Omera's Rust business layer into Indexa: it would force the retrieval core into Rust and break the Python ecosystem.
- ❌ Adopting BerryAI's plugin framework: stacking a Node runtime on Tauri + a Python sidecar makes installer size and startup complexity unacceptable.
- ❌ Building desktop first and rewriting the server later: this is exactly OmniGraph's dual-implementation trap.

---

## 7. Proposed Indexa Monorepo Structure

Principle: **one service, one business logic, a thin desktop shell, no microservices, no premature abstraction.**

```text
indexa/
├── apps/
│   ├── desktop/                        # Tauri 2 + Vue 3 desktop app
│   │   ├── src/                        # Vue 3 UI (library, search, reading, settings)
│   │   ├── src-tauri/
│   │   │   ├── src/                    # window, commands, updates, tray
│   │   │   └── crates/runtime/         # reused AI-Studio process lifecycle
│   │   └── package.json
│   └── web/                            # optional future web client (shared packages/ui)
│
├── services/
│   └── core/                           # the only business logic (FastAPI)
│       ├── src/indexa/
│       │   ├── api/                    # routes: library/search/chat/settings/health
│       │   ├── domain/                 # Document/Chunk/Provenance/Workspace entities
│       │   ├── ports/                  # VectorStore/MetadataRepository/JobQueue/Provider protocols
│       │   ├── storage/
│       │   │   ├── sqlite/             # local repositories + migrations
│       │   │   └── postgres/           # Server Edition (later)
│       │   ├── ingest/                 # scan/probe/parse/chunk/fingerprint/watcher
│       │   ├── retrieval/              # embed/index/hybrid/rerank/versioning
│       │   ├── providers/              # ollama/vllm/openai-compatible/onnx
│       │   ├── jobs/                   # local asyncio queue + worker
│       │   └── security/               # local token/origin; future auth
│       ├── tests/
│       │   ├── unit/
│       │   ├── integration/
│       │   └── eval/                   # retrieval quality baselines (Recall/nDCG/MRR)
│       └── pyproject.toml
│
├── packages/
│   ├── ui/                             # shared Vue components and design tokens
│   ├── contracts/                      # OpenAPI spec + generated TS client
│   └── config/                         # shared tsconfig/eslint/prettier
│
├── deploy/
│   ├── desktop/                        # sidecar packaging (PyInstaller), installers, signing
│   └── server/                         # Dockerfile, compose, reverse-proxy examples
│
├── docs/
│   ├── adr/                            # architecture decision records (including design provenance)
│   ├── architecture.md
│   └── licenses/                       # third-party notices and license policy
│
├── scripts/                            # dev scripts (client generation, license checks)
├── Makefile                            # or justfile: dev/test/build/package
└── README.md
```

### 7.1 Notes and anti-patterns

**Keep:**
- `services/core` is the only business logic; desktop and server share it.
- `apps/desktop/src-tauri` stays thin: window, process, updates, OS integration only.
- `ports/` defines only cross-boundary interfaces (storage, vectors, queue, models); no premature domain abstraction layers.

**Do not:**
- ❌ Split `services/ingest` or `services/retrieval` into microservices.
- ❌ Create a cross-language `packages/domain` DTO layer; express contracts with OpenAPI.
- ❌ Create a large `crates/` home; Rust stays in `apps/desktop/src-tauri/crates/runtime` (plus a future `crates/scanner` only if performance demands it).
- ❌ Introduce a message-queue middleware now; `jobs/` starts as an in-process implementation.

### 7.2 Contracts to freeze early

1. `GET /health` → `{status, version, capabilities}`
2. `POST /v1/library/roots`, `POST /v1/library/scan` (async job), `GET /v1/jobs/{id}`
3. `POST /v1/search` → `{hits:[{chunk_id, doc_id, title, excerpt, score, channels, locator}], mode, degraded_reason}`
4. `POST /v1/chat` (SSE stream with citations)
5. `GET /v1/index/status` → `{state, model_fingerprint, indexed, pending, failed}`

---

## 8. Risk Register (Top 10)

Severity and likelihood are rated high/medium/low; sorted by severity × likelihood.

| # | Risk | Type | Severity | Likelihood | Impact | Mitigation |
|---|---|---|---|---|---|---|
| R1 | **OmniGraph license contamination**: EE directories + AGPL `memory-indexer`/`llm_adapter` + unlicensed `safefetch` | Legal/licensing | **Critical** | **High** | Product cannot be commercialized or must be open-sourced; due diligence fails | No code copying; CI license gate; ADR records clean-room provenance; design reading only |
| R2 | **Desktop/server dual-implementation drift** | Architecture | High | High | Maintenance cost doubles; features diverge | Single Python core; desktop only hosts it; `workspace_id` upfront; port abstractions |
| R3 | **Python sidecar packaging/distribution**: size, startup, AV false positives, signing/updates | Engineering | High | Medium-high | Poor desktop UX; high install failure rate | ONNX only (no PyTorch); PyInstaller single directory; sign and notarize; warm-up and health checks |
| R4 | **Insufficient document parsing coverage** (PDF layout, scans, Office variants) | Product | Medium-high | High | Imports fail; core value damaged | Build a parsing gold set; phase format support; OCR later behind an interface; failures visible and retryable |
| R5 | **No retrieval-quality baseline; tuning by intuition** | Product/engineering | Medium-high | High | Cannot tell whether iterations help | Establish a 50–100 query evaluation set with Recall@10/nDCG@10/MRR at M1; run in CI |
| R6 | **Local Qdrant complexity** (embedded limitations, concurrency/process management) | Engineering | Medium-high | Medium-high | Complex installers; difficult crash recovery | `VectorStore` port isolation; MVP uses local mode or a sidecar; keep a SQLite FTS5 + brute-force fallback |
| R7 | **No auth/multi-tenant model; rework at Server Edition** | Architecture/security | High | Medium | Data exposure; expensive migration | `workspace_id` on every table; unified API boundary scope; auth middleware reserved |
| R8 | **Domain coupling of reused code** (Omera/AI-Studio) | Maintenance | Medium | High | Hard to follow upstream; hidden regressions | Reuse infrastructure only; isolate with adapters; keep NOTICE; cover with own tests |
| R9 | **Model weight licensing/distribution** (BGE-M3, BGE-Reranker, ONNX builds) | Legal/licensing | Medium | Medium | Redistribution restrictions; enterprise compliance issues | Verify each weight license during selection; record source and hash; offer user-initiated downloads |
| R10 | **Underestimating existing repository maturity** (OmniGraph 13 commits, MediaArchiving 6, tcm 1) | Decision-making | Medium | Medium-high | Reuse turns out unmaintainable | Judge by commits/tests/CI/issue activity; maturity is annotated in this report |

Additional observations (watch, not top 10):
- AI-Studio's monolithic `main.py` and Omera's `commands.rs` are hidden debt that comes with reuse.
- MediaArchiving's `Cargo.toml` declares MIT/Apache-2.0 but has no LICENSE file; add one before reuse.
- tcm has no license; copying its code is not permitted.

---

## 9. Recommended First Milestone (M1)

### 9.1 Goal

**Deliver the smallest end-to-end slice: "import a folder → parse and chunk → hybrid retrieval → cited answer"**, validating the architecture rather than accumulating features.

Suggested duration: **6–8 weeks** (1–2 full-time engineers).

### 9.2 In scope

1. **Desktop shell and sidecar**
   - Tauri 2 + Vue 3 shell.
   - Rust side reuses AI-Studio `desktop-runtime` semantics: spawn / health / shutdown / single instance / Job Objects.
   - Python sidecar binds `127.0.0.1` on a random port with a per-launch token; the frontend calls through the token.
2. **Import and indexing**
   - Select a folder → scan → `(size, mtime)` increments → BLAKE3 dedup after size collisions.
   - Formats: `.md`, `.txt`, `.pdf` (text-based), `.docx`.
   - Chunking: token-aware, preserving page/offset.
3. **Retrieval**
   - BGE-M3 (ONNX) dense + sparse → Qdrant (local mode).
   - RRF hybrid fusion; reranking toggle (off by default; BGE-Reranker-v2-M3 ONNX when enabled).
   - Return `mode` and `degraded_reason`.
4. **UI**
   - Library view (files, index progress, failure reasons).
   - Search view (results, highlighted snippets, source navigation).
   - Q&A view (streaming, per-item citations).
5. **Observability and quality**
   - `/health`, `/v1/index/status`, structured logs.
   - Recall@10 / nDCG@10 baseline on 50 internal queries.

### 9.3 Out of scope

- Multi-user, permissions, Server Edition.
- OCR, image/audio/video understanding.
- Cloud sync, WebDAV/S3.
- Plugin system, MCP, agent tool loops.
- Mobile.

### 9.4 Acceptance criteria (measurable)

| Item | Criterion |
|---|---|
| Process lifecycle | Sidecar exits within 5 s of window close; no leftovers in Task Manager; a second launch focuses the existing window |
| Incremental scan | Second scan of 10k files ≤10% of the first; adds/deletes/renames/content changes all correct |
| Dedup | Same size + different content is not a false positive; same content at different paths is detected |
| Parsing | 20 samples per format, ≥95% success; failure reasons visible |
| Retrieval | Recall@10 ≥0.75 on 50 queries (baseline set by the team); P95 latency ≤800 ms (local, 100k chunks) |
| Citations | Every answer has at least one clickable citation to an original snippet |
| Recovery | Interrupted indexing resumes after restart; deleting Qdrant allows a full rebuild from SQLite |

### 9.5 Key decisions to settle before M1 starts

1. Full-text search placement: Qdrant sparse (recommended) or SQLite FTS5.
2. Embedding inference: ONNX Runtime (recommended) or Ollama-hosted BGE-M3.
3. Chunking strategy: fixed token + overlap, or structure-first (headings/paragraphs).
4. Qdrant form: embedded mode or a separate sidecar process.

---

## 10. Final Conclusion

### 10.1 Should Indexa be a new repository with selective migration?

**Yes. Indexa should be built as a new repository, with module-level, license-clean selective reuse only.**

Reasons (weighted):

1. **Stack mismatch:** no repository satisfies Tauri 2 + Vue 3 + Python/FastAPI + Qdrant/BGE-M3 simultaneously.
2. **License block:** OmniGraph is the only complete RAG implementation and is constrained by EE + AGPL; reuse would contaminate the product.
3. **Domain mismatch:** Omera is image asset management, AI-Studio is image generation, BerryAI is a coding agent, MediaArchiving is a media-archiving CLI, and tcm is a research script.
4. **Architecture trap:** basing Indexa on any existing repository binds it to that repository's storage model, process model, or UI framework, costing more than a rewrite.

### 10.2 Modules to reuse first (in order)

**First batch (direct code reuse, Apache-2.0, deliverable in 1–2 weeks)**

1. **AI-Studio `desktop-runtime` + `launcher`** — process lifecycle for hosting the Python sidecar (spawn/health/shutdown/single instance/Windows Job Objects).
2. **AI-Studio `backend/app/core/session.py`** — per-launch token + origin allowlist, adapted as Indexa's security middleware.

**Second batch (borrow the design and rewrite, 2–4 weeks)**

3. **Omera `omera-scan` + `watcher.rs` + `migrations.rs`** — incremental scanning, persisted change logs, append-only migrations.
4. **MediaArchiving `probe.rs` + `scan.rs`** — magic-byte probing and size-collision-then-hash dedup.
5. **Omera `omera-clip` / `omera-tagger`** — ONNX model loading, preprocessing, and HuggingFace download/mirror engineering (rewritten with Python onnxruntime).

**Third batch (design reference only; no copying)**

6. **OmniGraph `retrieval/document.ts`** — RRF fusion, ACL filtering, degraded mode, per-document caps.
7. **OmniGraph `embedding/store.rs` + `embedding.sql`** — index generations, projection state machine, leases, and GC.
8. **OmniGraph `rerank.ts`** — fallback behavior when reranking fails.
9. **tcm `metrics.py`** — Recall@k / nDCG@k / MRR evaluation conventions.

### 10.3 One sentence for decision-makers

> Indexa should not inherit any existing repository's codebase; it should inherit **AI-Studio's process governance**, **Omera's file-ingestion patterns**, and **MediaArchiving's dedup strategy**, while using **OmniGraph's retrieval design** as a foil — and rebuild the retrieval core in clean Python/Rust.

---

## Appendix A: Evidence Index (key files)

### OmniGraph

- `LICENSE` (MIT + EE split), `packages/backend/server/LICENSE` (AFFiNE EE full text)
- `deny.toml` (AGPL exceptions: `llm_adapter`, `memory-indexer`, `path-ext`)
- `packages/backend/server/src/plugins/copilot/retrieval/document.ts` (RRF, ACL, degradation)
- `packages/backend/server/src/plugins/copilot/embedding/{native.ts,rerank.ts}`
- `packages/backend/native/src/runtime/sql/embedding.sql` (pgvector 1024 dims, projection state machine)
- `packages/backend/native/src/runtime/backend_runtime/embedding/{store,worker,index}.rs`
- `packages/backend/native/src/search_index/mod.rs` (`memory-indexer`)
- `packages/backend/native/src/llm/route/catalog.rs` (routing capabilities)
- `packages/frontend/apps/tauri/src-tauri/src/{commands.rs,storage.rs}` (351-line prototype)
- `packages/backend/server/src/core/{auth,permission}/`

### Omera

- `crates/omera-scan/src/scanner.rs` (`Scanner::scan_folder`, `ScanStats`)
- `crates/omera-scan/src/pipeline.rs` (`compute_file_hash`, `files_have_identical_content`)
- `src-tauri/src/watcher.rs` (`LibraryWatcher`, 750 ms quiet period, batch 512)
- `crates/omera-storage/src/{migrations.rs,db.rs,engine.rs}`
- `crates/omera-storage/src/db.rs:2758` (`search_similar_files`, brute-force cosine)
- `crates/omera-clip/src/model.rs` (`ClipEngine`, ONNX)
- `crates/omera-tagger/src/{tagger.rs,tags.rs}`
- `src-tauri/src/lib.rs::AppState` (cancellation flags, worker state)

### AI-Studio

- `desktop-runtime/src/lib.rs::{spawn_backend,wait_for_backend_ready,shutdown_backend}`
- `launcher/src/{backend.rs,port.rs,single_instance.rs}`
- `backend/app/core/session.py` (token + origin allowlist)
- `backend/app/runtime/supervisor.py::ComfySupervisor` (PID identity verification)
- `backend/app/runtime/engine_manager.py` (engine connection management)
- `backend/app/core/{task_registry.py,provider_broker.py,llm_client.py,content_identity.py}`
- `backend/app/storage/db.py` (SQLite schema)
- `Dockerfile`, `docker-compose.yml`

### MediaArchiving

- `crates/mediaarchiving_core/src/probe.rs::sniff`
- `crates/mediaarchiving_core/src/scan.rs::{scan,hash_size_collisions}`
- `crates/mediaarchiving_core/src/inventory.rs` (SQLite schema, `size_collisions`)
- `crates/mediaarchiving_core/src/stage2.rs` ("interfaces only")

### BerryAI

- `README.md` (DeepSeek Harness)
- `packages/llm/llm/README.md` (provider-neutral service)
- `packages/jobs/README.md`
- `apps/desktop/package.json` (Electron)
- `THIRD_PARTY_NOTICES.md`

### tcm-retrieval-bench

- `benchmark/retrievers.py::{BM25,VectorRetriever}`
- `benchmark/metrics.py::{recall_at_k,ndcg_at_k,mrr}`
- `benchmark/build_corpus.py`
- `README.md` (phase status, corpus source)

## Appendix B: License Verification Table

| Object | Declaration | Actual conclusion | Reusability |
|---|---|---|---|
| OmniGraph root | MIT | Root MIT, but backend/native are EE | Non-EE parts only; not recommended in this report |
| OmniGraph backend | AFFiNE EE | Production requires a subscription; redistribution prohibited | ❌ |
| `memory-indexer` | No crates.io field; `deny.toml` treats it as AGPL-3.0-or-later | High risk | ❌ |
| `llm_adapter` | AGPL-3.0 (GitHub) | Strong copyleft | ❌ |
| `safefetch` | No license | All rights reserved by default | ❌ |
| `doc_extractor` / `affine_doc_loader` | No crates.io field; sourced from AFFiNE | Unclear | ❌ |
| Omera | Apache-2.0 | Clean | ✅ (preserve NOTICE) |
| AI-Studio | Apache-2.0 (GitHub NOASSERTION is a metadata issue) | Clean | ✅ (preserve NOTICE) |
| MediaArchiving | Cargo declares MIT OR Apache-2.0 | No LICENSE file in the repository | ⚠️ add the file before reuse |
| BerryAI | MIT | Clean, but contains special third parties (Claude Agent SDK / MPL-2.0) | ⚠️ unrelated to Indexa |
| tcm-retrieval-bench | None | All rights reserved | ❌ |

---

*This report is a static audit of GitHub HEAD as of 2026-11-29. The audited code was not run, and unpushed local changes are not covered.*
