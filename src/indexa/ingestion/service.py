"""Folder import and manual rescan: identity, versions, and storage modes.

The service is the transaction boundary for import. It lives outside the storage
package and talks to SQLite only through scope-bound repositories and
``DatabaseSession.transaction()``. One scan walks the filesystem and hashes what
needs hashing, then applies every observation in a single transaction; a failure
leaves the Knowledge Base as it was.

Matching order for one observed file (ADR-004 "Rename and move detection"):

1. the current location at the same path - the Source is refreshed in place;
2. the native ``(volume_id, file_id)`` - the Source moved or gained a hard link;
3. the content hash against a missing or disappeared Source - a move when
   exactly one candidate exists, otherwise a warning and a new Source;
4. otherwise a new Source.

A source that no longer has a current location in state ``missing`` keeps its
versions and its extractions (ADR-005).
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from indexa.domain.scope import Scope
from indexa.ingestion import filesystem
from indexa.ingestion.blobs import BlobContentMismatch, BlobSourceUnreadable, BlobStore
from indexa.storage.database import DatabaseSession

StorageMode = Literal["managed", "linked"]


@dataclass(frozen=True, slots=True)
class ImportIssue:
    """One path that was not imported as a Source change, and why."""

    path: str
    reason: str


@dataclass(frozen=True, slots=True)
class ImportReport:
    """What one import or rescan did, as counts plus the paths that failed."""

    path: str
    storage_mode: str
    scanned: int
    created: int
    moved: int
    updated: int
    unchanged: int
    deduplicated: int
    missing: int
    skipped: int
    failed: int
    errors: tuple[ImportIssue, ...]
    warnings: tuple[ImportIssue, ...]


@dataclass(slots=True)
class _SourceState:
    """In-memory view of one Source while a scan is being applied."""

    storage_mode: str
    keep_snapshot: bool
    state: str
    document_id: str | None
    content_hash: str | None


def _now_ms() -> int:
    return int(datetime.now(UTC).timestamp() * 1000)


class IngestionService:
    """Imports files and folders into one Knowledge Base and rescans them."""

    def __init__(
        self,
        session: DatabaseSession,
        blobs: BlobStore,
        *,
        clock: Callable[[], int] | None = None,
    ) -> None:
        self._session = session
        self._blobs = blobs
        self._clock = clock or _now_ms

    def import_path(
        self,
        scope: Scope,
        raw_path: str,
        *,
        storage_mode: StorageMode = "managed",
        keep_snapshot: bool = False,
    ) -> ImportReport:
        """Import a file or folder, or rescan one already imported.

        ``storage_mode`` and ``keep_snapshot`` apply to Sources created by this
        call; an existing Source keeps the mode it was created with.
        """
        if storage_mode not in ("managed", "linked"):
            raise ValueError(f"unknown storage mode {storage_mode!r}")
        snapshot = storage_mode == "linked" and bool(keep_snapshot)
        root = filesystem.validate_root(raw_path)
        with self._session.transaction():
            return self._apply(scope, root, storage_mode=storage_mode, keep_snapshot=snapshot)

    def _apply(
        self,
        scope: Scope,
        root: Path,
        *,
        storage_mode: str,
        keep_snapshot: bool,
    ) -> ImportReport:
        sources = self._session.sources(scope)
        documents = self._session.documents(scope)
        content = self._session.content(scope)
        now = self._clock()

        source_states: dict[str, _SourceState] = {}
        versions = {row["source_id"]: row for row in content.current_versions()}
        for row in sources.all():
            version = versions.get(row["id"])
            source_states[row["id"]] = _SourceState(
                storage_mode=row["storage_mode"],
                keep_snapshot=bool(row["keep_snapshot"]),
                state=row["state"],
                document_id=version["document_id"] if version is not None else None,
                content_hash=version["content_hash"] if version is not None else None,
            )

        locations = sources.locations()
        current_by_path: dict[str, Any] = {}
        historical_by_path: dict[str, Any] = {}
        native_owner: dict[tuple[str, str], str] = {}
        current_rows: list[Any] = []
        current_counts: dict[str, int] = {}
        for row in locations:
            historical_by_path[row["path_nfc"]] = row
            if not row["is_current"]:
                continue
            current_rows.append(row)
            current_by_path[row["path_nfc"]] = row
            current_counts[row["source_id"]] = current_counts.get(row["source_id"], 0) + 1
            if row["volume_id"] is not None and row["file_id"] is not None:
                native_owner[(row["volume_id"], row["file_id"])] = row["source_id"]

        known = {
            key: filesystem.KnownLocation(
                location_id=row["id"],
                source_id=row["source_id"],
                size_bytes=row["size_bytes"],
                mtime_ns=row["mtime_ns"],
            )
            for key, row in current_by_path.items()
        }
        outcome = filesystem.scan_root(root, known=known)

        errors = [ImportIssue(entry.path, entry.reason) for entry in outcome.errors]
        warnings: list[ImportIssue] = []
        counts = {"created": 0, "moved": 0, "updated": 0, "unchanged": 0, "deduplicated": 0}
        matched: set[str] = set()
        observed_keys = {observed.path_nfc for observed in outcome.files}
        disappearing = {
            row["source_id"]
            for row in current_rows
            if filesystem.is_under(root, row["path"]) and row["path_nfc"] not in observed_keys
        }

        def origin_for(mode: str, snapshot: bool) -> str:
            if mode == "managed":
                return "managed"
            return "snapshot" if snapshot else "linked"

        def store_blob(
            observed: filesystem.ObservedFile, info: _SourceState
        ) -> tuple[str | None, bool]:
            """Store the bytes the Source's mode keeps and return (blob_ref, deduplicated)."""
            digest = observed.content_hash
            assert digest is not None
            if info.storage_mode == "linked" and not info.keep_snapshot:
                return None, False
            compressed = info.storage_mode == "linked"
            ref = self._blobs.ref(scope.kb_id, digest, compressed=compressed)
            existing = content.get_blob(digest)
            if existing is not None and existing["blob_ref"] == ref:
                return ref, True
            self._blobs.copy_verified(
                scope.kb_id, digest, Path(observed.path), compressed=compressed
            )
            if existing is None:
                content.insert_blob(
                    content_hash=digest,
                    hash_algo=filesystem.HASH_ALGO,
                    size_bytes=observed.size_bytes,
                    blob_ref=ref,
                    created_at=now,
                )
            return ref, False

        def replace_version(
            observed: filesystem.ObservedFile, source_id: str, info: _SourceState
        ) -> bool:
            """Insert a new ContentVersion for an existing Source. Returns deduplicated."""
            digest = observed.content_hash
            assert digest is not None
            document_id = info.document_id
            if document_id is None:
                document = documents.for_source(source_id)
                if document is None:
                    document_id = str(uuid.uuid4())
                    documents.create(
                        document_id=document_id,
                        source_id=source_id,
                        title=os.path.basename(observed.path),
                        media_type=filesystem.media_type_for(observed.path),
                        language=None,
                        created_at=now,
                    )
                else:
                    document_id = document["id"]
                info.document_id = document_id
            blob_ref, dedup = store_blob(observed, info)
            content.retire_current(document_id)
            content.insert_version(
                version_id=str(uuid.uuid4()),
                source_id=source_id,
                document_id=document_id,
                hash_algo=filesystem.HASH_ALGO,
                content_hash=digest,
                size_bytes=observed.size_bytes,
                origin=origin_for(info.storage_mode, info.keep_snapshot),
                blob_ref=blob_ref,
                captured_at=now,
            )
            info.content_hash = digest
            info.state = "registered"
            sources.set_state(source_id, "registered", now)
            return dedup

        for observed in outcome.files:
            # Size and mtime matched the current observation: nothing changed.
            if observed.content_hash is None:
                known_location = observed.known
                assert known_location is not None
                sources.touch_location(known_location.location_id, last_seen_at=now)
                counts["unchanged"] += 1
                continue

            digest = observed.content_hash
            native_key = (
                (observed.volume_id, observed.file_id)
                if observed.volume_id is not None and observed.file_id is not None
                else None
            )
            current_at_path = current_by_path.get(observed.path_nfc)
            historical_at_path = (
                historical_by_path.get(observed.path_nfc) if current_at_path is None else None
            )
            try:
                # 1. An observation at the same path (current or historical): the
                #    same Source. A path is never freed for a different Source
                #    without a tombstone (ADR-014).
                path_row = current_at_path or historical_at_path
                if path_row is not None:
                    source_id = path_row["source_id"]
                    info = source_states[source_id]
                    matched.add(source_id)
                    if info.content_hash == digest:
                        counts["unchanged"] += 1
                        if info.state == "missing":
                            info.state = "registered"
                            sources.set_state(source_id, "registered", now)
                    else:
                        if replace_version(observed, source_id, info):
                            counts["deduplicated"] += 1
                        counts["updated"] += 1
                    if current_at_path is not None:
                        sources.refresh_location(
                            path_row["id"],
                            path=observed.path,
                            volume_id=observed.volume_id,
                            file_id=observed.file_id,
                            size_bytes=observed.size_bytes,
                            mtime_ns=observed.mtime_ns,
                            last_seen_at=now,
                        )
                    else:
                        sources.add_location(
                            location_id=str(uuid.uuid4()),
                            source_id=source_id,
                            path=observed.path,
                            path_nfc=observed.path_nfc,
                            volume_id=observed.volume_id,
                            file_id=observed.file_id,
                            size_bytes=observed.size_bytes,
                            mtime_ns=observed.mtime_ns,
                            observed_at=now,
                        )
                        current_counts[source_id] = current_counts.get(source_id, 0) + 1
                    if native_key is not None:
                        native_owner[native_key] = source_id
                    continue

                # 2. The same native file id at a new path: a move or a hard link.
                owner = native_owner.get(native_key) if native_key is not None else None
                if owner is not None:
                    info = source_states[owner]
                    matched.add(owner)
                    same_content = info.content_hash == digest
                    if not same_content:
                        # Store the new version first: a file that cannot be
                        # copied leaves this Source exactly as it was.
                        if replace_version(observed, owner, info):
                            counts["deduplicated"] += 1
                        counts["updated"] += 1
                    sources.add_location(
                        location_id=str(uuid.uuid4()),
                        source_id=owner,
                        path=observed.path,
                        path_nfc=observed.path_nfc,
                        volume_id=observed.volume_id,
                        file_id=observed.file_id,
                        size_bytes=observed.size_bytes,
                        mtime_ns=observed.mtime_ns,
                        observed_at=now,
                    )
                    current_counts[owner] = current_counts.get(owner, 0) + 1
                    if same_content:
                        if info.state == "missing":
                            info.state = "registered"
                            sources.set_state(owner, "registered", now)
                        else:
                            sources.touch(owner, now)
                        counts["moved"] += 1
                    native_owner[native_key] = owner
                    continue

                # 3. A disappeared or missing Source with this exact content: a move
                #    when exactly one candidate exists (ADR-004).
                candidates = [
                    source_id
                    for source_id, info in source_states.items()
                    if source_id not in matched
                    and info.content_hash == digest
                    and (info.state == "missing" or source_id in disappearing)
                ]
                if len(candidates) == 1:
                    source_id = candidates[0]
                    info = source_states[source_id]
                    matched.add(source_id)
                    sources.add_location(
                        location_id=str(uuid.uuid4()),
                        source_id=source_id,
                        path=observed.path,
                        path_nfc=observed.path_nfc,
                        volume_id=observed.volume_id,
                        file_id=observed.file_id,
                        size_bytes=observed.size_bytes,
                        mtime_ns=observed.mtime_ns,
                        observed_at=now,
                    )
                    current_counts[source_id] = current_counts.get(source_id, 0) + 1
                    if info.state == "missing":
                        sources.set_state(source_id, "registered", now)
                        info.state = "registered"
                    else:
                        sources.touch(source_id, now)
                    if native_key is not None:
                        native_owner[native_key] = source_id
                    counts["moved"] += 1
                    continue
                if len(candidates) > 1:
                    warnings.append(ImportIssue(observed.path, "ambiguous-move"))

                # 4. A new Source, its Document, its first ContentVersion, its location.
                source_id = str(uuid.uuid4())
                document_id = str(uuid.uuid4())
                new_info = _SourceState(
                    storage_mode=storage_mode,
                    keep_snapshot=keep_snapshot,
                    state="registered",
                    document_id=document_id,
                    content_hash=digest,
                )
                blob_ref, dedup = store_blob(observed, new_info)
                title = os.path.basename(observed.path)
                sources.create(
                    source_id=source_id,
                    name=title,
                    origin_type="file",
                    storage_mode=storage_mode,
                    keep_snapshot=keep_snapshot,
                    state="registered",
                    created_at=now,
                )
                documents.create(
                    document_id=document_id,
                    source_id=source_id,
                    title=title,
                    media_type=filesystem.media_type_for(observed.path),
                    language=None,
                    created_at=now,
                )
                content.insert_version(
                    version_id=str(uuid.uuid4()),
                    source_id=source_id,
                    document_id=document_id,
                    hash_algo=filesystem.HASH_ALGO,
                    content_hash=digest,
                    size_bytes=observed.size_bytes,
                    origin=origin_for(storage_mode, keep_snapshot),
                    blob_ref=blob_ref,
                    captured_at=now,
                )
                sources.add_location(
                    location_id=str(uuid.uuid4()),
                    source_id=source_id,
                    path=observed.path,
                    path_nfc=observed.path_nfc,
                    volume_id=observed.volume_id,
                    file_id=observed.file_id,
                    size_bytes=observed.size_bytes,
                    mtime_ns=observed.mtime_ns,
                    observed_at=now,
                )
                source_states[source_id] = new_info
                current_counts[source_id] = 1
                matched.add(source_id)
                if native_key is not None:
                    native_owner[native_key] = source_id
                if dedup:
                    counts["deduplicated"] += 1
                counts["created"] += 1
            except BlobContentMismatch:
                errors.append(ImportIssue(observed.path, "file-changed-during-hash"))
            except BlobSourceUnreadable:
                errors.append(ImportIssue(observed.path, "unreadable"))

        missing_count = 0
        for row in current_rows:
            if row["path_nfc"] in observed_keys or not filesystem.is_under(root, row["path"]):
                continue
            sources.retire_location(row["id"], missing_since=now)
            source_id = row["source_id"]
            current_counts[source_id] = current_counts.get(source_id, 1) - 1
            if current_counts[source_id] <= 0:
                info = source_states[source_id]
                if info.state != "missing":
                    info.state = "missing"
                    sources.set_state(source_id, "missing", now)
                    missing_count += 1

        return ImportReport(
            path=str(root),
            storage_mode=storage_mode,
            scanned=outcome.scanned,
            created=counts["created"],
            moved=counts["moved"],
            updated=counts["updated"],
            unchanged=counts["unchanged"],
            deduplicated=counts["deduplicated"],
            missing=missing_count,
            skipped=len(outcome.skipped),
            failed=len(errors),
            errors=tuple(errors),
            warnings=tuple(warnings),
        )
