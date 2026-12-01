# ADR-005: Linked Storage History Policy

- **Status:** Accepted (approved 2026-12-01)
- **Date:** 2026-12-01
- **Issue:** [#2](https://github.com/BerryUIKI/Indexa/issues/2)
- **Related:** ADR-004 (identity chain), ADR-006 (citation anchors), ADR-013 (retention)

## Context

The handoff requires both:

- Linked Storage references files in place **without copying** them (§4.2).
- Historical document versions must remain **accessible**, and historical citations must continue to resolve (§5.2).

These requirements conflict when a linked file changes or disappears. If Indexa never copies bytes, the old bytes may no longer exist. The product must decide what "history" means for Linked Sources.

Three options were considered:

- **A.** Persist the extracted text of every `ContentVersion` (small; supports text citations; old bytes may be unavailable).
- **B.** Persist a compressed byte snapshot of every version (large; supports re-parsing old versions).
- **C.** Keep no history (violates the confirmed requirement; rejected).

## Decision

Adopt **A as the default, with B available as an opt-in per Source**.

### What is always preserved

For every `ContentVersion` of a Linked Source, Indexa preserves:

- the immutable `Extraction` text and `text_hash`
- the page map and table data produced by the parser
- parser name, parser version, and configuration hash
- source metadata: path history, size, timestamps, and content hash

This is the minimum needed for citations to resolve to the exact text an answer referred to, even after the source changes or disappears.

### What is optional

- `Source.keep_snapshot = false` by default for Linked Sources. When `false`, Indexa does not store the original bytes.
- When `true`, Indexa stores a compressed byte snapshot for each new `ContentVersion` and records it as `origin = snapshot`.
- Managed Sources always store original bytes; the snapshot setting does not apply.
- A KB-level `snapshot_mode` may be `off`, `on`, or `auto_small`. The MVP default is `off`; `auto_small` is deferred.

### Behaviour on change and deletion

| Event | Behaviour |
|---|---|
| Linked file content changes | Create a new `ContentVersion` and `Extraction`; retain the previous ones. Previous bytes exist only if snapshotted. |
| Linked file is renamed or moved | Update `SourceLocation`; no new `ContentVersion` (ADR-004). |
| Linked file is deleted | Set the Source state to `missing`; retain all versions and Extractions. Citations resolve to stored text. The UI labels the original file as unavailable. |
| Drive is offline | Set the Source state to `offline`; retain everything. |
| User re-parses an old version | Possible only if its bytes were snapshotted; otherwise only the stored `Extraction` is available. |

### Retention and purge

- Versions and Extractions are retained by default.
- A `ContentVersion` or `Extraction` referenced by `Evidence` cannot be deleted (`ON DELETE RESTRICT`).
- Purging requires an impact analysis that lists affected artifacts and claims, followed by explicit user confirmation.
- Deleting a Source from the library removes Indexa's metadata and managed copies according to the user's choice; it never deletes the original file.
- Managed blobs and optional snapshots are included in per-KB storage statistics so the user can see the cost.

### Product copy

The UI must state, in plain language, that in Linked mode:

- citations remain readable after the original file changes or is deleted, because Indexa keeps the extracted text;
- the original bytes are unavailable unless the user enabled snapshots;
- re-parsing an old version is only possible when a snapshot exists.

## Rationale

- Citations are text-based. Preserving the `Extraction` satisfies the traceability promise at a fraction of the storage cost.
- Byte snapshots are expensive and often unnecessary; making them opt-in keeps the default lean.
- Managed Storage already preserves bytes, so the policy only changes Linked behaviour.
- The rule is explicit and testable: no silent substitution of old evidence with new content.

## Alternatives considered

**B. Always snapshot every version.** Highest fidelity: any old version can be re-parsed. Rejected as the default because storage grows with every version of every linked file, which is unacceptable for large libraries and Obsidian-like folders.

**C. Keep no history.** Rejected. It contradicts the confirmed requirement that historical citations resolve.

**Auto-snapshot every file below a size threshold.** Attractive but deferred until storage measurements are available. It can be introduced as `snapshot_mode = auto_small` without changing the data model.

## Consequences

### Positive

- Historical citations survive source changes and deletion in Linked mode.
- Default storage growth is limited to extracted text (typically 5–20% of source size).
- Users can opt into byte-level history for important sources.
- Managed and Linked modes share one versioning model.

### Negative

- Old versions cannot be re-parsed unless snapshotted; this must be communicated clearly.
- Extraction text still consumes storage and must be included in purge workflows.
- Users may expect "history" to include original files; the UI must set expectations.

## Verification

1. Modify a linked file; the old citation still resolves to the old extracted text.
2. Delete a linked file; the old citation resolves and is labelled "original file unavailable".
3. Enable `keep_snapshot`; verify the old bytes can be re-parsed and compared.
4. Attempt to purge a referenced version; the operation is blocked without confirmation.
5. Export a KB; extracted text is included, and snapshots are included only when present.
6. Re-parse a non-snapshotted old version; the operation is refused with a clear message.

## Open questions

1. Should `auto_small` snapshot files below a threshold (for example 1 MB) by default? The threshold needs measurement.
2. Should extracted text and snapshots be encrypted at rest per KB? This affects ADR-002's revisit condition.
3. What is the default retention: forever, or the last N versions plus any version referenced by an artifact?
4. How should the UI display "text-only history" versus "full snapshot history" without confusing users?

## Approval

Accepted on 2026-12-01 by the product owner in issue #2. This decision is binding; changing it requires a superseding ADR.
