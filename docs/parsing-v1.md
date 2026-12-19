# Parsing v1

- **Status:** implemented 2026-12-19 on `main`
- **Decision:** [ADR-009](adr/0009-parsing-stack.md), [ADR-006](adr/0006-citation-anchors.md)
- **Contract:** `src/indexa/parsing/`
- **Schema:** `extractions` in [Schema v1](schema-v1.md), migration 0003

Parsing turns a `ContentVersion` into an immutable `Extraction`: the text a
citation anchor slices into, plus the page map, section tree, and tables the UI
needs. Markdown and plain text are read directly; text-based PDF is parsed with
`pdfplumber` (ADR-009). Docling, Office formats, OCR, and scanned PDFs are out of
MVP-0.

## Parser interface

`DocumentParser` (`src/indexa/parsing/base.py`) is the format-independent
boundary. A parser declares a name, version, and format; receives bytes; and
returns a `ParsedDocument` containing text plus deterministic metadata. The base
class applies resource limits and attaches the parser identity, `config_hash`,
`text_hash`, and `offset_encoding_version`.

| Parser | Name | Version | Input |
|---|---|---|---|
| Markdown | `markdown` | `1` | `.md`, `.markdown` |
| Plain text | `plaintext` | `1` | `.txt` |
| PDF | `pdfplumber` | installed `pdfplumber` version | `.pdf` |

The router (`src/indexa/parsing/router.py`) selects a parser from the filename
suffix. Any other suffix raises `ParseError` with reason `unsupported-format`
before bytes reach a parser.

## Deterministic output

- Text is UTF-8. A leading BOM is dropped and CRLF or lone CR becomes LF, so the
  same file parses the same on every platform. Nothing else is rewritten: a
  Markdown file's text is its source, and PDF page text is concatenated with
  `"\n\n"` between pages.
- Offsets are Unicode code points into the stored text
  (`offset_encoding_version = "unicode-code-point-v1"`). Python strings are
  code-point sequences, so anchor slicing needs no encoding arithmetic. CJK and
  emoji are covered by tests.
- `text_hash` is the lowercase SHA-256 hex digest of the UTF-8 encoded text.
- Page maps, section trees, and tables are serialised as canonical JSON (sorted
  keys, no incidental whitespace), so the stored strings are byte-identical for
  identical parses.
- `config_hash` is the SHA-256 of the canonical parser name, version, limits,
  offset encoding, and format-specific configuration. Re-parsing with a
  different parser or configuration therefore records a different hash.
- Parsing the same bytes twice with the same parser yields the same text and
  digest. A new extraction row is still created on each parse: ADR-006 treats
  re-parsing as a new immutable `Extraction`, retiring the previous current row
  while existing evidence stays bound to the old row.

## Extraction fields

| Field | Stored as | Meaning |
|---|---|---|
| `parser_name`, `parser_version` | text | Parser identity |
| `config_hash` | text | Parser configuration identity |
| `text` | text | Coordinate space for anchors |
| `text_hash` | text | SHA-256 of `text` |
| `offset_encoding_version` | text | `unicode-code-point-v1` |
| `page_map` | JSON | `[{"page": 1, "char_start": 0, "char_end": 120}]` |
| `sections_json` | JSON | `[{"title", "level", "char_start", "char_end", "parent"}]` |
| `tables_json` | JSON | `[{"page": 1, "rows": [["cell", "cell"]]}]` |

- **Page map** (PDF): one entry per page, 1-based page number, spans align to the
  exact page text in `text` (empty pages have equal start and end). Markdown and
  TXT have an empty page map.
- **Section tree** (Markdown): ATX headings outside fenced code blocks. A section
  starts at its heading line and ends where the next heading of the same or
  higher level starts, or at the end of the text. `parent` is the index of the
  enclosing section or `null`.
- **Tables** (PDF): `pdfplumber` tables per page, cells normalised to strings
  (missing cells become `""`). Complex merged cells and OCR are out of scope.

## Failures and limits

A document that cannot be parsed never produces an empty extraction. The parser
raises `ParseError` with a stable `reason`:

| Reason | Meaning |
|---|---|
| `unsupported-format` | Suffix is not Markdown, TXT, or PDF |
| `empty-document` | Empty/whitespace text, zero pages, or no content |
| `invalid-encoding` | Text file is not valid UTF-8 |
| `encrypted-pdf` | PDF is encrypted and cannot be read without a password |
| `scanned-pdf` | PDF opens but has no text layer (image-only scan) |
| `corrupt-pdf` | Malformed or unreadable PDF |
| `input-too-large` | Input exceeds `ParserLimits.max_input_bytes` (64 MiB) |
| `too-many-pages` | PDF exceeds `ParserLimits.max_pages` (2,000) |
| `output-too-large` | Extracted text exceeds `ParserLimits.max_text_chars` (20,000,000) |
| `source-unavailable` | Stored bytes or a linked source location cannot be read |
| `source-changed` | Linked file bytes no longer match the version hash |
| `content-mismatch` | Stored bytes no longer match the version hash |
| `unsupported-hash-algo` | ContentVersion hash algorithm is not `sha256` |

Limits are part of `config_hash`. Failure visibility in persisted job state
arrives with the jobs table in issue #16; until then a caller receives the typed
`ParseError` reason directly.

## Reading bytes and writing the extraction

`ParsingService` (`src/indexa/parsing/service.py`) is the transaction boundary.
Given a scope and a ContentVersion it:

1. reads bytes from the blob store when the version kept a copy (Managed storage
   or a Linked snapshot), decompressing snapshots and enforcing the size cap;
2. otherwise (Linked without a snapshot) reads a current SourceLocation and
   accepts it only when its SHA-256 still equals the ContentVersion hash;
3. parses through the router and, only after a successful parse, retires the
   previous current Extraction and inserts the new immutable row.

A failed parse leaves the previous current Extraction untouched. The
`extractions` table's trigger rejects every change except `is_current`, so no
code path can rewrite extraction text in place.

## Dependency

`pdfplumber>=0.11` is a direct runtime dependency (MIT). The licence gate
(`uv run python tools/check_dependencies.py`) and
[`THIRD_PARTY_NOTICES.md`](../THIRD_PARTY_NOTICES.md) record it; `uv.lock` pins
the exact parser and `pdfminer.six` versions that produce corpus digests.

## Not here yet

- Persisted parse jobs, retries, and job-state UI (issue #16).
- Indexing, chunks, and embeddings (issue #16).
- Office formats, URLs, OCR, and complex table layout (MVP-1; ADR-009).
