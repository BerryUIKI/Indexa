# ADR-016: Gold Versioning and the Public-Slice Annotations

- **Status:** Accepted (approved 2026-12-08)
- **Date:** 2026-12-08
- **Issue:** [#7](https://github.com/BerryUIKI/Indexa/issues/7) (gold delivery), [#9](https://github.com/BerryUIKI/Indexa/issues/9) (G2/G4 gates)
- **Related:** ADR-011 (evaluation baseline, §1.2, §1.3, §1.4), ADR-009 (the parsing stack the PDF spans wait on)

## Context

ADR-011 §1.2 and §1.3 define the gold set as 150 claims and 50 queries, and §1.4
freezes it: a corpus is never edited in place, and changing any annotation
creates a new version. In practice gold `v1` carries no public-slice annotation
at all — every span is anchored in the synthetic documents — so the twenty
public documents are corpus content that no metric can score. Recall and
citation accuracy are measured only against generated prose, which is exactly
the illusion ADR-011 §7 wants the real slices to catch.

Two facts constrain the fix:

1. **Dense text is required.** A gold span is a pair of character offsets into a
   document's extraction text with the SHA-256 of that substring. PDFs have no
   committed extraction text until the parsing stack from ADR-009 runs, so
   fifteen of the twenty public documents cannot be annotated today. The five
   redistributable Rust book chapters are Markdown and can be.
2. **The frozen numbers are load-bearing.** The synthetic generator emits the
   claims and queries that gold `v1` contains, and the harness refuses a gold
   set whose counts differ from the targets. The synthetic slice must keep its
   own shape while the gold set grows.

## Decision

1. **Annotations are versioned separately from the documents.** The documents,
   their paths, and their SHA-256 are unchanged, so `eval/corpus/v1` stays as it
   is and the annotated set lands as `eval/gold/v2`. A new corpus version is
   created only when a document changes. §1.4's "never edit in place" is honoured
   by never rewriting `eval/gold/v1`; the harness reads `GOLD_VERSION`, and a run
   file records corpus and gold versions independently.
2. **Gold `v2` adds 25 claims and 10 queries, all anchored in the five Markdown
   chapters.** The claims are single-assertion spans in the prose; the queries
   are five Q1 (single-document lookup) and five Q2 (multi-document aggregation)
   so that the new material exercises recall and cross-document retrieval rather
   than one lookup pattern.
3. **The stratified 60/40 split stays exact.** Q1 grows to 20 (12 dev, 8 held
   out) and Q2 to 15 (9 dev, 6 held out); Q3, Q4, and Q5 keep their v1 counts.
   The gold set is 60 queries: 36 dev, 24 held out.
4. **The synthetic slice is untouched.** Its own targets are now named
   `TARGET_*_SYNTHETIC` in `gold.py`, and the generator is checked against those
   rather than against the merged gold totals.
5. **The PDF annotations wait for G4.** When the reference extraction exists for
   the fifteen PDFs, they land as gold `v3` with the same rules; nothing in this
   decision assumes they can be skipped.

## Consequences

- Public Chinese prose now appears in retrieval and citation scoring, which the
  corpus needed: 17 of the 50 documents are Chinese and, until this change, none
  of them carried gold spans.
- The baseline must name gold `v2`. No baseline is published yet, so nothing is
  invalidated — the first baseline measured from here on is a `v2` baseline.
  ADR-011 §1.3's "50 queries" describes `v1`; the current set is 60, and its
  sampling error is slightly tighter than the ±0.12 stated for 50.
- Two gold directories coexist. `eval/gold/v1` is the synthetic-only set that
  the generator writes; `eval/gold/v2` is what the harness reads. Removing `v1`
  would break the generator's own output check, so it stays as a frozen artefact.
- Fifteen PDFs still score nothing. That gap closes at G4, not here.

## Alternatives considered

**Add the annotations to gold `v1` in place.** Forbidden by §1.4, and it would
silently change a set that any early experiment already refers to.

**Wait for the parser and annotate all twenty at once.** Cleaner, but it defers
every public-slice measurement into G4 and leaves the citation metrics with no
real Chinese text for another milestone.

**Re-anchor existing synthetic queries onto public documents.** It would keep
the count at 50 while destroying the synthetic slice's guarantees: Q3 depends on
identifiers that exist in exactly one generated document, and Q4 on verbatim
control of paraphrase overlap.
