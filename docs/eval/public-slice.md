# The Public Slice

Twenty real documents that are redistributable: ten English government and
standards publications, five of them PDFs with figures and tables, and five
Chinese chapters of a technical book. They give the corpus real prose, real
layout, and real Chinese text, which the seeded synthetic slice cannot.

The authoritative list is [`eval/corpus/v1/public/SOURCES.json`](../../eval/corpus/v1/public/SOURCES.json).
Every entry records the title, source URL, licence, language, format, and the
SHA-256 of the exact bytes committed.

## Composition

| Source | Documents | Format | Language | Licence |
|---|---|---|---|---|
| IETF RFC 9110, HTTP Semantics | 1 | PDF | en | IETF Trust Legal Provisions (BCP 78) |
| NIST IR 7298r3 and SP 800-61r3 / 800-207 / 800-63B-4 | 4 | PDF | en | Public domain in the United States (17 U.S.C. §105) |
| CDC *Morbidity and Mortality Weekly Report*, vols. 73–74 | 10 | PDF | en | Public domain in the United States (17 U.S.C. §105) |
| *The Rust Programming Language*, Chinese translation (rust-lang-cn/book-cn) | 5 | Markdown | zh | Apache License 2.0 |

Totals: 15 PDF, 5 Markdown; 15 English, 5 Chinese. Together with the synthetic
slice the corpus is now 50 documents, 25 Markdown, 10 TXT, and 15 PDF. The
private slice supplies the remaining 10 documents and must be all PDF to reach
the 25-PDF target.

## Why these sources

- **Redistributable.** Each licence allows unmodified republication, or
  republication with attribution. Nothing here is a third-party copyrighted
  business document.
- **Text-extractable.** Every PDF was checked with `pdftotext`; none is a scan.
  The smallest has 2,511 words and the largest 59,338, over 4–129 pages.
- **Stable URLs.** The source URL in `SOURCES.json` resolves to the same
  document without a session or a redirect chain that changes content.
- **Different shapes.** RFC 9110 is 114 pages of dense prose; the NIST
  publications have figures and numbered sections; the MMWR issues have tables
  and boxed callouts; the Chinese chapters are Markdown with code blocks.

## What was modified

The five Chinese Markdown files each began with a `##` section heading because
the book carries its chapter title in a separate table of contents. The first
heading was promoted to `#` so each file is a well-formed document. Nothing else
was changed in any public file; the PDFs are byte-identical to the download.

That modification is recorded in each source entry's `licence` field. Under
Apache-2.0 the change is permitted; the attribution stays with the source URL.

## Keeping it honest

`SOURCES.json` is a lockfile as well as a record:

```powershell
uv run python -m indexa_eval public --check
```

fails if a committed file no longer hashes to the value in `SOURCES.json` or the
manifest. `python -m indexa_eval validate` also checks every committed file's
digest against the manifest, so a hand-edited document cannot pass silently.

When a document is replaced or a source is added, edit `SOURCES.json`, run
`python -m indexa_eval public`, and commit the file and the manifest together.
A changed public document is a corpus change; if the corpus is already frozen as
`v1`, that means `v2`.

## Gold spans

The five Markdown chapters carry gold spans: 25 claims and 10 queries (gold
`v2`, [ADR-016](../adr/0016-gold-versioning-public-annotations.md)). Every query
names a span in one of these chapters, and each of the five aggregation queries
needs two chapters at once, so the public slice now contributes to recall and
citation accuracy for Chinese prose.

The fifteen PDFs do not. A gold span is a character range into a document's
extraction text with the hash of that substring, and no extraction text is
committed for a PDF until the parsing stack from [ADR-009](../adr/0009-parsing-stack.md)
runs at G4. Their annotations land as gold `v3`; until then they act as corpus
content and retrieval distractors only.

## Language mix

The corpus after this slice is 17 Chinese, 30 English, and 3 mixed documents of
50: 34% / 60% / 6%. ADR-011 §1.1 targets 40% / 50% / 10%.

The remaining gap is closable entirely in the private slice. Ten private
documents distributed as **7 Chinese, 3 mixed, 0 English** give exactly 24 / 30 /
6 of 60, which is the target. The private-slice procedure records that
recommendation; the owner may choose otherwise, in which case the deviation and
its reason belong in the baseline report.
