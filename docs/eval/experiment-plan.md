# Post-G4 Experiment Plan

- **Status:** Draft proposal — not approved
- **Date:** 2026-12-19
- **Scope:** experiments that start after the G4 vertical slice closes, to turn the
  evaluation instrument into measured evidence
- **Related:** ADR-006 (citation anchors), ADR-007 (Claim–Evidence), ADR-011
  (evaluation baseline), ADR-016 (gold versioning), [baseline policy](baselines/README.md),
  [annotation guide](annotation-guide.md), [issue drafts](experiment-issues.md)

This plan does not change the G4 exit criteria in
[the engineering process](../engineering-process.md). It starts when G4 has produced
the end-to-end loop and a run file, and it adds the comparisons, ablations, stability
measurements, and the agreement run that the instrument under ADR-011 already
anticipates but does not yet specify.

## 1. What the instrument already fixes, and what it does not

ADR-011 and its harness already bind what one run measures: RET-1/2/3, CIT-1..CIT-5b,
LAT-*, and RES-*; the 60/40 stratified split and the held-out counter; the
first-run floor rule; the κ targets; and the rule that human labels decide a gate.
The harness implements the metric fixtures, the corpus and gold validation, scoring,
and the agreement command.

Five things are missing for a comparison-heavy study:

1. **Comparison arms.** The harness scores the product's default configuration. It
   does not define the baseline retrieval configurations or the citation-reference
   forms that the anchor design is meant to beat.
2. **Ablations.** Nothing measures what origin separation (ADR-007) or the
   verification gate (ADR-007 "Generation and verification") contribute to the
   citation metrics.
3. **Stability numbers.** ADR-006 states that anchors survive re-chunking,
   re-embedding, re-parsing, and source changes. Its Verification list asserts that
   at unit level; there is no aggregate, run-level measurement.
4. **An executed agreement protocol.** ADR-011 §3.3 and the annotation guide §7
   define κ targets and the `agreement` command exists, but no κ has been measured.
   The files in `eval/runs/agreement/` are metric fixtures, not evidence.
5. **A human evaluation of answers.** The gold set has 60 queries (36 dev, 24
   held-out) and the annotation rubric is frozen, but there are no answers and no
   human labels yet.

None of this moves G4. It attaches to the gate tracking issue after G4 closes.

## 2. Entry criteria

Every experiment below assumes all of these hold. A missing item is a G4 gap to
record in the G4 evidence, not something this plan patches.

| Criterion | Source |
|---|---|
| G4 is closed and run 1 exists: a baseline report on the dev split with 95% intervals, and `floors.json` set from run 1 | ADR-011 §7.3, [baseline policy](baselines/README.md) |
| The corpus manifest is complete (60 documents; the private slice recorded) and the 15 public PDF spans exist as gold `v3`, or the report names the gold version it could score | ADR-011 §1.1, ADR-016 §5 |
| The default embedding tier is chosen by Recall@10 on the dev split (S4b) | Issue #9 checklist, ADR-011 open question 1 |
| Agreement on the run-1 overlap sample is recorded before the baseline is published | [baseline policy](baselines/README.md) rule 2 |
| The baseline report names its corpus, gold, split, hardware fingerprint, and held-out run count | ADR-011 §6.4 |

## 3. Experiment matrix

| ID | Question | Split | Metrics | Human labels |
|---|---|---|---|---|
| E1 | Is hybrid retrieval justified by stratum, and does a reranker earn its latency? | dev | RET-1/2/3 by stratum, LAT-1, RES-1/2 | no |
| E2 | What does the anchor reference form buy over chunk ID, page/section, or quote only — at equal evidence? | dev | CIT-1 per form, STB-1..3 | no |
| E3 | How much of citation correctness comes from origin separation and the verification gate? | dev | CIT-1/2/3/4, ORG-1, VER-1 | yes |
| E4 | Do citations survive a source change, a re-parse, and a re-index? | dev | STB-1, STB-2, STB-3 per form | no |
| E5 | On queries never used for tuning, do answers cite what supports them? | held-out | CIT-1..CIT-5b, RET-1/2/3, LAT-* | yes |

