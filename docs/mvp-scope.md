# MVP Scope

- **Status:** Accepted (approved 2026-12-01)
- **Date:** 2026-12-01
- **Issue:** [#6](https://github.com/BerryUIKI/Indexa/issues/6)
- **Related:** [Engineering Process](engineering-process.md), [Architecture Review](architecture-review-2026-11-29.md)

## 1. Purpose

Prove one complete, reliable loop before expanding the input surface or the intelligence layer:

```text
Import folder → register sources → parse → create versions → index → ask → retrieve evidence → cite → navigate back
```

The split below turns the handoff's 20 must-haves into three stages. MVP-0 is the vertical slice; MVP-1 expands formats and ingestion; MVP-2 adds cross-document intelligence and Deep Research.

## 2. MVP-0 — vertical slice

### Goal

A user can create two isolated Knowledge Bases, import local folders in Managed and Linked mode, search across them with hybrid retrieval, ask a question, and follow every citation back to the exact text — with jobs that survive restart.

### In scope

| Capability | MVP-0 behaviour |
|---|---|
| Knowledge Bases | Create, switch, delete; two KBs in every isolation test; no cross-KB access |
| Local import | Drag-and-drop files; recursive folder import; original directory hierarchy preserved |
| Storage modes | Managed and Linked, chosen per Source |
| Exact deduplication | Content-hash dedup within one KB; no cross-KB hash lookup |
| Change detection | Manual rescan plus hash confirmation; no filesystem watcher |
| Version history | Every content change creates a version; a minimal list and the ability to open an old version's extracted text |
| Parsing | Text-based PDF, Markdown, and plain text |
| Retrieval | BGE-M3 dense + sparse, Qdrant, RRF fusion; reranking available as a toggle |
| Citations | Span-level anchors; page and section when available; click-through to the extraction |
| Chat | Single-turn question answering with citations; no research mode |
| Jobs | Visible ingestion and indexing state; retry; resume after restart; index rebuild from SQLite |
| Settings | Data directory, model endpoint, rerank toggle |

### Out of scope

| Capability | Reason | Target |
|---|---|---|
| Office (DOCX/XLSX/PPTX) | Parsing quality and footprint are unvalidated; Docling spike pending | MVP-1 |
| URL ingestion | Adds fetch policy, canonicalization, and network failure handling | MVP-1 |
| Folder watching | Reliability requires reconciliation; manual rescan proves the pipeline first | MVP-1 |
| Probable duplicate suggestions | Advisory feature that depends on stable text extraction | MVP-1 |
| History diff UI | Version data exists, but comparison UI is not required to prove the loop | MVP-1 |
| Document understanding (summaries, entities, source claims) | Claim extraction cost and quality are unmeasured | MVP-1 |
| Agent recommendations | Requires recommendation quality and a review workflow | MVP-1 |
| Cross-document comparison and conflict detection | Depends on source-claim extraction and evaluation | MVP-2 |
| Deep Research | Depends on the full Claim–Evidence pipeline and citation metrics | MVP-2 |
| Multi-user and Server Edition | Separate deployment stage | Later |
| OCR and image understanding | Adds model and performance risk | Later |
| Mobile and cloud sync | Out of product scope for now | Later |

### Exit criteria

| Criterion | Target |
|---|---|
| Import success on 1,000 documents | ≥98% |
| Second scan of 10k files | ≤10% of the first scan time |
| Citation resolvability | 100% while the referenced version exists |
| Crash recovery | Interrupted ingestion and indexing resume; the index rebuilds from SQLite |
| Retrieval baseline | Recall@10 measured on 50 queries; the absolute threshold is set after the first run |
| Search latency | P95 ≤800 ms on a local machine with 100k chunks |
| Isolation | The cross-KB canary suite passes for every surface |
| Linked history | Old citations resolve to extracted text after the source changes or is deleted |

## 3. MVP-1 — input surface and understanding

### Scope

- Office parsing (DOCX, XLSX, PPTX) and URL ingestion.
- Folder watching with periodic reconciliation.
- Probable-duplicate suggestions.
- History UI with version comparison.
- Document-level understanding: summary, keywords, entities, and source-claim extraction.
- Agent classification and organization suggestions at L1 (recommend only).
- Conversation history and multi-turn chat.

### Exit criteria

- Office parsing success ≥95% on the internal sample.
- URL ingestion success ≥90% on a fixed test set; redirects and canonicalization handled.
- No missed changes after reconciliation; watcher events are treated as triggers, not truth.
- Source-claim extraction precision ≥0.8 on the gold set.
- Agent suggestions are explainable and never applied without confirmation.

## 4. MVP-2 — cross-document intelligence and Deep Research

### Scope

- Cross-document comparison and conflict detection.
- Deep Research: question decomposition, evidence collection, structured report, citation verification.
- Research artifact editing, versioning, and source linkage.
- Claim–Evidence visualization and audit.
- Proactive association at L1.

### Exit criteria

- Citation accuracy ≥0.9 on a human gold set.
- Contradiction detection precision ≥0.7 and recall ≥0.6 on the gold set.
- Every factual sentence in a Deep Research report has a citation or an explicit AI-inference label.
- Affected artifacts are identified when a source changes.

## 5. Dependencies

| Dependency | Status |
|---|---|
| G0 scope approval | This document |
| G1 architecture decisions | Complete (ADR-002 to ADR-007) |
| G2 spikes | S2 (file identity), S7 (index consistency), S1 (parsing), S10 (packaging) are blocking for MVP-0 |
| G3 engineering base | OpenAPI, schema v1, migrations, CI gates |
| Evaluation baseline (#7) | Required before retrieval tuning |
| Tenancy fields (#8) | Reserved in the schema from day one |

## 6. Risks

| Risk | Mitigation |
|---|---|
| Scope creep back to the 20 must-haves | This document is the scope contract; new items go to MVP-1/2 |
| Parsing quality below expectation | S1 runs before G3; fallback to specialized parsers |
| Retrieval quality unmeasured | #7 defines the gold set before tuning |
| Desktop packaging exceeds budget | S10 gates MVP-0 |
| Linked history surprises users | Explicit product copy; "original file unavailable" state |
| Hidden coupling to Deep Research | Claim–Evidence is designed now but not implemented in MVP-0 |

## 7. Open questions

1. Should DOCX be added to MVP-0 if `python-docx` proves sufficient in S1? It is the most common Office format.
2. Is URL ingestion valuable enough to move into MVP-0, or does it dilute the vertical slice?
3. Should the folder watcher be MVP-0 for user experience, with manual rescan as the fallback?
4. Which desktop platforms are supported first: Windows only, or Windows and macOS?
5. Is OCR required for the first release, or can scanned PDFs be explicitly unsupported?

## 8. Decision

Approve MVP-0 as defined and defer the remaining capabilities to MVP-1 and MVP-2. Any addition to MVP-0 requires a scope change recorded on issue #6.

## Approval

Accepted on 2026-12-01 by the product owner in issue #6. This document is the MVP scope contract; changes require a scope decision on issue #6.
