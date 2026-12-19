"""Filesystem observations for import: path validation, walking, hashing.

Path handling is hostile-input surface. The import root must be an absolute
existing regular file or directory and must not be a symbolic link or junction;
links and special files found inside a tree are never followed and are reported
as skipped.
"""

from __future__ import annotations

import hashlib
import os
import stat
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from indexa.ingestion import native_id

HASH_ALGO = "sha256"
HASH_RETRIES = 3
_REPARSE_POINT = 0x400  # FILE_ATTRIBUTE_REPARSE_POINT (Windows)

_MEDIA_TYPES = {
    ".md": "text/markdown",
    ".markdown": "text/markdown",
    ".txt": "text/plain",
    ".pdf": "application/pdf",
}


class ImportPathError(ValueError):
    """The requested import path cannot be used."""


class FileChangedDuringHash(OSError):
    """A file kept changing while it was being read for hashing."""


class FileUnreadable(OSError):
    """A file could not be read for hashing."""


@dataclass(frozen=True, slots=True)
class KnownLocation:
    """The current observation recorded for a path, used to skip hashing."""

    location_id: str
    source_id: str
    size_bytes: int | None
    mtime_ns: int | None


@dataclass(frozen=True, slots=True)
class ObservedFile:
    """One regular file found in the scanned tree."""

    path: str
    path_nfc: str
    size_bytes: int
    mtime_ns: int
    volume_id: str | None
    file_id: str | None
    content_hash: str | None
    known: KnownLocation | None


@dataclass(frozen=True, slots=True)
class SkippedEntry:
    path: str
    reason: str


@dataclass(frozen=True, slots=True)
class HashedFile:
    content_hash: str
    size_bytes: int
    mtime_ns: int


@dataclass(frozen=True, slots=True)
class ScanOutcome:
    """What one walk of a root observed."""

    files: tuple[ObservedFile, ...]
    errors: tuple[SkippedEntry, ...]
    skipped: tuple[SkippedEntry, ...]
    scanned: int


def path_key(path: str) -> str:
    """The comparison key stored in ``source_locations.path_nfc``.

    NFC-normalised for Unicode composition, and case-folded on Windows where
    the filesystem is case-insensitive.
    """
    return os.path.normcase(unicodedata.normalize("NFC", path))


def media_type_for(path: str) -> str:
    """Best-effort media type from the suffix; the parser decides the rest."""
    suffix = os.path.splitext(path)[1].lower()
    return _MEDIA_TYPES.get(suffix, "application/octet-stream")


def is_under(root: Path | str, path: str) -> bool:
    """Return whether ``path`` is the root or inside it (path-key comparison)."""
    root_key = path_key(str(root))
    path_as_key = path_key(path)
    if path_as_key == root_key:
        return True
    prefix = root_key if root_key.endswith(os.sep) else root_key + os.sep
    return path_as_key.startswith(prefix)


def validate_root(raw: object) -> Path:
    """Validate an import root and return its normalised absolute path."""
    if not isinstance(raw, str) or not raw.strip():
        raise ImportPathError("The import path is empty.")
    if "\x00" in raw:
        raise ImportPathError("The import path contains a null character.")
    if not os.path.isabs(raw):
        raise ImportPathError("The import path must be absolute.")
    path = os.path.normpath(raw)
    try:
        info = os.lstat(path)
    except FileNotFoundError as error:
        raise ImportPathError("No file or folder exists at that path.") from error
    except OSError as error:
        raise ImportPathError("The import path cannot be inspected.") from error
    if stat.S_ISLNK(info.st_mode) or _is_reparse_point(info):
        raise ImportPathError("The import path must not be a symbolic link or junction.")
    if stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode):
        return Path(path)
    raise ImportPathError("Only a regular file or a directory can be imported.")


def _is_reparse_point(info: os.stat_result) -> bool:
    attributes = getattr(info, "st_file_attributes", 0)
    return bool(attributes & _REPARSE_POINT)


