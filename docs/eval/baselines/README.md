# Evaluation Baselines

One directory for the reports that a gate decision rests on. A report here is a
claim that "on this corpus, this build, this machine, the product scored these
numbers" — so it has to carry enough detail for someone else to dispute it.

## Naming

```text
docs/eval/baselines/YYYY-MM-DD-<label>.md
docs/eval/baselines/YYYY-MM-DD-<label>.json
```

`<label>` is a short slug: `mvp0-run1`, `g4-heldout`, `reranker-experiment`.
The `.md` is written for a reader; the `.json` is the same scorecard in machine
form. Both come from one command and are never edited by hand.

## What a report must contain

The harness template writes all of it. A report missing any of these is not a
baseline:

- Corpus version and document count, gold version and query count.
- The split under test and its query count.
- The cumulative held-out run count from `heldout-runs.json`.
- The harness commit, timestamp, and hardware fingerprint (CPU, cores, RAM, disk
  type, OS build, Python).
- Every point estimate with a 95% percentile bootstrap interval.
- Hard gates and ship targets with an explicit pass, fail, or "not measured".
- Caveats: undefined metrics, stub runs, missing judgements.

A dash in the metrics table means **undefined for this run**, never zero.

## Publishing rules

1. **The corpus must be complete.** `python -m indexa_eval score` refuses to
   score against an incomplete manifest. Corpus `v1` has the synthetic and public
   slices (50 of 60 documents); the private slice must be recorded in the manifest
   before any baseline can exist. This is deliberate.
2. **Agreement must be recorded.** Cohen's κ ≥ 0.70 on the 20% overlap sample
   (ADR-011 §3.3), or an explicitly labelled self-agreement figure. Measure it
   with `python -m indexa_eval agreement`; the command fails below target and
   refuses to score a degenerate sample. A number with unverified agreement is
   not a metric.
3. **The split is named.** The dev split may be used freely. The held-out split
   is run at a milestone gate and at most once per milestone; `--record-heldout`
   increments the counter, which the report prints.
4. **Ranges travel with the point.** A bare number is not accepted in a gate
   report (ADR-011 §7.4).
5. **Human labels decide the gate.** An LLM judge may appear as a separate row
   and may fail a build; it cannot pass a gate (ADR-011 §5).

## The regression floor

Run 1 sets a floor per baseline metric:

```text
floor = run1_point - max(0.02, paired-bootstrap 95% CI half-width)
```

Floors live in `floors.json`, keyed by metric:

```json
{
  "RET-1": 0.71,
  "RET-2": 0.58,
  "RET-3": 0.64
}
```

Rules:

- `score --floor floors.json` prints a comparison and exits non-zero below a
  floor.
- A floor **rises** when a new best result is recorded; it never falls.
- A missed ship target (CIT-2, CIT-3, CIT-4) does not fail the build. It must be
  recorded at G4 with the number, the cause, and a plan; the default is to keep
  working, not to rewrite the target.

## Current state

| Corpus | Status | Baseline |
|---|---|---|
| v1 | 50 documents: 30 synthetic + 20 public; 175 claims and 60 queries (36 dev, 24 held out), gold `v2`: the synthetic slice plus the five public Markdown chapters; the 15 public PDFs carry no spans yet | None — blocked on the private slice |

The synthetic slice is committed and reproducible from seed `20261203`
(`python -m indexa_eval generate`). The public slice is committed with its source
URLs, licences, and hashes in `eval/corpus/v1/public/SOURCES.json`. Its numbers
alone are not a product baseline: synthetic text measures the harness, and public
text without gold spans measures retrieval on documents no query was written for.
The private slice supplies the last ten documents and must be all PDF.
