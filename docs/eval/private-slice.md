# The Private Slice

Ten real documents, chosen by the product owner, that behave like a user's own
drive. They are the only slice that can expose a corpus-specific illusion: the
synthetic documents have clean spans, and the public documents have clean layout;
neither predicts a folder someone actually works in (ADR-011 §1.1).

The content never enters the repository. The manifest records a salted SHA-256
per file and a short identifier for the salt. Nothing else.

## What goes where

```text
eval/private/              # gitignored, never committed
  <date>/
    report.pdf
    notes.md
    ...
  languages.json           # filename -> "en" | "zh" | "mixed"
```

```powershell
$env:USERPROFILE\indexa-eval\salt.txt    # outside the repository, never committed
```

The harness refuses a salt path inside the repository. A committed salt makes the
digests verifiable against a document dictionary, which defeats the point.

## Generating the salt

Once, on the owner's machine:

```powershell
python -c "import secrets, pathlib; d = pathlib.Path.home() / 'indexa-eval'; d.mkdir(exist_ok=True); (d / 'salt.txt').write_text(secrets.token_hex(32), encoding='utf-8')"
```

Back the salt up wherever the owner keeps secrets. Without it the manifest cannot
be re-verified; with it and the documents, the digests can be reproduced exactly.

## Choosing documents

- 10 files, PDF or Markdown or plain text, matching the MVP-0 parsers (ADR-009).
- Prefer a mix: one long report, one short memo, one table-heavy PDF, one file
  with scanned or broken text, one bilingual document. The slice is most useful
  when it is not uniform.
- **Language distribution for v1: 7 Chinese, 3 mixed, 0 English.** With the
  committed synthetic and public slices that yields exactly 24 Chinese, 30
  English, and 6 mixed documents of 60 — the 40/50/10 target in ADR-011 §1.1. If
  the owner's real documents cannot match it, record the actual mix and the
  reason in the baseline report rather than quietly missing the target.
- The private slice must be all PDF for v1: the other slices supply 15 of the 25
  PDFs and all 25 Markdown and 10 TXT documents.
- Nothing confidential beyond the owner's own use: the documents are hashed, not
  uploaded, but they are read by the local pipeline.

## Describing the slice

Write the language map next to the documents:

```json
{
  "annual-report-2024.pdf": "zh",
  "meeting-notes.md": "en",
  "bilingual-policy.pdf": "mixed"
}
```

Then describe the slice:

```powershell
uv run python -m indexa_eval private --dir "$env:USERPROFILE\indexa-eval\private\2026-12-03" --salt-file "$env:USERPROFILE\indexa-eval\salt.txt" --languages eval/private/languages.json
```

The command prints how many documents it described and updates
`eval/corpus/v1/MANIFEST.json` with entries that look like:

```json
{
  "document_id": "priv-01",
  "slice": "private",
  "format": "pdf",
  "language": "zh",
  "sha256": "<salted digest>",
  "salt_id": "3f9c0a1b2d4e",
  "generated_by": "indexa_eval private"
}
```

Note what is absent: no path, no filename, no title, no size. Document ids are
positional (`priv-01` … `priv-10`), assigned in filename order for that run only.

The command:

- refuses a salt shorter than 16 bytes;
- refuses to write a path into the manifest for a private document;
- notes when the slice is not ten documents;
- replaces earlier private entries rather than appending duplicates.

## Checking a copy

After moving the slice to another machine, or after any doubt about the manifest:

```powershell
uv run python -m indexa_eval private --dir "$env:USERPROFILE\indexa-eval\private\2026-12-03" --salt-file "$env:USERPROFILE\indexa-eval\salt.txt" --languages eval/private/languages.json --check
```

It exits non-zero if a digest or salt id does not match the manifest. A changed
file is a corpus change: the honest response is corpus `v2`, not a silent
manifest edit.

## Reporting

Reports never name a private document. `python -m indexa_eval score` reports
aggregates only, and the manifest carries no content to leak. Keep it that way:
if a report needs to say "the scanned PDF failed", say "one private document
failed to parse" and note the count.

## Refreshing the slice

Ten documents are enough to catch a gross illusion, not enough to model a real
drive (ADR-011 open question 3). Replacing the slice is a corpus version change:
new date directory, new salted digests, and a `v2` manifest. The old entries go
away with the old manifest; nothing from the old content was stored.
