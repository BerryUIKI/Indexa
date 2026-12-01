# S2 — Native File Identity Spike

- **Status:** Complete for Windows; follow-ups noted
- **Date:** 2026-12-01
- **Issue:** [#10](https://github.com/BerryUIKI/Indexa/issues/10)
- **Related:** [ADR-004](../docs/adr/0004-file-identity-chain.md)

## Hypothesis

Native file IDs identify the same file across rename and same-volume move, and
correctly distinguish copies and cross-volume moves so that a content hash can
be the fallback.

## Environment

| Item | Value |
|---|---|
| OS | Windows 10 19045 |
| Python | 3.15.2 |
| Volumes | C: and D:, both writable, distinct volume serials |
| File systems | NTFS (test volume roots) |
| Cloud placeholder | One PowerPoint placeholder found in a OneDrive tree (attributes `0x400020`) |

## Method

The script [`win_file_id.py`](win_file_id.py) creates temporary files and runs
the checks below. It opens each file with **zero desired access** so that a
cloud placeholder is not hydrated merely to read its ID, then calls
`GetFileInformationByHandleEx(FileIdInfo)` to obtain the volume serial number
and the 128-bit file ID. Content hashes use SHA-256. Volume GUID paths are
resolved with `GetVolumeNameForVolumeMountPointW`.

Reproduce:

```bash
python -I spikes/s2-file-identity/win_file_id.py --out spikes/s2-file-identity/results-windows.json
```

Raw JSON is generated locally with `--out` and is intentionally not committed,
because it contains machine-specific volume identifiers and file IDs. The table
above records the verified behavior.

## Results

| # | Test | Expected | Observed | Result |
|---|---|---|---|---|
| 1 | Baseline file ID | Readable | Volume serial and 128-bit ID returned | PASS |
| 2 | Rename within the same directory | Same ID | Same ID | PASS |
| 3 | Move to a subdirectory on the same volume | Same ID | Same ID | PASS |
| 4 | Case-only rename | Same ID | Same ID | PASS |
| 5 | Unicode rename | Same ID | Same ID | PASS |
| 6 | Edit content in place | Same ID, different hash | Same ID, hash changed | PASS |
| 7 | Copy on the same volume | Different ID, same hash | Different ID, same hash | PASS |
| 8 | Hard link | Same ID, same hash | Same ID, same hash | PASS |
| 9 | Open through the volume GUID path | Same ID | Same ID | PASS |
| 10 | Copy to another volume | Different volume serial, same hash | Different volume serial, same hash | PASS |
| 11 | Move to another volume | Different volume serial, same hash | Different volume serial, same hash | PASS |
| 12 | Cloud placeholder | ID readable without reading content | ID readable with a metadata-only handle | PASS (partial) |
| 13 | SMB share | Controlled share | Not tested; no controlled share was written to | Not tested |

Summary: **11 substantive checks passed**, the cloud-placeholder check passed
for ID readability, and SMB was not tested.

## Interpretation

1. **Same-volume rename and move preserve the file ID** in 100% of the tested
   cases, including case-only and Unicode renames.
2. **Copies receive a new ID**, while **hard links share an ID**. Path identity
   must therefore treat hard-linked paths as the same file, and duplicates as
   different files.
3. **Cross-volume moves change the volume serial and the ID**, but the content
   hash remains equal. A content hash is the correct fallback for cross-volume
   relocation.
4. **Volume GUID paths resolve to the same ID**, so identity must store a volume
   GUID rather than a drive letter.
5. **A cloud placeholder's ID is readable with a metadata-only handle.** Whether
   the provider hydrated content in this run was not separately measured; the
   implementation should still defer hashing until the file is available.

## Limitations

- **File ID reuse after deletion or reformat is not tested.** NTFS may reuse the
  index portion of a file ID; the 128-bit value includes a sequence number, but
  the ID must not be treated as permanent identity. A Source UUID remains the
  logical identity; reattaching a missing Source should require an ID match plus
  a hash confirmation or user confirmation.
- **One placeholder sample.** Hydration behavior, file-on-demand states, and
  placeholder transitions were not measured.
- **No SMB or network share test.** No controlled share was available; the
  production fallback should assume the file ID may be unstable and use the
  content hash.
- **No macOS or Linux test.** Those platforms require a separate spike using
  `st_dev + st_ino`.
- **No FAT32, exFAT, ReFS, or virtual-disk test.** File-ID support and stability
  differ by file system.

## Recommendation for ADR-004 implementation

1. Store `volume_guid`, `file_id` (128-bit), and `path` for every
   `SourceLocation`; never rely on a drive letter.
2. Resolve identity in this order:
   watcher event with old/new path → file ID match → content-hash match →
   explicit user confirmation.
3. Treat the native file ID as a **location anchor**, not as the Source
   identity. The `Source.id` UUID remains the stable logical identity.
4. Use `size + mtime` as a trigger, not as proof. Confirm with a content hash.
5. For cloud placeholders, open with zero access, record the ID, and defer
   hashing until the content is available.
6. On a missing Source that reappears, require an ID match or a hash match;
   if both are ambiguous, ask the user.
7. Add a follow-up spike for macOS/Linux, a controlled SMB share, and file-ID
   reuse after deletion.

## Verdict

**PASS for Windows same-volume and cross-volume behavior.** ADR-004's resolution
algorithm is supported: native file ID first, content hash fallback, paths as
hints. Cross-platform and network-share validation remain follow-ups.