### E1 — Retrieval baselines by stratum

**Question.** Dense + sparse retrieval with RRF is the product default (ADR-011 §1.3).
Q3 and Q4 exist to show the two legs fail on different queries; a single combined
number would hide that.

**Arms.**

| Arm | Configuration |
|---|---|
| E1-a | Dense only (the S4b-pinned BGE-M3 tier) |
| E1-b | Sparse only (BM25-style lexical retrieval) |
| E1-c | Dense + sparse with RRF — product default |
| E1-d | Hybrid + rerank — opt-in tier (S5) |

**Method.** Dev split only (36 queries: 33 answerable, 3 Q5). Run each arm, score
with `python -m indexa_eval score`, and report RET-1/2/3 overall and for Q1–Q4
separately, LAT-1 P50/P95, and RES-1/2. Compare each arm with E1-c using the paired
bootstrap over queries (10,000 resamples, 95% interval); a difference is reported
only when the interval excludes zero (ADR-011 §7.4). No human labels.

**Note on E1-d.** On the reference CPU, S5 measured 14–48 s to rerank fifty
candidates against the 800 ms LAT-1 budget. If no GPU tier exists at the time, E1-d
is reported as latency-infeasible with the S5 numbers instead of being run at
60-query scale. That is a result, not a missing row.

### E2 — Citation-representation baselines

**Question.** A chunk-citation RAG, a page/section RAG, and a quote-only RAG all
cite "evidence". What does the anchor form — `(extraction_id, char_start, char_end,
quote_hash)` (ADR-006) — add?

**Arms** (the same cited spans in all four; only the reference record changes):

| Arm | Reference record |
|---|---|
| E2-a | Anchor: extraction id, Unicode code-point offsets, quote hash — product |
| E2-b | Chunk ID in a fixed `IndexGeneration` |
| E2-c | Page and section only (`page_start`, `page_end`, `section_path`) |
| E2-d | Quote text only, no offsets |

**Method.** A projection over one frozen run file. The harness derives each variant
from the anchor: the chunk that contains it, the extraction's page map and section
tree, and the quoted text. Every arm therefore cites the same evidence, so CIT-2,
CIT-3, and CIT-4 are identical across arms and need one set of human labels, or
none when the comparison is reported on deterministic metrics alone.

CIT-1 in the unchanged index is deterministic per form. The resolution rule for
each form (for example: a page/section reference resolves only if the page and
section uniquely determine the quoted span) is fixed in ADR-017 before code. The
arms are evaluated again under the E4 events. No product change; no second
generation run.

### E3 — Pipeline ablations

**Question.** Origin separation (ADR-007) and the verification gate (ADR-007) are
design decisions, not free features. What do they contribute?

**Arms** (evaluation-only; never reachable from the shipped product):

| Arm | What is removed | Expected failure it exposes |
|---|---|---|
| E3-a | Origin separation: AI inference is rendered like a source-backed claim — no `Inference:` marker, no separate AI origin | model inference presented as source support |
| E3-b | Verification gate: citations are rendered without the structural check (references exist, spans resolve, quote hash matches) and the semantic check | unresolvable or unsupported citations rendered as supported |

**Metrics.** Proposed new IDs, fixed in ADR-017 before implementation: **ORG-1**,
the fraction of factual sentences that assert model inference and are presented as
source-supported; **VER-1**, rendered citations that fail verification or support;
plus CIT-1, CIT-2, CIT-3, and CIT-4 under each arm, labelled with the annotation
guide, blind to configuration (ADR-011 §3.2 rule 2).

**Constraint.** An ablation arm may never be the default path. Implementation is
either a harness wrapper around the product's service layer or a research-only
configuration that cannot be enabled in a release build. A test must show the
default path, schema, API contract, and hard invariants are unchanged (ADR-007
invariants C4 and C10 in particular).

### E4 — Stability: stale citation survival

