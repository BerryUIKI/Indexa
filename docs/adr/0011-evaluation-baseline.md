# ADR-011: Retrieval and Citation Evaluation Baseline

- **Status:** Accepted (approved 2026-12-02)
- **Date:** 2026-12-02
- **Issue:** [#7](https://github.com/BerryUIKI/Indexa/issues/7)
- **Related:** ADR-006 (citation anchors), ADR-007 (Claim–Evidence), ADR-008 (index consistency), ADR-009 (parsing stack), ADR-012 (tenancy)

## Context

Engineering Process §1 states that retrieval and citation quality must have numbers, and §5 lists quality budgets. The architecture review §4.10 lists metric *names* but no definitions, and no gold data exists. That combination is dangerous in two ways:

1. **Undefined metrics drift.** "Citation accuracy" can mean three different things. If the definition is chosen after the first implementation, it will be chosen to fit whatever the implementation happens to produce.
2. **A gold set built after tuning is not evidence.** If queries are written by someone who has seen the system's output, Recall@10 measures the query author, not retrieval.

The issue asks for three decisions: the corpus scope and metric definitions, the annotation owner and cadence, and the MVP-0 target. This ADR fixes all three, plus the mechanics that make the numbers comparable across runs: splits, judges, determinism, storage, and CI.

MVP-0 parses text PDF, Markdown, and TXT only (ADR-009) and answers single-turn questions with span citations. The evaluation corpus therefore starts with those formats; Office documents enter at MVP-1, when the parser does.

## Decision

### 1. Corpus

#### 1.1 Size and composition

The MVP-0 gold set is **60 documents**, inside the 50–100 band from the review.

| Slice | Count | Purpose | Committed |
|---|---|---|---|
| Synthetic | 30 | Exact ground truth for spans, tables, and injected contradictions | Yes, generated |
| Public real | 20 | Real-world layout and language, redistributable | Yes, with manifest |
| Private real | 10 | Guards against overfitting to synthetic and public text | No, manifest hash only |

Format split: 25 PDF, 25 Markdown, 10 TXT. Language split: 40% Chinese, 50% English, 10% mixed. The product is bilingual and BGE-M3 is multilingual; an English-only corpus would not predict the Chinese experience.

The synthetic slice is produced by a committed, seeded generator that emits documents *and* their ground-truth spans, so citation correctness can be checked mechanically on that slice. It extends the generator written for spike S1.

The public slice uses only redistributable material: IETF RFCs (unmodified reproduction permitted), government publications under an open licence, and public-domain prose. Each file records its source URL, licence, and SHA-256 in `eval/corpus/v1/MANIFEST.json`. No third-party copyrighted business document is committed.

The private slice is ten real documents chosen by the product owner. Their **content is never committed**; only a salted hash per file goes into the manifest, and reports show aggregates only. This is the only slice that behaves like a user's drive, and it is the one most likely to expose a corpus-specific illusion.

#### 1.2 Annotated claims

**150 source claims** are annotated across the corpus (target band 100–200). Each annotation records the claim text, the `document_id`, the extraction character span, and a normalized restatement.

These annotations serve two metrics at different stages:

- **MVP-0:** they are the relevance ground truth for retrieval. A gold evidence span *is* an annotated claim span.
- **MVP-1:** the same annotations become the gold set for source-claim extraction precision and recall.

This reuse is deliberate. Building separate retrieval relevance labels and claim labels would double the annotation cost and let the two gold sets disagree about what a "relevant passage" is.

#### 1.3 Queries

**50 queries** in five strata:

| Stratum | Count | What it tests |
|---|---|---|
| Q1 Single-document factual lookup | 15 | Basic dense retrieval |
| Q2 Multi-document aggregation | 10 | Recall across several documents in one query |
| Q3 Exact identifier / rare token | 10 | Sparse leg of hybrid retrieval; dense-only systems fail here |
| Q4 Semantic paraphrase, no lexical overlap | 10 | Dense leg; BM25-only systems fail here |
| Q5 Unanswerable from the corpus | 5 | Abstention, not recall |

Every answerable query carries a graded judgement per gold span: **2** = directly answers, **1** = necessary context, **0** = irrelevant. Q5 queries carry an explicit `unanswerable: true` and no gold spans.

Q3 and Q4 exist as separate strata on purpose: dense+sparse hybrid retrieval with reciprocal rank fusion is only justified if the two legs fail on different queries. One combined "retrieval" number would hide that.

#### 1.4 Versioning

The corpus is frozen as `v1`. Changing any document, query, or annotation creates `v2` and invalidates every earlier baseline. A corpus is never edited in place; the manifest hash is the identity. Baselines name the corpus version they were measured on.

### 2. Metric definitions

IDs are stable so reports, CI, and issues can reference a single metric unambiguously.

#### 2.1 Retrieval

| ID | Metric | Definition |
|---|---|---|
| RET-1 | Recall@10 | For each answerable query, the fraction of gold spans (relevance ≥1) covered by the top-10 retrieved chunks. A gold span counts as covered when a retrieved chunk overlaps at least 50% of its character length. Chunks are mapped to spans through the span they carry. Averaged over answerable queries. |
| RET-2 | nDCG@10 | Graded relevance 2/1/0, gain `2^rel − 1`, standard `log2(rank+1)` discount, normalised by the ideal ordering. Secondary to RET-1. |
| RET-3 | MRR@10 | Reciprocal rank of the first relevance-≥2 chunk. Secondary. |

The 50% overlap threshold is a pinned parameter of the harness, recorded in every result file. It is not allowed to change between runs of the same corpus version.

#### 2.2 Citation

| ID | Metric | Definition |
|---|---|---|
| CIT-1 | Citation resolvability | Fraction of citations in an answer whose `(extraction_id, char_start, char_end, quote_hash)` resolves and whose `quote_hash` matches the substring at that span in the stored extraction. Deterministic; no human judgement. |
| CIT-2 | Citation accuracy | Precision over citation instances: of the citations given, the fraction whose span supports the sentence it is attached to. Human-judged. Reported **micro** (over citations, primary) and **macro** (mean of per-answer ratios). |
| CIT-3 | Citation completeness | Of the answer's factual sentences, the fraction that carry a citation or an explicit model-inference marker. A sentence with no marker and no citation counts as incomplete. Human-judged. |
| CIT-4 | Faithfulness | Of the answer's factual sentences, the fraction supported by the evidence they cite. Unlike CIT-2, an uncited sentence counts against this metric. This is the headline "can I trust this answer" number. |
| CIT-5 | Abstention accuracy | Fraction of Q5 queries where the answer abstains. |
| CIT-5b | False abstention rate | Fraction of answerable queries where the answer abstains despite gold evidence existing. CIT-5 without CIT-5b rewards a system that refuses everything. |

CIT-2, CIT-3, and CIT-4 measure three different failures and are all reported: a citation can be wrong (CIT-2), missing (CIT-3), or the sentence can be unsupported even when cited (CIT-4).

The annotation guide defines "factual sentence" and "acceptable abstention" precisely, in both languages. Sentence segmentation for Chinese uses `。！？` plus newline; the segmenter version is recorded with results, because a change in segmentation moves CIT-3 and CIT-4 by several points.

#### 2.3 Claim and contradiction (defined now, gated later)

| ID | Metric | Definition | Stage |
|---|---|---|---|
| CLM-1 | Claim extraction precision | Matched extracted source claims / all extracted. A candidate match requires normalized token-set F1 ≥ 0.8 against a gold claim; the annotator confirms ambiguous candidates. | MVP-1 |
| CLM-2 | Claim extraction recall | Matched / gold claims. | MVP-1 |
| CON-1 | Contradiction precision | True contradictions among all detected pairs. | MVP-2 |
| CON-2 | Contradiction recall | Detected / gold contradictions. | MVP-2 |

Defining these now is deliberate: the schema in ADR-007 already commits to claim and relation types, so the metric definitions must be fixed before the first implementation of them can shape the definitions.

#### 2.4 Latency and resources

| ID | Metric | Definition |
|---|---|---|
| LAT-1 | Retrieval P50/P95 | Query embedding + vector search + fusion, per query |
| LAT-2 | Answer P50/P95 | First token and full answer, per query, with the default local model |
| LAT-3 | First-import throughput | Documents per minute and ms per page, on the 60-document corpus |
| RES-1 | Peak RSS | Peak working set of the core process during a full suite run |
| RES-2 | Index size | SQLite + blob + Qdrant storage bytes for the corpus |

Latency is only comparable on the same machine. Every report records a hardware fingerprint: CPU model, core count, RAM, disk type, OS build. A report that omits it is not a valid comparison.

### 3. Annotation process and ownership

#### 3.1 Owner

The **product owner is the accountable annotation owner** for MVP-0: they write the queries, author the guide, and sign off on the baseline report.

An **external second annotator** is recruited for each milestone where a quality gate is claimed. The second annotator independently labels a **20% random sample** (10 queries, 30 claims). Their labels are used only to compute agreement; disagreements are adjudicated in a short written session, and the adjudicated label becomes gold.

If no second annotator is available, the overlap sample is self-annotated at two separated time points (≥48 h apart) and the limitation is stated in the baseline report. A self-agreement number is weaker evidence than inter-annotator agreement and must never be reported as if it were the same thing.

#### 3.2 Rules that keep the gold set honest

1. **Queries are written before the retriever is run.** The query author may read the corpus, not the system's answers.
2. **All annotations are blind to configuration.** The annotator sees the question, the answer, and the cited evidence — never which model, chunker, or settings produced it.
3. **Adjudication is written down.** Every disagreement resolution is recorded with its reason, and the reasons feed the annotation guide.
4. **The guide changes only between corpus versions.** Silently relaxing a rubric mid-version is how a metric improves without the product improving.

#### 3.3 Agreement targets

| Measure | Target |
|---|---|
| Cohen's κ on CIT-2 labels (20% overlap) | ≥ 0.70 |
| Cohen's κ on CIT-3/CIT-4 sentence labels | ≥ 0.70 |
| Query-gold span agreement, per span | ≥ 0.80 |

If κ is below 0.70, the rubric — not the annotator — is assumed to be the problem. The guide is rewritten and the sample re-annotated before any baseline is published. A metric with unverified agreement is not a metric.

### 4. Splits and held-out discipline

Queries are split **60/40 by query, stratified by stratum**: 30 dev, 20 held-out.

- The dev split is used freely during development and tuning.
- The held-out split is run only at a milestone gate (G4, MVP-1 exit, MVP-2 exit) and at most once per milestone.
- Both splits and their answers are committed. This is not a competition; the control is not secrecy but **counting**: every results file records which split was used, and the baseline report records the cumulative number of held-out runs to date.

A held-out set that has been run twenty times is a dev set. Recording the count is what makes that visible.

### 5. Judges

**Human judgement is the only source of truth for gate decisions in MVP-0.**

A pinned small LLM judge may be used as a cheap regression signal, subject to all of the following:

1. It runs with temperature 0, a pinned prompt, and a pinned model digest, all recorded in the result file as `judge_model`, `judge_prompt_sha256`.
2. It reaches Cohen's κ ≥ 0.70 against human labels on the 20% overlap sample before it is used as a CI signal at all.
3. It can fail a build (regression signal) but cannot pass a gate. A gate needs human numbers.
4. Its scores are reported in a separate row and are never averaged with human scores.

The same rule applies to NLI-based faithfulness models: useful for scale, never the deciding vote at a gate in MVP-0.

### 6. Harness, storage, and CI

#### 6.1 Layout

```text
eval/
  corpus/v1/
    synthetic/            # generated, reproducible from seed
    public/               # redistributable documents
    MANIFEST.json         # url, licence, sha256, slice, language, format
  gold/v1/
    claims.jsonl
    queries-dev.jsonl
    queries-heldout.jsonl
    contradictions.jsonl  # MVP-2
  harness/                # Python package `indexa_eval`
docs/eval/
  annotation-guide.md
  baselines/YYYY-MM-DD-<label>.md
```

Raw run outputs go to `eval/runs/` and are gitignored; committed baselines are the Markdown report plus its summary JSON.

#### 6.2 Dependency direction

`indexa_eval` may import the product; the product must never import `indexa_eval`. The eval package is not shipped in the sidecar and is excluded from the PyInstaller spec. Importing the harness into the runtime would let evaluation-only code paths reach users.

The harness drives the product through the same application services the HTTP API calls — not through a parallel implementation — so the thing measured is the thing shipped. An HTTP smoke mode runs the same suites against a live core for end-to-end latency and citation resolvability.

#### 6.3 CI

| Job | Trigger | Contents |
|---|---|---|
| `eval-metrics` | Every pull request | Metric unit tests on tiny golden fixtures with a stub retriever. No model download. Must run in under two minutes. |
| `eval-retrieval` | Manual dispatch and pre-gate | RET-1/2/3 on the dev split with the pinned embedding model. CPU-only. |
| `eval-answers` | Local only | CIT-1..CIT-5b with the default local answer model. Needs model weights; too slow and too large for hosted CI. |

The acceptance criterion from issue #7 — "citation metrics are computed by the same code used in CI" — is satisfied by construction: `eval-metrics` imports the same scoring functions that the answer suite uses, and the fixture test pins their behaviour.

#### 6.4 Determinism

Every results file records: corpus version, gold version, harness commit, Python and library versions, embedding model digest, answer model digest, judge model digest and prompt hash, seeds, and hardware fingerprint. Reruns of the same configuration must reproduce RET-1/2/3 exactly; CIT metrics are expected to vary with model nondeterminism and are reported with variance over three runs.

### 7. Thresholds

#### 7.1 MVP-0 classes

| Class | Meaning | Metrics |
|---|---|---|
| **Hard gate** | Deterministic or near-deterministic correctness. Fails the build outright. | CIT-1, CIT-5, CIT-5b, and the KB-isolation canaries |
| **Ship target** | A number fixed now, because it does not depend on an unmeasured model choice. | CIT-2, CIT-3, CIT-4 |
| **Baseline** | Cannot be set honestly before the first measurement. Run 1 defines the floor. | RET-1, RET-2, RET-3, LAT-*, RES-* |

#### 7.2 Values

| ID | Metric | MVP-0 rule |
|---|---|---|
| CIT-1 | Citation resolvability | **100%** — hard gate |
| CIT-5 | Abstention accuracy | **≥0.80** — hard gate |
| CIT-5b | False abstention rate | **≤0.10** — hard gate |
| CIT-2 | Citation accuracy (micro) | **≥0.90** — ship target |
| CIT-3 | Citation completeness | **≥0.95** — ship target |
| CIT-4 | Faithfulness | **≥0.90** — ship target |
| RET-1 | Recall@10 | Baseline on run 1; floor set by §7.3 |
| RET-2 | nDCG@10 | Baseline; reported alongside RET-1 |
| LAT-1 | Retrieval P95 | Keep the ≤800 ms budget from Engineering Process §5 |
| LAT-2 | Answer P95 | Baseline on run 1; absolute target set at G4 |
| RES-1 | Peak RSS | Baseline on run 1; must stay within the S10 envelope plus models |

LAT-2 is measured, not fixed, because the default answer model and its runtime are not chosen yet (S4/S5 cover the embedding and reranker side; the LLM choice is still open). Setting a number now would be a guess dressed as a decision.

#### 7.3 The first-run rule

"Measure first, then set the threshold" is correct, and it is also how thresholds quietly disappear. Three rules prevent that:

1. **Run 1 publishes a baseline report** for every metric in §7.2, on the dev split, with confidence intervals.
2. **The regression floor is set from run 1:** `floor = run1 − max(2 percentage points, paired-bootstrap 95% CI half-width)`. Any later run below the floor fails `eval-retrieval`. The floor is stored in `docs/eval/baselines/` and raised — never lowered — when a new best result is recorded.
3. **A missed ship target cannot be waived silently.** If run 1 misses CIT-2, CIT-3, or CIT-4, G4 does not close unless the product owner records the number, the cause, and a plan in the G4 evidence. The default is to miss the target at G4 and keep working, not to rewrite the target.

#### 7.4 Statistics

With 50 queries, the 95% confidence interval on RET-1 is roughly ±0.12 at a point estimate of 0.75. **A one- or two-point difference between runs is noise.** Comparisons between configurations use a **paired bootstrap over queries (10,000 resamples)**, and a difference is only reported as real when the paired interval excludes zero. Ranges are reported with every point estimate; a bare number without an interval is not accepted in a gate report.

### 8. What is out of scope for MVP-0

- Office, URL, and image documents (parsers do not exist yet — ADR-009).
- Claim extraction and contradiction metrics as gates (defined above, gated at MVP-1 and MVP-2).
- Cross-document synthesis quality (MVP-2; needs a human rating rubric that would be guesswork before the feature exists).
- Long-conversation and multi-turn quality (MVP-0 is single-turn).
- Adversarial and prompt-injection corpora — a separate security test suite, tracked under the security gate in Engineering Process §7, not under retrieval quality.

## Rationale

- **Fixed definitions before implementation.** The expensive failure is a metric that is defined after the thing it measures, by whoever wrote that thing.
- **One gold set, two uses.** Annotated claim spans serve retrieval now and claim extraction later. This halves annotation cost and removes a class of "the two gold sets disagree" bugs.
- **A private slice.** Synthetic documents have clean spans and public documents have clean layout; neither predicts a user's real drive. Ten private documents catch corpus-specific illusions cheaply.
- **Strata that separate the retrieval legs.** Q3 and Q4 exist so that hybrid retrieval is justified by evidence rather than by fashion.
- **Hard gates versus ship targets versus baselines.** Deterministic invariants (citation resolvability, abstention) can be gated on day one. Quality that depends on an unmeasured model cannot; pretending otherwise produces either a fake target or no target.
- **Human-first judging.** LLM judges are cheap and unstable. Letting one decide a gate would make the gate a measurement of the judge.
- **Counting held-out runs.** The realistic threat on a solo project is self-deception, not leakage. A visible counter is the cheapest defence.

## Alternatives considered

**One large corpus with no slices.** Simpler to build, but loses the ability to say *which* slice a regression came from. A synthetic-only corpus flatters the parser; a public-only corpus flatters retrieval on clean prose.

**No committed corpus; evaluate on the developer's own files.** Cheapest, and closest to reality — but unreproducible, unreviewable, and it leaks personal data into a package that may one day be a benchmark. Rejected as the primary corpus; kept as the private slice with content excluded.

**Define metrics after the first implementation.** Rejected for the reason in Rationale: the definition would be fitted to the implementation.

**Use an off-the-shelf RAG benchmark (e.g. a public QA set).** Fast, but measures someone else's documents in someone else's language mix. Useful later as an external reference point; it cannot be the internal regression suite because it does not exercise our parsers, our identity chain, or our citation anchors.

**LLM-as-judge only, no human labels.** Would let the suite run on every commit. Rejected for MVP-0 gates: without a human-verified κ, the judge's score is unvalidated. Kept as the cheap regression signal in §5.

**Absolute thresholds everywhere from day one.** Would look decisive and would be wrong for every latency and retrieval number whose hardware and model are not yet fixed.

## Consequences

### Positive

- Any two runs on the same corpus version are comparable.
- Citation failure modes are separable: wrong citation (CIT-2), missing citation (CIT-3), ungrounded answer (CIT-4).
- Hybrid retrieval can be justified or rejected with evidence from Q3 versus Q4.
- The G4 gate has both hard invariants and quality numbers, and the quality numbers cannot be quietly renegotiated.
- Annotation cost stays bounded: 50 queries, 150 claims, one guide.

### Negative

- Annotation is real work for a solo product owner: roughly 15–25 hours for corpus v1 plus the guide.
- The 60-document corpus is small; RET-1 has a wide confidence interval and cannot resolve small improvements. Growing it is the fix, and growing it means a corpus `v2` and re-baselining everything.
- A private slice cannot be peer-reviewed, so its numbers carry less evidential weight than the public slices.
- The 20% overlap requirement depends on finding a second annotator at each gate; if none is found, the agreement evidence is weaker and must be labelled as such.
- Committing gold answers makes it possible for a future contributor to overfit deliberately. The held-out run counter makes that visible after the fact, not impossible.
- Maintaining a seeded generator that emits ground-truth spans is extra code to keep working as the parser changes.

## Verification

1. `eval/gold/v1/` parses against a schema; every gold span lies inside its document's extraction and its `quote_hash` matches.
2. The metric unit tests in `eval-metrics` run on every pull request and pin RET-1, CIT-2, CIT-3, and CIT-4 against hand-computed fixture values.
3. A full run on the dev split records every field listed in §6.4 and reproduces RET-1/2/3 exactly on a rerun.
4. The first baseline report exists at `docs/eval/baselines/` with confidence intervals, the hardware fingerprint, and the count of held-out runs.
5. The 20% overlap sample has a recorded κ per §3.3 before any baseline is published.
6. The product's dependency graph contains no edge to `indexa_eval`, and the PyInstaller spec excludes it.

## Open questions

1. Which embedding model digest and ONNX build the retrieval suite pins — resolved by spike S4 before the first baseline.
2. Whether the default answer model is a local Ollama model or a bundled runtime — this decides what LAT-2 means and is resolved before G4.
3. Whether the private slice stays at ten documents or grows once real user testing starts; ten is enough to detect a gross corpus illusion, not enough to model a real drive.
4. Who the external second annotator is for G4, and whether they can be found at all.
5. Whether public benchmark results (an external QA set) should be reported alongside internal numbers as a credibility signal for a public repository.
6. How the evaluation suite handles the Server Edition, where a tenant and multiple principals exist and a query may span granted KBs — deferred until that edition starts.

## Approval

Accepted on 2026-12-02 by the product owner in issue #7. The definitions in §2, the annotation rules in §3, the split discipline in §4, and the thresholds in §7 are binding for MVP-0. Changing any of them requires a superseding ADR or a new corpus version.
