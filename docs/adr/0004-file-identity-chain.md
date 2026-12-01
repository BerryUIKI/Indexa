# ADR-004: File Identity Chain

- **Status:** Accepted (approved 2026-12-01)
- **Date:** 2026-12-01
- **Issue:** [#2](https://github.com/BerryUIKI/Indexa/issues/2)
- **Related:** ADR-002 (metadata isolation), ADR-005 (linked history), ADR-006 (citation anchors)

## Context

ADR-002 requires every row to carry `kb_id` and every reference to use a composite foreign key. Within that boundary, Indexa must answer three different questions without conflating them:

1. **Which logical source is this?** (identity)
2. **Where is it now, and where was it before?** (location)
3. **What content and which parse does this citation refer to?** (version)

Paths are observations, not identity: a file can be renamed, moved, or appear under a new drive letter. Content hashes identify bytes, not sources: two copies share content but are different sources. A parser upgrade changes the extracted text without changing the bytes. An embedding-model change rebuilds the index without changing either.

The four IDs proposed in the handoff (`Source ID`, fingerprint, path, `Document Version ID`) cannot express these distinctions.

## Decision

Adopt the following identity chain.

```text
Source (logical origin)
  ├── SourceLocation (path + volume + native file id history)
  ├── Document (logical document; one source may yield several)
  └── ContentVersion (immutable bytes identity)
        └── Extraction (immutable parse: text, page map, tables)
              └── Chunk (retrieval unit within an IndexGeneration)
```

| Entity | Responsibility | Immutable? |
|---|---|---|
| `Source` | Stable logical identity of an imported file, URL, or connector object | No (status and name can change) |
| `SourceLocation` | Path and native identity observations over time | No (history rows are append-only) |
| `Document` | Logical document that users open and cite | No |
| `ContentVersion` | One content hash of the source bytes | Yes |
| `Extraction` | One parse of a `ContentVersion` by a specific parser and configuration | Yes |
| `IndexGeneration` | Embedding model, dimensions, and chunker version | Yes |
| `Chunk` | Retrieval unit derived from an `Extraction` in a generation | Yes |

Rules:

1. `Source.id` is a UUID generated at registration; it never changes.
2. `SourceLocation` records `path`, `volume_id`, `file_id`, `first_seen_at`, `last_seen_at`, `is_current`, and `missing_since`. Only one row per Source is current.
3. `ContentVersion` is created when the bytes change. It stores `hash_algo`, `content_hash`, `size_bytes`, `captured_at`, `origin` (`managed` / `linked` / `snapshot`), and a blob reference when bytes are stored.
4. `Document` is the user-facing logical document. Most files produce one Document; containers such as archives or email may produce several. Each Document has its own citations.
5. `Extraction` is created when a `ContentVersion` is parsed. It stores parser name, parser version, config hash, text, text hash, page map, and tables. It is never updated.
6. `IndexGeneration` is created when the embedding model, dimensions, or chunker changes. Rebuilding the index creates a new generation; it does not create a new `ContentVersion` or `Extraction`.
7. `Chunk` rows belong to one generation and one extraction. They store character offsets, text hash, page, and section path. A chunk is never a citation anchor (ADR-006).
8. Re-parsing creates a new `Extraction` for the same `ContentVersion`. It does not create a new user-visible document version.
9. A user-visible "document version" maps to a `ContentVersion`. The UI may additionally show "re-processed" when the current `Extraction` differs from the one an old citation used.

## Rename and move detection

Native file identity is the primary signal; content hash is the fallback; paths are only hints.

| Platform | Mechanism | Stability |
|---|---|---|
| Windows (NTFS/ReFS) | `GetFileInformationByHandleEx(FileIdInfo)` — volume serial and 128-bit file ID | Stable within a volume |
| macOS (APFS/HFS+) | `stat` `st_dev + st_ino` | Stable within a volume |
| Linux | `stat` `st_dev + st_ino` | Stable within a volume |
| SMB / network share | Server-dependent, may be unstable | Low; fall back to content hash |
| Cloud placeholder | Metadata may exist while content is dehydrated | Defer hashing until hydrated |

Resolution algorithm:

1. A watcher event with old and new paths records a location move (highest confidence).
2. A matching `file_id` within the same KB identifies the same Source as moved.
3. Otherwise, match a missing Source by `content_hash`. A match is a move when exactly one candidate exists.
4. If several missing Sources share the hash, the move is ambiguous; ask the user.
5. `size + mtime` never triggers an automatic merge. At most it creates a probable-duplicate suggestion.

Edge cases that must be handled:

- **copy + delete:** the file ID changes while the hash stays the same; treat it as a move only when no other copy remains.
- **hard links:** one file ID, several paths; one Source with several current locations.
- **symlinks and junctions:** do not follow by default; record the link target.
- **case and Unicode:** compare with NFC-normalized keys; display the original string.
- **drive-letter changes:** store a volume GUID and relative path, not only `X:\...`.
- **offline or unmounted:** keep the Source and Locations, set state `offline`, never delete.
- **file changed during hashing:** stat before and after; retry if size or mtime changed.

## State machine

```text
discovered → probing → registered → hashing → parsing → extracting → indexing → active
                                                                         │
   ┌─────────────────────────────────────────────────────────────────────┘
   ▼
active ──(content changed)──> superseded (old ContentVersion retained)
   │
   ├──(file missing, grace period)──> missing ──(reappears / identity resolved)──> active
   ├──(drive offline)───────────────> offline ──(remounted)──────────────────────> active
   └──(user confirms deletion)──────> tombstoned (metadata retained; index may be purged)
```

## Consequences

### Positive

- Rename and move no longer fragment history.
- Content changes, parser upgrades, and index rebuilds are independently representable.
- Citations can point to a stable `Extraction` even after re-indexing.
- Managed and Linked storage share one model.

### Negative

- More entities than the handoff's four IDs; queries join more tables.
- Native file identity is platform-specific and must be tested per platform.
- Containers that produce multiple Documents need product rules for display and deletion.

## Verification

1. Rename a file within a volume; the Source ID and version history are preserved.
2. Move a file across volumes; the content-hash fallback identifies it or asks for confirmation.
3. Change file content; a new `ContentVersion` and `Extraction` are created and the old ones are retained.
4. Upgrade a parser; a new `Extraction` is created and no new `ContentVersion` is created.
5. Change the embedding model; a new `IndexGeneration` is created and no new `Extraction` is created.
6. Delete a linked file; the Source becomes `missing` and its history and citations remain resolvable.
7. Insert a child row with a different `kb_id`; the composite foreign key rejects it (ADR-002).

## Open questions

1. Spike S2 must confirm native file ID behavior on Windows, macOS, Linux, SMB, and OneDrive placeholders.
2. For archives and email, should each entry be a Document, or should the container be one Document with attachments? The MVP may restrict to one Document per Source and expand later.
3. What is the grace period before `missing` becomes user-visible?
4. Should multiple hard-linked paths be shown as one Source with several locations, or as separate Sources?

## Approval

Accepted on 2026-12-01 by the product owner in issue #2. This decision is binding; changing it requires a superseding ADR.