**Question.** ADR-006 claims a citation survives re-chunking, re-embedding,
re-parsing, and a source change. Measure it on a run instead of asserting it.

**Proposed metrics** (IDs and exact resolution semantics fixed in ADR-017):

| ID | Event | A citation survives when … |
|---|---|---|
| STB-1 | Source gains a new `ContentVersion` (file edited) and is re-indexed | it still resolves to the exact quoted text in the original extraction |
| STB-2 | A new `Extraction` is created for the same `ContentVersion` (re-parse) | it still resolves to the original text (ADR-006 "Re-parsing") |
| STB-3 | A new `IndexGeneration` is built with a different chunker or embedding model (re-index) | it still resolves (ADR-006 "Re-indexing") |

**Method.** Take one frozen run file and resolve every citation, for each of the
four E2 forms, through the product's resolution path before and after each event.
The event runs on an isolated copy of the store; the original run and store are
never mutated. Deterministic; no human labels. Events are reproducible from a
recorded script and commit: STB-3 can re-chunk with a second chunk size and
re-embed with the smaller tier; STB-2 uses the documented alternate parser
configuration until a second parser version exists. ADR-006 Verification items 2–4
already assert this at unit level; E4 turns the assertion into numbers. The anchor
arm is expected to survive 100% of events; any exception is a finding.

### E5 — Human evaluation on the held-out split

**Question.** On queries never used for tuning, do answers cite evidence that
supports them, and does the system abstain correctly?

**Run.** Declare the milestone first, then run the 24 held-out queries (Q1 8, Q2 6,
Q3 4, Q4 4, Q5 2) once with `--record-heldout`, which increments
`docs/eval/baselines/heldout-runs.json`. ADR-011 §4 allows one held-out run per
milestone. If G4 already consumes the G4 held-out run, E5 belongs to the next named
milestone and the milestone is declared before the run. No rerun after seeing a
result.

**Labels.** CIT-2 per citation, CIT-3 and CIT-4 per factual sentence, CIT-5 and
CIT-5b per answer, using the annotation guide; the 20% overlap sample goes through
§4 below and κ is recorded before the report is published.

**Output.** A baseline report with 95% intervals, the ship targets compared, and any
missed target recorded with its number, cause, and plan (ADR-011 §7.3 rule 3).

**On the "20–50 questions" recommendation.** The 24 held-out queries are the human
evaluation in that band and are already part of gold `v2`. The 36 dev queries may
be labelled during development; they are not held-out evidence.

## 4. The agreement (κ) protocol

This is the operational form of ADR-011 §3 and annotation guide §7. It is executed
on every split or arm whose numbers are cited as evidence, and it must be recorded
before the baseline report is published.

1. **Input.** A frozen run file for the split being reported, with its sentence
   segmentation version recorded. Both annotators must see the same answers and the
   same segmentation.
2. **Sample.** The overlap sample is fixed at 10 queries and 30 claims by ADR-011
   §3.1 and annotation guide §7. Gold `v2` has 60 queries, so 20% is 12; the written
   rule says 10. Until an ADR changes it, use 10 (see open question 1).
3. **Annotators.** An external second annotator is preferred. If none is available,
   the same annotator labels the sample at two points at least 48 hours apart; the
   result is reported as self-agreement and never as inter-annotator agreement
   (ADR-011 §3.1).
4. **Blinding.** The annotator sees the question, the answer, and the cited
   evidence — never the configuration, arm, model, or settings (ADR-011 §3.2 rule 2).
5. **Labels.** Per citation: `supported`. Per factual sentence: `cited`, `inferred`,
   `supported`. Per sampled query: the gold spans. The annotation guide defines
   each label.
6. **Files.** Two sets of JSONL files matching the harness schema, stored outside
   version control under `eval/runs/agreement/<label>/`:
   `citations-a.jsonl`, `citations-b.jsonl`, `sentences-a.jsonl`,
   `sentences-b.jsonl`, `queries-a.jsonl`, `queries-b.jsonl`.
