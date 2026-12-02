# ADR-014: Source Location Uniqueness Under Hard Links

- **Status:** Accepted (approved 2026-12-02)
- **Date:** 2026-12-02
- **Issue:** [#2](https://github.com/BerryUIKI/Indexa/issues/2) (follow-up)
- **Related:** ADR-004 (file identity chain), ADR-002 (metadata isolation)

## Context

ADR-004 contains two statements that cannot both hold:

- Rules, item 2: "Only one row per Source is current."
- Edge cases: "hard links: one file ID, several paths; one Source with several current locations."

Hard links are real on NTFS, APFS, ext4, and most network filesystems. Under the
first reading, adding a second hard-linked path either violates the constraint or
forces the model to treat the second path as not current, which then makes
"where is this file now?" wrong for one of the two paths.

Schema v1 must choose, and the choice determines an index that is expensive to
change later.

## Decision

Uniqueness is per path, not per Source.

1. `source_locations` has a partial unique index on `(tenant_id, kb_id, path_nfc)`
   where `is_current = 1`. A path can have only one current observation.
2. A Source may have several rows with `is_current = 1` when they share the same
   `(volume_id, file_id)` pair. Those rows are hard-linked aliases of one file.
3. A Source in state `active` must have at least one current location. This is
   enforced by the storage layer, not by the schema, because the Source row is
   inserted before its first location is observed.
4. When a location disappears, its row keeps `is_current = 0` and gains
   `missing_since`. Rows are never deleted to make room for a new observation.

## Rationale

- Path uniqueness captures the actual invariant: two observations of the same path
  cannot both be current. It says nothing false about Sources.
- The hard-link case is then representable without a special case, and "which
  paths point at this file?" has a correct answer for every path.
- A per-`(Source, file_id)` uniqueness rule was considered and rejected: it fails
  exactly where S2 showed the native id is weak — SMB shares and OneDrive
  placeholders — leaving those Sources unable to record a second path at all.

## Alternatives considered

**Enforce one current location per Source.** Simple, and matches the literal rule.
Rejected: it makes a hard-linked file's second path either invisible or a lie, and
the resolution algorithm in ADR-004 §Rename and move detection depends on path
observations being recorded faithfully.

**Model hard links as separate Sources.** Rejected: they share bytes, mtime, and
content hash, so every dedup and change-detection path would report them as
duplicates of each other forever.

**Drop the `is_current` flag and always use `last_seen_at`.** Rejected: "is this
path still valid?" becomes a temporal query in every read path, and the partial
index that enforces the real invariant is lost.

## Consequences

### Positive

- Hard links are represented correctly.
- The uniqueness constraint is on the thing that genuinely must be unique.
- Move detection keeps every path observation.

### Negative

- "One current location" cannot be assumed by readers; code must handle a list.
- A Source with zero current locations is possible in storage and must be rejected
  at the service layer, which is a weaker guarantee than a schema constraint.

## Verification

1. Two current locations for one Source with the same `(volume_id, file_id)` are
   accepted (`.tests/test_isolation.py::test_source_may_have_several_current_locations`).
2. A second current row for the same path is rejected
   (`test_a_path_has_only_one_current_location`).
3. A path that disappears leaves a historical row and does not free the path for a
   different Source without an explicit tombstone.
4. The schema audit reports no violation for either case.

## Open questions

1. Should a Source with zero current locations be allowed at all, or should the
   last location always remain current with `missing_since` set?
2. How should the UI group hard-linked paths: one Source with several paths, or a
   merged view with an expandable list?
3. What is the grace period before a missing location becomes user-visible?

## Approval

Accepted on 2026-12-02 by the product owner. This resolves the contradiction in ADR-004 between "only one row per Source is current" and "one Source with several current locations"; the rule in ADR-004's Edge cases section governs, and the Rules section is read as "one current row per path".
