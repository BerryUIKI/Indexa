# ADR-009: Parsing Stack for MVP-0

- **Status:** Accepted (approved 2026-12-01)
- **Date:** 2026-12-01
- **Issues:** [#5](https://github.com/BerryUIKI/Indexa/issues/5), [#12](https://github.com/BerryUIKI/Indexa/issues/12)
- **Related:** [S1 spike](../spikes/s1-parsing/README.md)

## Context

MVP-0 ingests text-based PDF, Markdown, and plain text. MVP-1 adds Office formats
and URLs. Two parsing approaches were evaluated in S1 on a 100-document synthetic
corpus with known ground truth:

- **Specialized parsers:** `pdfplumber`, `python-docx`, `openpyxl`, `python-pptx`.
- **Docling:** the default `DocumentConverter` pipeline with layout and table
  models.

Both stacks extracted the synthetic corpus with 100% text and table recall. The
difference was cost:

| Metric | Specialized | Docling |
|---|---|---|
| Install footprint | 97 MB | ~2.1 GB (1.5 GB venv + 598 MB models) |
| PDF | 24 ms/page | 5,631 ms/page |
| Peak RSS | 91 MB | 1,119 MB |
| First document | 0.02 s | 122 s |

The synthetic corpus is simple: born-digital, single-column, ASCII, no merged
cells, no scans. It does not demonstrate Docling's advantage on complex layouts,
and it does not excuse its cost for MVP-0.

## Decision

1. **MVP-0 uses specialized parsers:**
   - PDF: `pdfplumber` for text and simple tables.
   - DOCX: `python-docx`.
   - XLSX: `openpyxl`.
   - PPTX: `python-pptx`.
   - Markdown and plain text: direct read.
2. **Docling is not bundled in the MVP-0 installer.** It exceeds the install and
   latency budgets and has no measured quality advantage on the MVP-0 corpus.
3. **A `DocumentParser` interface is defined**, with a format-detection router.
   Docling can be added later as an optional, on-demand high-fidelity parser
   without changing the ingestion pipeline.
4. **LlamaIndex is not adopted as the parsing or orchestration core for MVP-0.**
   Direct parsing plus Qdrant keeps span-level citations under our control and
   avoids an additional dependency. If LlamaIndex is considered later for
   connectors or evaluation, spike S1b must run first.
5. **Complex tables and OCR are out of MVP-0 scope.** They are an MVP-1 topic and
   require a real-world corpus before Docling or an OCR engine is adopted.

## Rationale

- MVP-0 must prove the ingestion-to-citation loop; parser cost directly affects
  import throughput and installer size.
- Specialized parsers are 200x faster on PDF pages and use about 2% of the disk
  and 8% of the memory in this test.
- The quality comparison is a tie on the synthetic corpus; choosing the cheaper
  stack does not trade away measured quality.
- Docling's advantage is layout and OCR, which the MVP-0 scope does not require
  and which the current corpus cannot evaluate.
- A parser interface preserves the option to add Docling without reworking
  ingestion, chunking, or citation anchors.

## Alternatives considered

**Docling as the default parser.** Rejected for MVP-0 because of the 2.1 GB
footprint, 5.6 s/page PDF cost, 122 s cold start, and the absence of a measured
quality benefit on the MVP-0 corpus. Revisit with a real-world layout-heavy
corpus in MVP-1.

**Docling plus specialized parsers in the base installer.** Rejected for MVP-0:
the installer would carry the full cost even though most documents do not need
it.

**LlamaIndex for ingestion and parsing orchestration.** Rejected for MVP-0:
it adds a dependency and abstraction layer without a required capability, and it
can obscure the `chunk → span` mapping that citation anchors depend on. S1b is
deferred.

## Consequences

### Positive

- The MVP-0 installer stays small and fast.
- Import throughput is dominated by embedding and indexing, not parsing.
- The ingestion pipeline keeps direct control of text, offsets, page maps, and
  tables, which supports ADR-006 citation anchors.
- A parser interface allows a later high-fidelity path.

### Negative

- Complex PDFs, merged tables, and scans will parse poorly or fail in MVP-0.
- Docling's quality on real-world layouts remains unmeasured.
- A future Docling integration must handle model download, licensing, packaging,
  and process isolation.

## Verification

- S1 measured 100% text and table recall for both stacks on the synthetic
  corpus.
- Specialized parsers met the ≤2 s/page budget (24 ms/page); Docling did not
  (5,631 ms/page).
- Docling exceeded the ≤1.5 GB install budget (~2.1 GB).

## Open questions

1. Which real-world PDF corpus should be used for the MVP-1 parsing spike?
2. Is OCR required in MVP-1, or can scanned PDFs be explicitly unsupported?
3. Should Docling run in-process or in a separate worker process to contain its
   memory footprint?
4. How should models be distributed: bundled, downloaded on first use, or
   provided by the user?

## Approval

Accepted on 2026-12-01, following S1 results and the product owner's direction to
continue the G2 sequence. This decision is binding for MVP-0; any change requires
a superseding ADR.
