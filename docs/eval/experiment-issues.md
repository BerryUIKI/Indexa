# Post-G4 Experiment Issue Drafts

- **Status:** Drafts — not opened
- **Date:** 2026-12-19
- **Plan:** [experiment plan](experiment-plan.md)
- **How to use:** one section per issue. Paste the title into the issue title, the
  labels into the label field, and the body into the description. Every issue links
  to the gate tracking issue (#9) and is opened **after G4 closes**; none is a G4
  exit criterion.

## Draft 1 — `[Decision] Define post-G4 experiment arms and stability metrics (ADR-017)`

**Labels:** `decision`, `quality`

```markdown
## Context

The post-G4 experiment plan (`docs/eval/experiment-plan.md`) compares citation
reference forms, ablates origin separation and the verification gate, and measures
anchor stability across a source change, a re-parse, and a re-index. ADR-011 fixes
the metric definitions gates depend on, but it does not define:

- the four citation-reference forms: anchor, chunk ID, page/section, quote only;
- the two ablation arms: origin separation removed, verification gate removed;
- STB-1 stale citation survival, STB-2 re-parse resolvability, STB-3 re-index
  resolvability;
- the human labels ORG-1 (misattribution) and VER-1 (rendered unsupported citations);
- how an arm is recorded in a run file so two arms are never averaged or compared as
  the same configuration.

ADR-011's own rule is definitions before implementation.

## Decision required

Write ADR-017 defining the arm identifiers, the new metric IDs and their exact
formulas, the resolution semantics for each citation form, and the rule that
ablation arms are evaluation-only and never reachable from the shipped product.

## Acceptance criteria

- ADR-017 accepted and linked from `docs/adr/README.md`.
- No new metric is computed before its definition is accepted.
- The product default path, schema, and API contract are unchanged; existing
  invariants stay green.
- Related: #9.
```

## Draft 2 — `[Eval] Run the agreement (κ) protocol on the G4 run-1 overlap sample`

**Labels:** `quality`

```markdown
## Context

ADR-011 §3.3 sets κ targets and the annotation guide §7 defines the overlap
sample and the `agreement` command, but no κ has been measured yet. The files in
`eval/runs/agreement/` are metric fixtures. The baseline policy
(`docs/eval/baselines/README.md`, rule 2) refuses a baseline without a recorded
agreement figure.

## Scope

1. Draw the overlap sample: 10 queries and 30 claims (ADR-011 §3.1, annotation
   guide §7). Gold v2 has 60 queries, so 20% is 12; until an ADR changes the
   written rule, use 10 and note the discrepancy.
2. A second annotator labels independently; if none is available, the same
   annotator labels twice at least 48 hours apart and the result is reported as
   self-agreement.
3. Label CIT-2 per citation (`supported`) and cited/inferred/supported per factual
   sentence, plus the sampled queries' gold spans. Blind to configuration.
4. Run:

   uv run python -m indexa_eval agreement --citation-a ... --citation-b ... --sentence-a ... --sentence-b ... --queries-a ... --queries-b ... --json docs/eval/baselines/<date>-<label>-agreement.json

5. Adjudicate every disagreement in writing and append it to the annotation guide
   §9 change log.

## Acceptance criteria

- κ ≥ 0.70 on CIT-2 and on CIT-3/CIT-4; gold-span agreement ≥ 0.80. An undefined
  κ or a below-target value exits non-zero and blocks publication.
- Agreement JSON is committed next to the baseline report and cited by it; the
  report says whether the figure is inter-annotator or self-agreement.
- No baseline report is published without this record.
- Related: #9.
```

## Draft 3 — `[Eval] Retrieval baselines by stratum: dense, sparse, hybrid, hybrid+rerank`

**Labels:** `quality`

```markdown
## Context

Hybrid retrieval (dense + sparse, RRF) is the product default and should be
justified by evidence from Q3/Q4, not assumed (ADR-011 §1.3). No baseline
comparison exists yet.

## Scope

Run four arms on the dev split (36 queries):

- E1-a dense only (the S4b-pinned tier);
- E1-b sparse only;
- E1-c dense + sparse with RRF (product default);
- E1-d hybrid + rerank (opt-in tier, S5).

Report RET-1/2/3 overall and per stratum Q1–Q4, LAT-1 P50/P95, and RES-1/2 with
95% bootstrap intervals. Compare each arm with E1-c using the paired bootstrap
over queries (10,000 resamples); report a difference only when the interval
excludes zero (ADR-011 §7.4). No human labels.

If no reranker tier exists, E1-d is reported as latency-infeasible with the S5
numbers (14–48 s per query on the reference CPU) rather than omitted.

## Acceptance criteria

- One report and JSON in `docs/eval/baselines/` for the comparison.
- Floors raised per ADR-011 §7.3 when a new best is recorded.
- Stratum separation (Q3 vs Q4) is shown explicitly.
- Related: #9; plan: `docs/eval/experiment-plan.md` §3 E1.
```

## Draft 4 — `[Eval] Citation-representation baselines: anchor vs chunk ID vs page/section vs quote-only`

**Labels:** `quality`

```markdown
## Context

ADR-006 adopts span anchors over immutable extractions instead of chunk IDs, page
numbers, or raw quotes. The comparison has not been measured.

## Scope

From one frozen run file, derive four reference forms that cite the same evidence:

- E2-a anchor: extraction id, code-point offsets, quote hash (product);
- E2-b chunk ID in a fixed `IndexGeneration`;
- E2-c page and section only;
- E2-d quote text only, no offsets.

Score CIT-1 per form in the unchanged index (deterministic). Because the evidence
is identical across arms, CIT-2/CIT-3/CIT-4 labels are not duplicated across arms.
The resolution rule for each form is fixed in ADR-017 first. The arms are re-run
under the E4 events.

## Acceptance criteria

- Harness projection added; no product change and no second generation run.
- Deterministic CIT-1 reported per form with the resolution rule documented.
- Report and JSON in `docs/eval/baselines/`.
- Related: #9; plan: `docs/eval/experiment-plan.md` §3 E2.
```

## Draft 5 — `[Eval] Stability: stale citation survival across source change, re-parse, and re-index`

**Labels:** `quality`

```markdown
## Context

ADR-006 states that anchors survive re-chunking, re-embedding, re-parsing, and a
source change. ADR-006 Verification items 2–4 assert this at unit level; there is
no aggregate, run-level measurement.

## Scope

Take one frozen run file and resolve every citation, for each of the four E2
forms, through the product's resolution path before and after:

- STB-1: the source gains a new `ContentVersion` and is re-indexed;
- STB-2: a new `Extraction` is created for the same `ContentVersion`;
- STB-3: a new `IndexGeneration` is built with a different chunker or embedding.

Run each event on an isolated copy of the store; never mutate the original run.
Record the event script and commit so the fixture is reproducible. Deterministic;
no human labels. The anchor arm is expected to survive 100% of events; any
exception is a finding.

## Acceptance criteria

- STB-1/2/3 defined in ADR-017 and computed per citation form.
- Event fixtures reproducible; `eval/runs/` output not committed, report committed
  to `docs/eval/baselines/`.
- Related: #9; plan: `docs/eval/experiment-plan.md` §3 E4.
```

## Draft 6 — `[Eval] Pipeline ablations: origin separation and verification gate`

**Labels:** `quality`

```markdown
## Context

Origin separation and the verification gate are ADR-007 design decisions. Nothing
measures what they contribute to citation correctness.

## Scope

Two evaluation-only arms on the dev split:

- E3-a origin separation removed: AI inference rendered without the `Inference:`
  marker or a separate AI origin;
- E3-b verification gate removed: citations rendered without the structural and
  semantic verification stage.

Metrics: ORG-1 (fraction of factual sentences asserting model inference that are
presented as source-supported) and VER-1 (rendered citations that fail
verification or support), plus CIT-1/2/3/4 under each arm. Human labels use the
annotation guide, blind to configuration; run the agreement protocol if the numbers
are cited as evidence.

An ablation arm may never be the default path: either a harness wrapper around the
service layer or a research-only configuration that cannot be enabled in a release
build. A test must show the default path, schema, API contract, and hard invariants
are unchanged (ADR-007 invariants C4 and C10 in particular).

## Acceptance criteria

- ADR-017 accepted before implementation.
- Report and JSON in `docs/eval/baselines/` with the metrics above; limitations
  state what the ablation deliberately violates.
- Test proves the shipped product cannot enter an ablation arm.
- Related: #9; plan: `docs/eval/experiment-plan.md` §3 E3.
```

## Draft 7 — `[Eval] Human evaluation on the held-out split (post-G4 milestone)`

**Labels:** `quality`

```markdown
## Context

Gold v2 has 24 held-out queries (Q1 8, Q2 6, Q3 4, Q4 4, Q5 2) that have not been
run. ADR-011 §4 allows one held-out run per milestone and requires a human-label
evaluation of the answers.

## Scope

1. Declare the milestone before the run. If G4 already consumed the G4 held-out
   run, this issue belongs to the next named milestone.
2. Run the 24 held-out queries once with `--record-heldout`, which increments
   `docs/eval/baselines/heldout-runs.json`.
3. Label CIT-2 per citation, CIT-3/CIT-4 per factual sentence, and CIT-5/CIT-5b per
   answer using the annotation guide. Run the 20% overlap sample and record κ
   before publishing.
4. Report with 95% intervals, the ship targets compared, and any missed target
   recorded with its number, cause, and plan (ADR-011 §7.3 rule 3).

No rerun after seeing the result.

## Acceptance criteria

- Held-out run count is visible in the report and the ledger.
- κ recorded and committed with the report; no publication without it.
- Report and JSON in `docs/eval/baselines/`.
- Related: #9; plan: `docs/eval/experiment-plan.md` §3 E5 and §4.
```