def hash_file_stable(path: str, *, retries: int = HASH_RETRIES) -> HashedFile:
    """Hash a file, retrying when size or mtime changes while it is read (ADR-004)."""
    for _ in range(retries):
        try:
            before = os.stat(path)
            with open(path, "rb") as handle:
                content_hash = hashlib.file_digest(handle, "sha256").hexdigest()
            after = os.stat(path)
        except OSError as error:
            raise FileUnreadable(str(error)) from error
        if (before.st_size, before.st_mtime_ns) == (after.st_size, after.st_mtime_ns):
            return HashedFile(content_hash, after.st_size, after.st_mtime_ns)
    raise FileChangedDuringHash(path)


def scan_root(root: Path, *, known: Mapping[str, KnownLocation]) -> ScanOutcome:
    """Walk ``root`` without following links and observe every regular file."""
    files: list[ObservedFile] = []
    errors: list[SkippedEntry] = []
    skipped: list[SkippedEntry] = []
    scanned = 0
    try:
        mode = os.lstat(root).st_mode
    except OSError as error:
        raise ImportPathError("The import path cannot be inspected.") from error
    if stat.S_ISREG(mode):
        scanned = _observe(str(root), known, files, errors, skipped)
    else:
        scanned = _walk(str(root), known, files, errors, skipped)
    return ScanOutcome(tuple(files), tuple(errors), tuple(skipped), scanned)


def _walk(
    directory: str,
    known: Mapping[str, KnownLocation],
    files: list[ObservedFile],
    errors: list[SkippedEntry],
    skipped: list[SkippedEntry],
) -> int:
    scanned = 0
    try:
        with os.scandir(directory) as iterator:
            entries = sorted(iterator, key=lambda entry: entry.name)
    except OSError:
        errors.append(SkippedEntry(directory, "unreadable-directory"))
        return scanned
    for entry in entries:
        path = os.path.join(directory, entry.name)
        try:
            if entry.is_symlink():
                skipped.append(SkippedEntry(path, "symlink"))
                continue
            is_junction = getattr(entry, "is_junction", None)
            if is_junction is not None and is_junction():
                skipped.append(SkippedEntry(path, "junction"))
                continue
            if entry.is_dir(follow_symlinks=False):
                scanned += _walk(path, known, files, errors, skipped)
            elif entry.is_file(follow_symlinks=False):
                scanned += _observe(path, known, files, errors, skipped)
            else:
                skipped.append(SkippedEntry(path, "special-file"))
        except OSError:
            errors.append(SkippedEntry(path, "unreadable"))
    return scanned


def _observe(
    path: str,
    known: Mapping[str, KnownLocation],
    files: list[ObservedFile],
    errors: list[SkippedEntry],
    skipped: list[SkippedEntry],
) -> int:
    """Observe one entry. Returns 1 when it was a regular file, else 0."""
    try:
        info = os.lstat(path)
    except OSError:
        errors.append(SkippedEntry(path, "unreadable"))
        return 0
    if not stat.S_ISREG(info.st_mode):
        skipped.append(SkippedEntry(path, "special-file"))
        return 0

    key = path_key(path)
    previous = known.get(key)
    if (
        previous is not None
        and previous.size_bytes == info.st_size
        and previous.mtime_ns == info.st_mtime_ns
    ):
        # Size and mtime match the current observation: the file is unchanged
        # and does not need to be read again. Any difference means a hash.
        files.append(
            ObservedFile(
                path=path,
                path_nfc=key,
                size_bytes=info.st_size,
                mtime_ns=info.st_mtime_ns,
                volume_id=None,
                file_id=None,
                content_hash=None,
                known=previous,
            )
        )
        return 1

    try:
        hashed = hash_file_stable(path)
    except FileChangedDuringHash:
        errors.append(SkippedEntry(path, "file-changed-during-hash"))
        return 1
    except FileUnreadable:
        errors.append(SkippedEntry(path, "unreadable"))
        return 1

    identity = native_id.identify(path)
    volume_id, file_id = identity if identity is not None else (None, None)
    files.append(
        ObservedFile(
            path=path,
            path_nfc=key,
            size_bytes=hashed.size_bytes,
            mtime_ns=hashed.mtime_ns,
            volume_id=volume_id,
            file_id=file_id,
            content_hash=hashed.content_hash,
            known=None,
        )
    )
    return 1
