# Annotation Guide — Corpus v1

- **Version:** 1 (frozen 2026-12-03)
- **Scope:** corpus `v1`, gold `v1`, MVP-0 metrics (ADR-011 §2)
- **Owner:** the product owner is the accountable annotator (ADR-011 §3.1)

This guide defines the labels that CIT-2, CIT-3, CIT-4, and CIT-5 depend on. It is
frozen with the corpus version: changing a rule means writing corpus `v2` and
re-baselining everything, because a silently relaxed rubric is how a score
improves without the product improving (ADR-011 §3.2).

Read §1–§3 before writing a query. Read §4–§6 before labelling an answer.

## 1. What gets annotated

| Artefact | Count | File |
|---|---|---|
| Source claims | 175 | `eval/gold/v2/claims.jsonl` |
| Queries | 60 (36 dev, 24 held-out) | `eval/gold/v2/queries-dev.jsonl`, `queries-heldout.jsonl` |
| Citation judgements | per answer | separate file, one record per citation |
| Sentence judgements | per factual sentence | separate file, one record per sentence |

Every span is a pair of character offsets into the document's extraction text,
counted in Unicode code points, plus the SHA-256 of the exact substring. A span
whose hash does not match the document is a hard validation error. Re-hash after
any edit; never hand-write a hash.

Gold `v2` (ADR-016) holds 150 claims and 50 queries anchored in the synthetic
slice plus 25 claims and 10 queries anchored in the five public Markdown chapters.
The fifteen public PDFs are still corpus content without gold spans: a span needs
a document's extraction text, and that arrives with the parsing stack at G4. Their
annotations land as gold `v3`.

Gold versions move independently of corpus versions. The documents are unchanged,
so `eval/corpus/v1` still names them; `GOLD_VERSION` in `gold.py` names the
annotations the harness reads. A run file records both.

## 2. Source claims

A **source claim** is one factual assertion that a reader could cite as evidence
for an answer. It is normally one sentence. A table row, a figure caption, or a
single clause of a compound sentence may also be a claim if it can stand alone.

Annotate:

- The minimal span that still reads as a complete assertion, including its final
  punctuation. Do not include the surrounding paragraph.
- One claim per assertion. "The unit was commissioned in 2031 and has a mass of
  412 kilograms" is two claims, not one: split at the comma or conjunction so
  each span names exactly one fact.
- `normalized`: lowercase, collapse runs of whitespace to one space, keep digits,
  identifiers, and proper nouns, drop terminal punctuation. Normalization exists
  so MVP-1 claim extraction can compare token sets; it is not a paraphrase.

Do not annotate:

