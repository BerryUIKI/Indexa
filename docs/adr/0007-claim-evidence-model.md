# ADR-007: Claim–Evidence Model

- **Status:** Accepted (approved 2026-12-01)
- **Date:** 2026-12-01
- **Issue:** [#3](https://github.com/BerryUIKI/Indexa/issues/3)
- **Related:** ADR-006 (citation anchors), ADR-011 (evaluation), ADR-005 (history)

## Context

The product must distinguish three different things:

1. **Source facts and assertions.** What a document says, attributed to its author.
2. **AI synthesis and inference.** What Indexa concludes from one or more sources.
3. **User assertions.** What the user writes or edits.

The handoff requires that a generated answer must never imply that a source supports a claim when the relationship is only an AI inference. The §7 diagram, however, treats "AI Inference" as a peer of claims and evidence, and uses "Claim" for both source assertions and generated conclusions. That ambiguity would produce false citations and would make cross-document comparison and conflict detection impossible to define.

The system also needs to answer, for any conclusion:

- Which exact evidence supports or contradicts it?
- Which reasoning steps produced it?
- Which artifact version contains it?
- Which artifacts are affected when a source changes?

## Decision

Adopt a claim-first evidence model with explicit origin and typed links.

### Entities

| Entity | Responsibility | Key fields |
|---|---|---|
| `Claim` | A proposition with an immutable origin | `id`, `kb_id`, `origin`, `text`, `normalized_text`, `author_ref`, `confidence`, `temporal_scope` |
| `EvidenceSpan` | Immutable text range in an `Extraction` (ADR-006) | `id`, `kb_id`, `extraction_id`, `char_start`, `char_end`, `quote_hash` |
| `ClaimOccurrence` | Where a source claim appears | `claim_id`, `evidence_span_id` |
| `ClaimEvidenceSpan` | A claim supported by a span | `claim_id`, `evidence_span_id`, `relation`, `strength`, `basis`, `confidence`, `method_version` |
| `ClaimEvidenceClaim` | A claim supported by another claim | `claim_id`, `target_claim_id`, `relation`, `strength`, `basis`, `confidence`, `method_version` |
| `ClaimRelation` | Relation between two claims | `source_claim_id`, `target_claim_id`, `relation`, `confidence`, `method_version` |
| `InferenceStep` | Reasoning from premises to a conclusion | `conclusion_claim_id`, `premises`, `reasoning_text`, `model`, `prompt_version` |
| `ArtifactVersion` | Immutable research output | `artifact_id`, `version`, `content`, `created_by`, `created_at` |
| `ArtifactClaim` | A claim rendered in an artifact version | `artifact_version_id`, `claim_id`, `position`, `rendered_as` |
| `Verification` | Result of checking a claim-evidence pair | `claim_id`, `evidence_link_id`, `verdict`, `score`, `method_version` |

Two typed link tables (`ClaimEvidenceSpan`, `ClaimEvidenceClaim`) are used instead of one polymorphic evidence table, so that every link has a real composite foreign key and `kb_id` cannot diverge.

### Claim origins

| Origin | Who asserts it | Required provenance |
|---|---|---|
| `source` | A source author | At least one `ClaimOccurrence` pointing to an `EvidenceSpan` |
| `ai` | Indexa | Model and prompt version; at least one evidence link or an `InferenceStep` |
| `user` | The user | User identity and edit time; evidence optional |

Rules:

1. `origin` is immutable. Reclassifying a claim creates a new claim; it never mutates history.
2. A generated claim must never be presented as a source claim in the API, UI, or export.
3. A source claim is evidence that the author asserted something, not proof that the assertion is true. The UI must label it as a source assertion.
4. AI inference is not an evidence type. It is an `origin = ai` claim plus one or more `InferenceStep` rows.

### Relations

| Relation | Meaning |
|---|---|
| `supports` | The target supports the claim |
| `contradicts` | The target conflicts with the claim |
| `qualifies` | The target adds conditions, scope, or exceptions |
| `cites` | One claim cites another |
| `mentions` | Mentions without support or refutation |

Each link records:

- `strength`: `strong`, `moderate`, or `weak`
- `basis`: `explicit` (stated in the text) or `inferred` (model judgment)
- `confidence`: `0.0` to `1.0`
- `method_version`: the model, prompt, and rule version that produced the link

Three confidences are kept separate:

1. `extraction_confidence`: was the span read correctly?
2. `relation_confidence`: is the support or contradiction judgment reliable?
3. `claim_confidence`: is the proposition itself likely true?

They are never collapsed into a single score.

### No global canonicalization in the MVP

Each claim occurrence is its own `Claim`. Identical sentences in different documents are not automatically merged. A later `ClaimCluster` may group equivalent claims for cross-document comparison, but it must not rewrite the underlying claims or their evidence.

This avoids false merges and preserves attribution. Cross-document comparison uses relations between claims, not deduplication.

### Temporal and entity qualifiers

Contradictions are only meaningful when scope and entities are comparable:

- `temporal_scope` records time ranges such as "2024" or "as of 2025-Q3".
- `entity_refs` link claims to extracted entities so aliases can be resolved before comparison.
- Numeric values and units are normalized before comparison.
- Contradictions are **candidates** with confidence and method version. They are not asserted as fact; high-impact cases require user confirmation.

### Generation and verification

The answer pipeline has three stages:

```text
1. Generation
   Structured output: sections, claims, evidence references, optional inference steps.

2. Verification
   Structural: references exist, same KB, spans resolve, quote hash matches.
   Semantic: NLI or LLM judge checks whether the evidence supports the claim.

3. Rendering
   Render only verified citations. Mark or remove unsupported claims.
   Label AI inference explicitly.
```

Rules:

1. Citations come from structured fields, not from citation markers written in prose.
2. Every factual sentence has at least one evidence link or an explicit AI-inference label.
3. A claim whose evidence fails verification is marked unsupported, removed, or downgraded to speculation; it is never rendered as supported.
4. Multi-hop conclusions require at least one `InferenceStep`.
5. Verification results are stored in `Verification` for audit and regression tests.
6. Documents are untrusted data. Extracted text must be delimited and never treated as instructions (see the architecture review, §1.7).

### Artifacts and staleness

1. `ArtifactVersion` is immutable; user edits create a new version.
2. Claims are bound to the artifact version in which they were rendered.
3. When a source gains a newer `ContentVersion`, affected artifacts are marked `stale`; old citations still point to the original `Extraction`.
4. "Which artifacts are affected?" is answered by traversing
   `Source → ContentVersion → Extraction → EvidenceSpan → ClaimEvidence* → Claim → ArtifactClaim → ArtifactVersion`.
5. Deleting evidence or a version referenced by an artifact is blocked (`ON DELETE RESTRICT`) unless an impact analysis is acknowledged.

## Rationale

- Explicit origin prevents the most damaging failure mode: presenting AI inference as source support.
- Typed links make support, contradiction, and qualification queryable and testable.
- `InferenceStep` makes multi-hop reasoning auditable instead of opaque.
- Artifact versioning plus immutable evidence satisfies the "do not silently replace historical evidence" requirement.
- The model supports cross-document comparison and Deep Research without a later schema rewrite.

## Alternatives considered

**Inline citations only.** The model writes `[1]` next to sentences and the system stores references. Rejected: no claim identity, no relation types, no reasoning audit, and no basis for conflict detection.

**Ephemeral claims per answer.** Claims exist only while generating an answer. Rejected: artifacts must be versioned and re-evaluated when sources change; ephemeral claims cannot support impact analysis.

**Global claim canonicalization in the MVP.** Merge identical claims across documents into one entity. Rejected: false merges are hard to reverse and destroy attribution. Defer to a `ClaimCluster` layer.

**Treat AI inference as an evidence relation.** Rejected: it hides the distinction between what a source says and what the model concluded.

## Consequences

### Positive

- Every conclusion can be traced to evidence, reasoning, and artifact version.
- Conflict detection and cross-document comparison have a defined data model.
- Citation accuracy and completeness become measurable.
- Source updates can identify affected artifacts without rewriting history.

### Negative

- More tables and joins than a citation-only model.
- Structured generation and semantic verification add latency and model cost.
- Prompt and model versions must be recorded and maintained.
- Claim extraction timing (at ingestion or on demand) is still an open question and affects cost.

## Verification

1. A source claim has at least one occurrence; a generated claim has evidence or an inference step.
2. A generated claim is returned with `origin = ai` and never rendered as a source claim.
3. An unsupported citation fails verification and is not rendered as support.
4. A contradiction is stored as a candidate with confidence and method version.
5. Updating a source marks affected artifacts `stale` while old citations remain resolvable.
6. Deleting an extraction referenced by evidence is rejected.
7. Multi-hop conclusions have at least one `InferenceStep`.
8. Every published citation has a `Verification` record.

## Invariants

| ID | Invariant |
|---|---|
| C1 | Every AI claim records origin, model, and prompt version |
| C2 | Every source claim has at least one occurrence span |
| C3 | Evidence anchors to an immutable `Extraction` span |
| C4 | A generated claim is never presented as a source claim |
| C5 | Contradictions are explicit and never silently hidden |
| C6 | Multi-hop conclusions have `InferenceStep` rows |
| C7 | `ArtifactVersion` is immutable |
| C8 | Claim, evidence, and artifact share the same `kb_id` |
| C9 | Referenced evidence and versions cannot be deleted (`RESTRICT`) |
| C10 | Every published citation has a `Verification` record |

## Open questions

1. Should source claims be extracted at ingestion for every document, or on demand when a document enters a research workflow? The former improves cross-document features but adds cost.
2. What semantic verification method and threshold should be used: NLI model, LLM judge, or a combination?
3. When should `ClaimCluster` be introduced, and what similarity method should it use?
4. How much of the claim graph should the MVP UI expose: only citations, or an expandable evidence panel?
5. Should user-created claims be allowed to reference AI claims without evidence, and how should they be labelled?

## Approval

Accepted on 2026-12-01 by the product owner in issue #3. This decision is binding; changing it requires a superseding ADR.
