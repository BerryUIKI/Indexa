# ADR-006: Citation Anchors and Versioning

- **Status:** Accepted (approved 2026-12-01)
- **Date:** 2026-12-01
- **Issue:** [#2](https://github.com/BerryUIKI/Indexa/issues/2)
- **Related:** ADR-004 (identity chain), ADR-005 (linked history), ADR-007 (Claim–Evidence)

## Context

Citations must remain resolvable after:

- re-chunking with a different chunk size or strategy
- re-indexing with a different embedding model
- re-parsing with a newer parser version
- the source file being renamed, moved, changed, or deleted

Chunk IDs are derived and unstable. Page numbers depend on the parser and are not comparable across parser versions. A citation model based on either would break whenever the pipeline changes.

The handoff's §7 lists "paragraph or chunk reference" as an evidence field. That is insufficient for a system whose core promise is traceability.

## Decision

Adopt **span anchors over immutable Extractions**.

### Anchor definition

```text
EvidenceAnchor = (
  extraction_id,      -- immutable parse of a ContentVersion
  char_start,         -- Unicode scalar value offset into the extraction text
  char_end,           -- exclusive
  quote_hash,         -- hash of the exact quoted text
  page_start,         -- optional display metadata
  page_end,           -- optional display metadata
  section_path        -- optional display metadata
)
```

Rules:

1. `extraction_id` is the anchor's identity. It never changes.
2. `char_start` and `char_end` are **Unicode scalar value (code point) offsets** into the stored extraction text. The text is stored as UTF-8; offsets are not byte offsets and not UTF-16 code units. The extraction records an `offset_encoding_version` so future changes are explicit.
3. `quote_hash` is computed over the exact text slice using a recorded hash algorithm. It detects corruption or accidental text drift.
4. `page_start`, `page_end`, and `section_path` come from the extraction's page map and section tree. They are display metadata, not identity.
5. A `Chunk` is a retrieval unit only. No evidence, claim, or artifact references `chunk_id`.
6. A citation resolves through:
   `ArtifactVersion → ArtifactClaim → Claim → EvidenceLink → EvidenceAnchor → Extraction → ContentVersion → Source`.
   Every step must belong to the same `kb_id`.

### Re-parsing

1. Re-parsing creates a new `Extraction` for the same `ContentVersion`.
2. Existing evidence continues to point at the old `Extraction`; it is not remapped.
3. New answers and new evidence use the new `Extraction` once it is marked current.
4. The UI may show "re-processed" and offer a side-by-side view; it must not silently rewrite history.

### Re-indexing

1. Changing the embedding model, dimensions, or chunker creates a new `IndexGeneration`.
2. Chunks and vectors are rebuilt within the new generation.
3. Citations are unaffected because they do not reference chunks or vectors.
4. The old generation is retained until the new one passes verification and rollback is no longer required.

### Deletion

1. An `Extraction` referenced by evidence cannot be deleted (`ON DELETE RESTRICT`).
2. Purging a version requires impact analysis and explicit user confirmation (ADR-005).
3. If a stored extraction is missing or corrupted, the citation is marked **invalid**, never silently redirected to newer text.

## Rationale

- Character offsets inside an immutable extraction are stable across chunking and embedding changes.
- `quote_hash` detects drift and corruption cheaply.
- Page and section are useful to humans but parser-dependent, so they are display metadata.
- The model decouples three changes that would otherwise be conflated: content, parsing, and indexing.

## Alternatives considered

**Chunk IDs.** Rejected. Chunk boundaries change with every chunker or size adjustment; citations would break on re-index.

**Page and section only.** Rejected. Page numbers are parser-dependent, and section paths are not precise enough for a quote.

**Raw quote text only.** Rejected. Repeated quotes are ambiguous without an offset; matching by text alone is fragile.

**Byte offsets into UTF-8.** Rejected as the canonical unit because multi-byte characters make UI selection and cross-language handling error-prone. Code-point offsets with a recorded encoding version are simpler to validate.

## Consequences

### Positive

- Citations survive re-chunking, re-embedding, and parser upgrades.
- Exact highlighting is possible without re-searching the document.
- The same anchor model works for PDFs, Markdown, Office files, and future formats.

### Negative

- Every cited version must retain its `Extraction` (ADR-005), which costs storage.
- Re-parsing produces a second extraction; the system must define which one is "current" and communicate it.
- Code-point offset handling requires care in the UI and in any language that uses UTF-16 internally.

## Verification

1. Resolve an anchor and compare the extracted slice with `quote_hash`; it matches.
2. Re-chunk with a different size; existing citations still resolve to the same text.
3. Change the embedding model and rebuild the index; citations are unchanged.
4. Re-parse with a newer parser; old citations still point to the old extraction, and new evidence points to the new one.
5. Corrupt the extraction text; the citation is flagged invalid rather than redirected.
6. Attempt to delete an extraction referenced by evidence; the database rejects it.
7. Verify offsets across multi-byte characters (CJK, emoji) by selecting and resolving a span.

## Open questions

1. Should the UI expose the extraction version (for example "read by parser v3") or hide it behind a details panel?
2. When a re-parse produces better text, should Indexa offer to migrate citations after user confirmation, or keep them permanently bound to the original extraction?
3. What is the maximum span length for a single evidence anchor? Very long spans complicate highlighting and verification.
4. Should `section_path` be normalized across parsers, or stored as a per-extraction structure?

## Approval

Accepted on 2026-12-01 by the product owner in issue #2. This decision is binding; changing it requires a superseding ADR.
