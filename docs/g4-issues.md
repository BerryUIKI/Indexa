# G4 Vertical Slice — Issue Drafts

- **Status:** Opened 2026-12-19 as #14–#23
- **Date:** 2026-12-19
- **Gate:** G4 Vertical slice ([engineering process](../engineering-process.md) §3,
  tracking issue #9)
- **Scope contract:** [MVP scope](mvp-scope.md) §2 (MVP-0)
- **Related:** [experiment plan](eval/experiment-plan.md),
  [experiment issue drafts](eval/experiment-issues.md)

**Layout:** one section per issue, in the order it was opened. The heading is the
issue title, the labels are the labels it carries, and the fenced block is the
issue description. Every issue links to #9; none changes the G4 exit criteria in
[engineering process](../engineering-process.md) — they are the work those
criteria need.

## Dependency order

| Issue | Title | Labels | Depends on |
|---|---|---|---|
| [#14](https://github.com/BerryUIKI/Indexa/issues/14) | `[G4] Import: scan, file identity, content versions, and storage modes` | `enhancement` | — |
| [#15](https://github.com/BerryUIKI/Indexa/issues/15) | `[G4] Parsing: Markdown, TXT, and text PDF to immutable extractions` | `enhancement` | #14 |
| [#16](https://github.com/BerryUIKI/Indexa/issues/16) | `[G4] Indexing: chunk, embed, Qdrant outbox worker, and resumable jobs` | `enhancement` | #14, #15 |
| [#17](https://github.com/BerryUIKI/Indexa/issues/17) | `[G4] Retrieval: hybrid search and evidence anchors` | `enhancement` | #16 |
| [#18](https://github.com/BerryUIKI/Indexa/issues/18) | `[Decision] Choose the MVP-0 answer model boundary` | `decision`, `architecture` | any time before #19 |
| [#19](https://github.com/BerryUIKI/Indexa/issues/19) | `[G4] Answer and citation: single-turn answers, anchors, verification gate` | `enhancement` | #17, #18 |
| [#20](https://github.com/BerryUIKI/Indexa/issues/20) | `[G4] Desktop UI: Vue renderer and shell write commands` | `enhancement` | incremental, after #14–#19 |
| [#21](https://github.com/BerryUIKI/Indexa/issues/21) | `[Eval] Harness runner: produce run files from the product` | `quality` | retrieval part after #17, answers after #19 |
| [#22](https://github.com/BerryUIKI/Indexa/issues/22) | `[Eval] Complete corpus v1: private slice and gold v3 PDF annotations` | `quality` | gold after #15; private slice any time |
| [#23](https://github.com/BerryUIKI/Indexa/issues/23) | `[G4] Evidence: run 1 baseline, floors, agreement κ, and the G4 checklist` | `quality` | #14–#22 |

S4b (default embedding tier by Recall@10) needs 4 and 8 on the dev split; it is
tracked on #9, not a separate issue.

---

## Draft 1 — `[G4] Import: scan, file identity, content versions, and storage modes`

**Labels:** `enhancement`

```markdown
## Context

G3 left read-only repositories and GET-only routes. The identity-chain tables
exist (`sources`, `source_locations`, `documents`, `content_versions`,
`content_blobs` in `0001_schema_v1.sql`) but nothing writes to them; schema-v1
says write paths arrive with the ingestion service that owns their transaction
boundaries.

MVP-0 needs folder import, Managed and Linked storage modes, exact content-hash
dedup within one KB, manual rescan (no filesystem watcher), and retained versions
(ADR-004, ADR-005, MVP scope §2).

## Scope

- Ingestion service in the core that owns transaction boundaries; write methods on
  the scoped repositories. Every write carries the `Scope`; no unscoped path.
- Folder registration and recursive scan; manual rescan. No watcher in MVP-0.
- Identity per ADR-004: `Source` UUID; `SourceLocation` history with path, volume,
  and native file id (S2); rename/move detection; SHA-256 content hash;
  `ContentVersion` on bytes change with the old version retained; retry if the file
  changed during hashing; symlinks and junctions not followed; `missing` and
  `offline` states.
- Dedup: content hash within one KB only (`content_blobs`); never a cross-KB hash
  lookup (ADR-002 I6, hard invariant 1).
- Storage modes per Source (ADR-005): Managed copies bytes to the blob store;
  Linked stores no bytes by default and keeps the extraction text; `keep_snapshot`
  optional per Source.
- Additive `/v1` write routes for import/rescan and progress; regenerate
  `openapi/indexa-v1.json` with `uv run python tools/export_openapi.py`.
- If ingest state needs a table or column, add a forward-only migration
  `0002_*.sql` and cover it in `schema_audit.py`.
- Path handling is hostile-input surface: path traversal, symlink escape, and
  special files are rejected with a problem document.

## Acceptance criteria

- Importing a folder into KB A creates Sources, Documents, and ContentVersions;
  an identical file in the same KB deduplicates; KB B cannot read or probe them
  (same 404, no hash oracle).
- Rename/move keeps the Source id; an edit creates a new ContentVersion and
  retains the old; deleting a Linked file sets `missing` and keeps the versions.
- Path traversal and symlink cases have negative tests; SQL stays in
  `src/indexa/storage`.
- New routes have isolation canaries and the OpenAPI drift test passes.
- Measured and recorded for G4: import success ≥98% on 1,000 documents; a second
  scan of 10k files ≤10% of the first scan time (MVP-0 exit criteria).
- Related: #9; ADR-002, ADR-004, ADR-005, ADR-014, ADR-015.
```

## Draft 2 — `[G4] Parsing: Markdown, TXT, and text PDF to immutable extractions`

**Labels:** `enhancement`

```markdown
## Context

ADR-009 chose the specialized stack for MVP-0: direct read for Markdown and
plain text, `pdfplumber` for text-based PDF. S1 measured 24 ms/page for PDF
against Docling's 5.6 s/page. Extractions are immutable and feed citation anchors
(ADR-006) and chunks (ADR-004).

## Scope

- `DocumentParser` interface and a format router that detects the format and
  rejects anything outside Markdown, TXT, and text PDF clearly.
- Extraction writer: text, `text_hash`, page map, section tree, tables, parser name
  and version, config hash, offset encoding version. Offsets are Unicode code
  points (ADR-006).
- Deterministic output: parsing the same ContentVersion twice yields the same text
  and digest. Re-parsing creates a new Extraction; it never updates one.
- Scanned, encrypted, empty, and corrupt PDFs fail visibly (job state), never
  silently produce an empty extraction.
- Add `pdfplumber` to the runtime dependencies; the licence gate
  (`uv run python tools/check_dependencies.py`) and `THIRD_PARTY_NOTICES.md` must
  pass.

## Acceptance criteria

- Every Markdown, TXT, and text PDF in corpus v1 parses; text digests are stable
  across reruns and machines.
- Page map entries align with the code-point offsets of the text; CJK and other
  multi-byte text pass offset tests.
- Unsupported, encrypted, and scanned PDFs produce a visible failure with a reason.
- Extraction rows are immutable (no update path; ADR-006 "Re-parsing").
- Licence gate passes.
- Related: #9; ADR-004, ADR-006, ADR-009, S1.
```

## Draft 3 — `[G4] Indexing: chunk, embed, Qdrant outbox worker, and resumable jobs`

**Labels:** `enhancement`

```markdown
## Context

Schema v1 has `index_generations`, `chunks`, and `index_outbox` but no worker or
engine code, and the `jobs` table was deliberately left out until the ingestion
pipeline designs it (schema-v1 decision 6). ADR-008 defines the outbox protocol,
deterministic point ids, leases, backoff, dead letters, reconciliation, and
generation switching. S6 measured the embedded Qdrant store at 5.7–7.8 points/s,
single-process only, with no snapshots, so SQLite is the only backup authority.
S4 measured BGE-M3 int8 at 570 ms per 512-token chunk (16–19 h per 100k chunks);
the documented fallback caps the indexer at batch 8 and 256-token chunks.

## Scope

- Deterministic chunker over an Extraction: chunk rows carry character offsets,
  text hash, page, and section path (ADR-004). Chunk parameters are part of the
  `IndexGeneration` identity.
- `Embedder` port with BGE-M3 int8 ONNX (`onnxruntime`); one pass yields the dense
  vector and the token states the sparse head needs (S4). The default embedding
  tier is chosen later by S4b, so the tier is configuration on the generation.
- Qdrant embedded, one collection per KB (ADR-003), dense and sparse vectors,
  payload carries `kb_id`, `generation_id`, `chunk_id`, `document_id`,
  `payload_hash`; point id is `uuid5(generation_id, chunk_id)` (ADR-008 S3).
- Outbox worker: claim with a lease, apply idempotently, mark applied, backoff and
  dead-letter after N attempts, reclaim expired leases, reconcile on startup and
  on a schedule, rebuild a generation from SQLite, switch the active pointer
  atomically.
- `jobs` table (forward migration `0002_*.sql`): persisted job state for import,
  parse, and index so a restart resumes; state visible through additive API routes.
- Single process owns the store. Kill -9 fault injection during indexing is a
  required test.

## Acceptance criteria

- Replaying any outbox operation is idempotent; a kill between commit and apply,
  or between apply and mark, leaves no missing or duplicate point.
- Deleting the Qdrant data and rebuilding from SQLite yields the same point set;
  reconciliation reports missing, orphaned, and repaired counts.
- The active generation never exposes a partially built generation; queries never
  read a non-active generation.
- An interrupted job resumes after restart; dead-letter rows are visible.
- Tests cover deterministic point ids, lease/backoff/dead-letter, generation
  switch, and the kill -9 case; isolation canaries include the outbox.
- Related: #9; ADR-003, ADR-008, S4, S6, S7.
```

## Draft 4 — `[G4] Retrieval: hybrid search and evidence anchors`

**Labels:** `enhancement`

```markdown
## Context

MVP-0 retrieval is BGE-M3 dense + sparse with RRF fusion over the embedded Qdrant
store, with reranking as a toggle (MVP scope §2). LAT-1 budgets P95 ≤ 800 ms for
a search over 100k chunks. S5 measured a CPU rerank of 50 candidates at 14–48 s,
so the reranker is an opt-in tier and the CPU default returns identity ordering.

## Scope

- Query embedding (dense + sparse) with the pinned model; Qdrant search against
  the KB's collection and the active generation only.
- RRF fusion of the dense and sparse legs; optional rerank port, identity
  ordering on CPU.
- Every hit maps to its chunk and to the evidence anchor of the exact text
  `(extraction_id, char_start, char_end, quote_hash)` (ADR-006); chunks are never
  cited.
- Additive `/v1` search route; regenerate the OpenAPI contract.

## Acceptance criteria

- Q3 (rare identifier) and Q4 (paraphrase) strata are separable: a dense-only and
  a sparse-only comparison each fail the other's stratum (setup for experiment E1).
- Results come only from the active generation and the scoped KB; cross-KB and
  other-generation canaries return nothing.
- Every hit carries a valid anchor that resolves through the evidence route.
- LAT-1 P50/P95 measured and recorded; the ≤800 ms P95 budget is checked on a
  100k-chunk index or the deviation is recorded.
- Related: #9; ADR-002, ADR-003, ADR-006, ADR-008, S4, S5, S6.
```

## Draft 5 — `[Decision] Choose the MVP-0 answer model boundary`

**Labels:** `decision`, `architecture`

```markdown
## Context

MVP-0 needs single-turn answers with citations, but the answer model and its
runtime are not chosen. ADR-011 §7.2 leaves LAT-2 as "measured, not fixed" for
exactly this reason and lists the question as open question 2: a local Ollama
model or a bundled runtime. A model endpoint is an external provider boundary, so
the choice is an ADR (engineering process §4).

## Decision required

Record an ADR covering:

- which answer model and runtime MVP-0 uses, and where weights come from
  (bundled, downloaded on first use, or user-provided);
- how the core verifies the loaded model identity, consistent with desktop
  supervision (the core records what it loaded in the run and index generation);
- what the harness pins in every run file (answer model digest, prompt version)
  per ADR-011 §6.4;
- latency and memory expectations against the desktop budget, and offline
  behaviour;
- licence and installer footprint consequences, through the licence gate.

## Acceptance criteria

- ADR accepted and linked from `docs/adr/README.md`.
- Draft 6 references the ADR; LAT-2 can be measured against the chosen model.
- No answer model code lands before the ADR is accepted.
- Related: #9; ADR-007, ADR-011 (§6.4, §7.2, open question 2), desktop supervision.
```

## Draft 6 — `[G4] Answer and citation: single-turn answers, anchors, verification gate`

**Labels:** `enhancement`

```markdown
## Context

ADR-007 defines the answer pipeline in three stages — structured generation,
verification, rendering — and the schema already has `claims`, `evidence_spans`,
`artifacts`, `verifications`, and `inference_steps`. Its invariants C4 and C10
(every published citation has a Verification record; a generated claim is never
rendered as a source claim) are still deferred because the generation pipeline
does not exist. The annotation guide fixes the inference marker: a sentence starts
with `Inference:` (English) or `推断：` (Chinese).

## Scope

- Structured generation with the answer model chosen in Draft 5: sections/claims,
  evidence references, optional `InferenceStep` for multi-hop conclusions.
- Verification gate: structural (references exist, same KB, span resolves, quote
  hash matches) and semantic (support judgment stored in `verifications`); an
  unsupported citation is never rendered as supported.
- Rendering: citations are structured anchors `(extraction_id, char_start,
  char_end, quote_hash)`; every factual sentence carries a citation or the exact
  inference marker; abstention when the corpus lacks evidence.
- Additive `/v1` ask route returning sentences, citations, and inference markers;
  regenerate the OpenAPI contract.
- Untrusted documents: extracted text is delimited and is never an instruction
  to a tool or a model call (hard invariant 7).

## Acceptance criteria

- Every citation emitted resolves through the evidence route; quote hash matches;
  a tampered extraction is reported invalid, never redirected.
- Every factual sentence has a citation or the exact `Inference:` / `推断：`
  marker; every published citation has a Verification row (C10).
- A Q5-style question with no supporting span abstains instead of answering from
  world knowledge.
- A prompt-injection fixture placed in document text cannot change tool or model
  behaviour.
- LAT-2 recorded for the chosen model; isolation canaries cover the ask route.
- Related: #9; ADR-006, ADR-007, ADR-011, annotation guide §5.
```

## Draft 7 — `[G4] Desktop UI: Vue renderer and shell write commands`

**Labels:** `enhancement`

```markdown
## Context

ADR-001 sets Tauri 2 with a Vue 3 renderer. `ui/index.html` is a placeholder;
desktop-supervision says the vertical slice brings the real interface. The
renderer never holds the token: it calls Tauri commands and the Rust shell makes
the HTTP request (ADR-015 decision 6). The shell currently exposes `core_state`,
`core_health`, and `core_get(path)` — read-only.

## Scope

- Vue 3 renderer inside the Tauri shell; no token in the webview.
- The MVP-0 user loop: create, switch, and delete Knowledge Bases; drag-and-drop
  and folder import with Managed/Linked choice; ingestion and indexing progress
  with retry; search; single-turn chat with citations; following a citation back
  to the exact text in the extraction; version list and opening an old version's
  extraction; settings for data directory, model endpoint, and rerank toggle.
- Shell commands for writes (POST) with the same path guard as `core_get`
  (`/v1/` prefix, no scheme, no whitespace, no `..`), with Rust tests.
- Document text is rendered as untrusted data (escaped, no raw HTML), per ADR-015.

## Acceptance criteria

- The loop from `docs/mvp-scope.md` §2 works through the window: import → ask →
  follow a citation to the exact text.
- The token is never present in the renderer; Rust tests cover the write-proxy
  path guard.
- Job failures are visible with a retry action.
- Related: #9; ADR-001, ADR-015, desktop supervision.
```

## Draft 8 — `[Eval] Harness runner: produce run files from the product`

**Labels:** `quality`

```markdown
## Context

ADR-011 §6.2 says the harness drives the product through the same application
services the HTTP API calls. Today `indexa_eval` can generate, validate, score,
measure agreement, and print the fingerprint, but nothing produces a run file from
the product. ADR-011 §6.3 also lists the `eval-retrieval` CI job (manual dispatch,
pre-gate, dev split, CPU-only); only `eval-metrics` exists.

## Scope

- `python -m indexa_eval run` drives the core (HTTP smoke mode or the service
  layer), executes a split, and writes a run file to `eval/runs/` with the
  provenance ADR-011 §6.4 requires (corpus and gold version, harness commit,
  Python and library versions, model digests, seeds, hardware fingerprint).
- The existing `score` path consumes it; `--floor` and `--record-heldout` work.
- Add the `eval-retrieval` workflow job (`workflow_dispatch`), CPU-only, using
  the pinned embedding model.
- The harness stays outside the product dependency graph; the product never
  imports `indexa_eval`.

## Acceptance criteria

- A run of the dev split produces a run file that `score` accepts with no
  warnings other than those this run legitimately has.
- Tests cover the runner against a stub and the provenance fields in the run file.
- CI has the `eval-retrieval` job and `eval-metrics` still passes.
- Related: #9; ADR-011 §6, experiment plan §3 and §4.
```

## Draft 9 — `[Eval] Complete corpus v1: private slice and gold v3 PDF annotations`

**Labels:** `quality`

```markdown
## Context

The baseline policy refuses a baseline while the manifest is incomplete. Corpus
v1 has 50 of 60 documents: the private slice (10 PDFs) is missing, and gold v2
has no spans for the 15 public PDFs. ADR-016 §5 says those annotations land as
gold v3 once the parsing stack exists. Gold validation currently reads only
committed text files and skips PDFs ("PDFs are validated after parsing").

## Scope

- Private slice per `docs/eval/private-slice.md`: the product owner selects 10
  PDFs, keeps the salt outside the repository, records salted hashes and
  languages with `python -m indexa_eval private`. Content never enters the repo.
- Decide how PDF extraction text is provided to gold validation (for example a
  committed extraction sidecar per PDF, or validating against a recorded product
  extraction digest) before annotating; a gold span needs an extraction text to
  hash.
- Gold v3: annotate source claims and queries for the 15 public PDFs under the
  annotation guide as frozen; keep the stratified split exact (ADR-016 §3).
- The overlap-sample size becomes a written decision here (10 or 12 with 60
  queries) before any new labelling.

## Acceptance criteria

- `uv run python -m indexa_eval validate` reports a complete manifest (60
  documents, 25 PDF) and a gold version whose spans all validate.
- No private content is committed; only salted digests and language.
- The gold version is named in the annotation guide and the baseline policy.
- Related: #9; ADR-011 §1, ADR-016 §5, annotation guide, private-slice procedure.
```

## Draft 10 — `[G4] Evidence: run 1 baseline, floors, agreement κ, and the G4 checklist`

**Labels:** `quality`

```markdown
## Context

G4 closes only when its evidence is linked in #9. The gate requires MVP-0
acceptance criteria, retrieval and citation metrics, and a crash recovery test
(engineering process §3). The baseline policy requires a complete corpus,
recorded agreement, a named split, intervals, and human labels for gates.

## Scope

1. Run 1 on the dev split with Draft 8; write the baseline report and JSON to
   `docs/eval/baselines/YYYY-MM-DD-mvp0-run1.{md,json}` with 95% intervals and
   every field the baseline policy lists; set `floors.json` from run 1
   (ADR-011 §7.3).
2. Agreement protocol on the run-1 overlap sample before the baseline is
   published (`docs/eval/experiment-plan.md` §4; experiment issue drafts, draft 2).
3. Run the held-out split once at G4 if the gate claims its numbers, recorded
   with `--record-heldout`; the count is printed in the report.
4. Record every MVP-0 exit criterion with an evidence link: import success ≥98%
   on 1,000 documents; second scan of 10k files ≤10%; citation resolvability
   100%; crash recovery (interrupted ingestion and indexing resume, index
   rebuilds from SQLite); retrieval Recall@10 with intervals; search P95 ≤800 ms
   on 100k chunks; isolation canaries for every surface; Linked history citations
   resolve after the source changes or is deleted.
5. A missed ship target is recorded with its number, cause, and plan
   (ADR-011 §7.3 rule 3); a target is never rewritten.
6. Tick G4 on #9 with links, or record what is still missing.

## Acceptance criteria

- Baseline report, agreement JSON, and `floors.json` are committed.
- Every G4 exit criterion has an evidence link or a recorded miss.
- #9 shows G4 closed only after all of the above; G5 is opened next.
- Related: #9; ADR-011, ADR-016, baseline policy, experiment plan §4–5.
```
