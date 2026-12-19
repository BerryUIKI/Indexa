"""Content-addressed blob files for Managed storage and Linked snapshots.

Blobs live under ``<root>/blobs/<kb_id>/<hash[:2]>/<hash>`` (ADR-002, ADR-005).
A Managed ContentVersion keeps the original bytes raw. A Linked Source with
``keep_snapshot`` keeps a gzip snapshot at ``<hash>.gz``. The same content hash
can therefore need two encodings in one Knowledge Base; ``content_blobs`` holds
one row per hash and the version's ``blob_ref`` names the file it uses.

The store never builds a path from unvalidated input: ``kb_id`` must be a plain
identifier and the content hash must be a full lowercase SHA-256 digest, so a
path cannot escape the blob tree.
"""

from __future__ import annotations

import contextlib
import gzip
import hashlib
import os
import re
import shutil
import tempfile
import zlib
from pathlib import Path

_KB_ID = re.compile(r"^[A-Za-z0-9_-]+$")
_HASH = re.compile(r"^[0-9a-f]{64}$")
_REF = re.compile(
    r"^blobs/(?P<kb_id>[A-Za-z0-9_-]+)/(?P<prefix>[0-9a-f]{2})/"
    r"(?P<hash>[0-9a-f]{64})(?P<compressed>\.gz)?$"
)
_CHUNK_BYTES = 1024 * 1024


class BlobStoreError(RuntimeError):
    """The blob store refused an identifier or could not store bytes."""


class BlobContentMismatch(BlobStoreError):
    """The file changed between hashing and copying, so its bytes are not the hash."""


class BlobSourceUnreadable(BlobStoreError):
    """The source file could not be opened for copying any more."""


class BlobTooLarge(BlobStoreError):
    """Reading a blob would exceed the caller's size limit."""


class BlobStore:
    """The content-addressed blob tree of one installation."""

    def __init__(self, root: str | Path) -> None:
        self._root = Path(root)

    @property
    def root(self) -> Path:
        return self._root

    def ref(self, kb_id: str, content_hash: str, *, compressed: bool = False) -> str:
        """The stored ``blob_ref`` for one content hash in one Knowledge Base."""
        if not _KB_ID.match(kb_id):
            raise BlobStoreError(f"unsafe Knowledge Base id for a blob path: {kb_id!r}")
        if not _HASH.match(content_hash):
            raise BlobStoreError(f"unsafe content hash for a blob path: {content_hash!r}")
        suffix = ".gz" if compressed else ""
        return f"blobs/{kb_id}/{content_hash[:2]}/{content_hash}{suffix}"

    def path(self, kb_id: str, content_hash: str, *, compressed: bool = False) -> Path:
        return self._root / self.ref(kb_id, content_hash, compressed=compressed)

    def exists(self, kb_id: str, content_hash: str, *, compressed: bool = False) -> bool:
        return self.path(kb_id, content_hash, compressed=compressed).is_file()

    def resolve(self, kb_id: str, ref: str) -> Path:
        """Return the file for a stored ``blob_ref`` that belongs to ``kb_id``.

        The reference is validated structurally and against the scope's
        Knowledge Base, so a row from another KB or a crafted reference cannot
        make the store read outside its tree.
        """
        match = _REF.match(ref) if isinstance(ref, str) else None
        if (
            match is None
            or match.group("kb_id") != kb_id
            or match.group("prefix") != match.group("hash")[:2]
        ):
            raise BlobStoreError(f"blob reference does not belong to this Knowledge Base: {ref!r}")
        return self._root / ref

    def read(self, kb_id: str, ref: str, *, max_bytes: int) -> bytes:
        """Read a stored blob (decompressing a snapshot) with a hard size cap."""
        path = self.resolve(kb_id, ref)
        compressed = ref.endswith(".gz")
        try:
            if compressed:
                with gzip.open(path, "rb") as handle:
                    data = handle.read(max_bytes + 1)
            else:
                with open(path, "rb") as handle:
                    data = handle.read(max_bytes + 1)
        except (OSError, EOFError, zlib.error) as error:
            raise BlobStoreError(f"stored bytes cannot be read: {ref}") from error
        if len(data) > max_bytes:
            raise BlobTooLarge(f"stored bytes exceed the {max_bytes}-byte limit: {ref}")
        return data

    def copy_verified(
        self,
        kb_id: str,
        expected_hash: str,
        source: str | Path,
        *,
        compressed: bool = False,
    ) -> str:
        """Copy ``source`` into the store, verifying its SHA-256 on the way.

        Returns the ``blob_ref``. The file is written to a temporary name in the
        destination directory and renamed into place, so a crash leaves no
        partial blob under its content address. Raises :class:`BlobContentMismatch`
        when the bytes read do not match ``expected_hash``.
        """
        ref = self.ref(kb_id, expected_hash, compressed=compressed)
        target = self._root / ref
        if target.is_file():
            return ref
        try:
            handle = open(source, "rb")  # noqa: SIM115 - closed in the finally below
        except OSError as error:
            raise BlobSourceUnreadable(f"the file at {source} cannot be read again") from error
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            descriptor, temporary = tempfile.mkstemp(prefix=".tmp-", dir=target.parent)
            try:
                with handle, os.fdopen(descriptor, "wb") as raw_out:
                    if compressed:
                        with gzip.GzipFile(fileobj=raw_out, mode="wb", mtime=0) as sink:
                            shutil.copyfileobj(handle, sink, _CHUNK_BYTES)
                    else:
                        shutil.copyfileobj(handle, raw_out, _CHUNK_BYTES)
                # Verify the bytes actually stored, after any compression, so a
                # file that changed between hashing and copying is refused rather
                # than stored under the wrong content address.
                if compressed:
                    with gzip.open(temporary, "rb") as unpacked:
                        digest = hashlib.file_digest(unpacked, "sha256").hexdigest()
                else:
                    with open(temporary, "rb") as stored:
                        digest = hashlib.file_digest(stored, "sha256").hexdigest()
                if digest != expected_hash:
                    raise BlobContentMismatch(
                        f"the file at {source} changed after it was hashed; refusing to store it"
                    )
                os.replace(temporary, target)
            except BaseException:
                with contextlib.suppress(OSError):
                    os.unlink(temporary)
                raise
        finally:
            handle.close()
        return ref