7. **Command.**
   `uv run python -m indexa_eval agreement --citation-a … --citation-b …
   --sentence-a … --sentence-b … --queries-a … --queries-b …
   --json docs/eval/baselines/<date>-<label>-agreement.json`
   Citation labels match by `(query_id, citation_index)`; sentence labels by
   `(query_id, sentence text)`; gold spans by intersection-over-union ≥ 0.5, scored
   as micro Dice. Items present in only one file are reported as `missing` and not
   scored; a large `missing` count means the two files label different units.
8. **Targets.** Cohen's κ ≥ 0.70 on CIT-2 labels and ≥ 0.70 on CIT-3/CIT-4 sentence
   labels; gold-span agreement ≥ 0.80. The command exits non-zero below target and
   when κ is undefined (one label used throughout), because an undefined κ cannot
   verify a gate.
9. **If below target.** The rubric, not the annotator, is assumed to be the problem
   (ADR-011 §3.3): rewrite the relevant guide section, re-annotate the sample, and
   re-measure before publishing. Targets are not lowered.
10. **Adjudication.** Resolve every disagreement in a written session; append the
    resolution and its reason to the annotation guide §9 change log; the adjudicated
    label becomes gold.
11. **Recording.** The agreement JSON is committed next to the baseline report, the
    report names the figure and whether it is inter-annotator or self-agreement, and
    no baseline is published without it ([baseline policy](baselines/README.md) rule 2).
    The files in `eval/runs/agreement/` today are metric fixtures; a real κ has not
    been measured.

## 5. Sequencing after G4

| Stage | Trigger | Work | Output |
|---|---|---|---|
| 0 Pre-baseline | G4 run 1 exists on dev | Agreement protocol (§4) on the run-1 overlap sample; adjudication | κ record; the baseline may be published |
| 1 G4 baseline | G4 closes | Run-1 report and floors | `docs/eval/baselines/<date>-mvp0-run1.{md,json}`, `floors.json` |
| 2 Deterministic comparisons | Stage 1 | E1, E2, E4 on the dev split | Reports; no human labels |
| 3 Ablations | ADR-017 accepted | E3 on the dev split with human labels | Ablation report |
| 4 Held-out milestone | Milestone declared | E5: 24 held-out queries once, human labels, κ on the overlap sample | Held-out report; ledger updated |
| 5 Write-up | Stage 4 | Put retrieval, citation, and stability numbers into the paper; decide between a JOSS revision and a preprint | Updated draft |

## 6. What stays fixed

- ADR-011 §2 metric definitions, §3 annotation rules and targets, §4 splits and
  held-out counting, §5 human-first judges, and §7 thresholds and the floor rule
  are binding. This plan adds arms and proposes new IDs; it does not change existing
  ones.
- New definitions — the four citation-reference forms, the ablation arms, STB-1..3,
  ORG-1, and VER-1 — go into an ADR (proposed ADR-017) **before** any code computes
  them. Definitions before implementation is the rationale of ADR-011.
- Ablation arms never change the product default path, schema, or API contract, and
  the hard invariants in `AGENTS.md` stay green.
- Human labels decide a gate; an LLM judge may fail a build but cannot pass one and
  is never averaged with human scores (ADR-011 §5).
- A change to the corpus or the gold set creates a new version and a new baseline
  (ADR-011 §1.4).

## 7. Open questions

1. Keep the overlap sample at 10 queries (the written rule) or scale to 12 for gold
   `v2`'s 60 queries?
2. Is an external second annotator available for the post-G4 milestone (ADR-011
   open question 4)?
3. Are ablation arms a harness wrapper around the service layer, or a research-only
   product flag? ADR-017 decides; the release build must not expose either.
4. What exactly does "resolves" mean for page/section and quote-only references —
   the exact quoted span, or a region that contains it?
5. Which concrete re-parse and re-index events stand in for STB-2 and STB-3 until a
   second parser version and a second embedding tier exist?
6. Should an external reference point (for example BEIR) be reported alongside the
   internal numbers (ADR-011 open question 5)?