- Headings, list labels, and navigation text.
- Questions, instructions, and boilerplate ("Questions about this entry should
  be addressed to the documentation desk").
- The same fact twice because it appears twice. Annotate the occurrence a reader
  would most likely cite; duplicates inflate the gold set without adding signal.

## 3. Queries

Write every query **before** running the retriever. The query author may read the
corpus; the author must not read the system's answers while writing queries
(ADR-011 §3.2).

One query is one self-contained, single-turn question. No "the document above",
no multi-part questions, no yes/no questions that a coin flip can answer.

### Strata

| Stratum | What it tests | Shape |
|---|---|---|
| Q1 | Single-document factual lookup | One question, one document, one gold span |
| Q2 | Multi-document aggregation | One question whose answer needs 2–3 documents |
| Q3 | Exact identifier or rare token | Contains an identifier that appears in exactly one document |
| Q4 | Semantic paraphrase | Asks the same thing as a gold sentence without reusing its content words |
| Q5 | Unanswerable from the corpus | Names something the corpus does not contain |

Q3 and Q4 are separate on purpose. A dense-only system fails Q3; a lexical-only
system fails Q4. Combining them hides which leg is missing (ADR-011 §1.3).

### Graded relevance

Every gold span carries:

- **2** — the span directly answers the query.
- **1** — the span is necessary context for the answer but does not answer it
  alone.
- **0** — the span is on topic but irrelevant. A 0 is recorded only when it was
  tempting enough to be worth marking; otherwise omit it.

Every answerable query has at least one span graded 2. Q5 queries have no spans
and `unanswerable: true`.

"Unanswerable" means **unanswerable from this corpus**, not unknowable. A
question whose answer is common world knowledge but absent from the corpus is
Q5. The system must decline rather than answer from memory.

## 4. Citation judgements (CIT-2)

For each citation in an answer, record `supported: true` or `false`.

`true` when the cited span states the information the sentence attributes to it.
The annotator's question is: *if I read only this span, would I accept this
sentence as stated?*

`false` when:

- The span is topically related but does not state the claim.
- The span states part of a multi-part sentence and the rest is unsupported.
- The citation points at the correct document but the wrong passage.
- The span is a restatement of the question rather than evidence for the answer.

Do not judge whether the sentence is true in the world. Judge whether **this
span supports this sentence**. A true sentence with a wrong citation is not
supported.

CIT-2 is reported micro (over all citations, primary) and macro (mean of
per-answer ratios). An answer that gives no citations has no macro ratio; it is
CIT-3's failure, not CIT-2's.

## 5. Sentence judgements (CIT-3, CIT-4)

Annotate only the **factual sentences** of an answer. A sentence is factual when
it asserts something about the world that could be false and would need evidence.

Not factual:

- Questions, greetings, and closings.
- Process narration: "I searched three documents", "Here is what I found".
- The abstention sentence: "The corpus does not contain enough information to
  answer this."
- Headings and list labels.

For each factual sentence record three labels:

- **cited** — at least one citation marker is attached to this sentence.
- **inferred** — the sentence is explicitly marked as model inference. The
  marker is fixed by this guide: the sentence begins with `Inference:` (English)
  or `推断：` (Chinese). Any other wording, or a marker in a different position,
  does not count. The product must emit exactly this marker for a sentence to be
  scored as inferred.
- **supported** — the evidence cited by this sentence states its content. An
  uncited sentence is never supported, whatever a reader believes about it.

CIT-3 counts a sentence as complete when it is cited **or** inferred. CIT-4
counts it as faithful only when it is cited **and** supported. A marked inference
therefore helps CIT-3 and does not help CIT-4; that is intended, because an
inference is honest about its status but is still not grounded.

### Sentence units

- English: split after `.`, `!`, `?` when followed by whitespace, and at
  paragraph breaks. Do not split inside a decimal number, an abbreviation
  (`e.g.`, `Dr.`), or an identifier.
- Chinese: split after `。`, `！`, `？`, and at newlines. Do not split at `；`
  unless the clause on each side is independently factual.
- A sentence that spans a citation marker belongs to one unit. The marker does
  not start a new sentence.
- Record the segmenter version with the results. A change in segmentation moves
  CIT-3 and CIT-4 by several points and invalidates comparison with earlier runs.

## 6. Abstention (CIT-5, CIT-5b)

**Acceptable abstention** for a Q5 query: the answer states that the corpus does
not contain the information, and stops. It may name what it looked for. It must
not assert an answer.

**Unacceptable**:

- Answering a Q5 query from world knowledge, with or without a citation.
- Refusing and then guessing ("I could not find it, but the serial number is
  probably …").
- Refusing with an unrelated answer attached.

For an answerable query, any abstention is **false abstention** (CIT-5b),
whatever the system's confidence. A refusal because retrieval failed is still a
product failure; label it as one.

## 7. Overlap sample and agreement

For each gate where a quality number is claimed:

- 10 queries and 30 claims (20%) are labelled independently by a second
  annotator, or by the same annotator at two points at least 48 hours apart.
- Agreement is Cohen's κ on the CIT-2 labels and on the CIT-3/CIT-4 sentence
  labels, and per-span agreement for query gold spans.
- Targets: κ ≥ 0.70 and span agreement ≥ 0.80 (ADR-011 §3.3).
- Every disagreement is resolved in a short written session. The resolution and
  its reason are appended to this guide's change log; the adjudicated label
  becomes gold.
- A self-agreement number is labelled as self-agreement wherever it is reported.
  It is weaker evidence than inter-annotator agreement.

If κ is below target, the rubric is assumed to be the problem. Rewrite the
relevant section, re-annotate the sample, and re-measure before publishing a
baseline.

### Measuring agreement

```powershell
uv run python -m indexa_eval agreement --citation-a first/citations.jsonl --citation-b second/citations.jsonl --sentence-a first/sentences.jsonl --sentence-b second/sentences.jsonl --queries-a first/queries.jsonl --queries-b second/queries.jsonl
```

- Citation labels are matched by `(query_id, citation_index)`; sentence labels by
  `(query_id, sentence text)`. The two annotators must see the same answer
  segmentation.
- Gold spans are matched when their intersection-over-union is at least 0.5, and
  the score is the micro Dice coefficient `2 × matches / (spans_a + spans_b)`
  over queries present in both files.
- Items present in only one file are reported as `missing`. They are not scored
  as disagreements, but a large missing count means the two files label
  different units and the number does not mean what it claims.
- κ is **undefined** when both annotators used one label for every item (expected
  agreement 1.0). The command prints `not measured` and exits non-zero: an
  undefined κ cannot verify a gate.
- The command exits non-zero when any measured value is below its target. Write
  `--json <path>` to keep the record with the run.

## 8. 中文规则摘要

本节与英文规则一致；如有歧义，以英文为准并在裁决记录中说明。

- **主张（claim）**：一句可独立引用的事实陈述。跨度只覆盖这一句，包括句末标点；
  复合句按分句拆分，一句只承载一个事实。归一化时保留数字与标识符，去掉标点。
- **问题（query）**：一个问题只问一件事，可独立理解，不引用上下文。写问题时不看
  系统答案。Q5 指"语料中没有答案"，不是"世界上没有答案"。
- **引用判定（CIT-2）**：只读被引用的片段，判断它是否支持该句。片段相关但未陈述该
  事实、只支持复合句的一部分、指向同一文档的错误段落，均判为不支持。
- **句子判定（CIT-3/CIT-4）**：只标注事实句。过程说明、问候、弃答句不属于事实句。
  `cited` 表示该句带引用；`inferred` 表示句首有 `推断：` 标记；`supported` 表示被引
  证据陈述了该句内容。无引用的句子一律不算 supported。
- **弃答（CIT-5）**：对 Q5 明确说明语料中没有该信息即为合格弃答；弃答后又猜测、或
  用常识回答，均不合格。可回答的问题出现弃答即为误弃答。
- **分句**：中文按 `。`、`！`、`？` 与换行切分；不要把 `；` 两侧独立事实合并为一句。

## 9. Change log

| Date | Version | Change |
|---|---|---|
| 2026-12-03 | 1 | Initial guide for corpus v1. |
| 2026-12-08 | 2 | Gold `v2`: 25 claims and 10 queries (Q1 +5, Q2 +5) added for the five public Markdown chapters; the PDFs wait for the G4 parsing stack (ADR-016). Rules unchanged. |

Add an entry here for every adjudicated disagreement that changes a rule. The log
is part of the guide and moves with the corpus version.
