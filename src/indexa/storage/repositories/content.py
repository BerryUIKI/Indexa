"""Content versions and the per-KB blob index (ADR-004, ADR-005)."""

from __future__ import annotations

import sqlite3

from indexa.storage.repositories.base import ScopedRepository

VERSION_COLUMNS = (
    "id, source_id, document_id, hash_algo, content_hash, size_bytes, origin, blob_ref, "
    "captured_at, is_current"
)
BLOB_COLUMNS = "content_hash, hash_algo, size_bytes, blob_ref, created_at"


class ContentRepository(ScopedRepository):
    """Scoped access to ContentVersions and ContentBlobs of one Knowledge Base."""

    VERSIONS = "content_versions"
    BLOBS = "content_blobs"

    def current_version(self, document_id: str) -> sqlite3.Row | None:
        """Return the current ContentVersion of one Document, or ``None``."""
        return self._select_one(
            self.VERSIONS, VERSION_COLUMNS, "document_id = ? AND is_current = 1", (document_id,)
        )

    def get_version(self, version_id: str) -> sqlite3.Row | None:
        """Return one ContentVersion in the current Knowledge Base, or ``None``."""
        return self._select_one(self.VERSIONS, VERSION_COLUMNS, "id = ?", (version_id,))

    def versions_missing_extraction(self) -> list[sqlite3.Row]:
        """Return current ContentVersions without a current Extraction."""
        rows = self._select(
            "content_versions AS v"
            " LEFT JOIN extractions AS x"
            " ON x.tenant_id = v.tenant_id AND x.kb_id = v.kb_id"
            " AND x.content_version_id = v.id AND x.is_current = 1",
            "v.id, v.document_id, v.source_id",
            "v.is_current = 1 AND x.id IS NULL",
            order_by="v.document_id, v.id",
            alias="v.",
        )
        return rows

    def current_versions(self) -> list[sqlite3.Row]:
        """Return the current ContentVersion of every Document in scope."""
        return self._select(
            self.VERSIONS, VERSION_COLUMNS, "is_current = 1", order_by="source_id, id"
        )

    def get_blob(self, content_hash: str) -> sqlite3.Row | None:
        """Return the blob index entry for a content hash in this Knowledge Base."""
        return self._select_one(self.BLOBS, BLOB_COLUMNS, "content_hash = ?", (content_hash,))

    def insert_blob(
        self,
        *,
        content_hash: str,
        hash_algo: str,
        size_bytes: int,
        blob_ref: str,
        created_at: int,
    ) -> None:
        """Index the first stored copy of a content hash in this Knowledge Base."""
        self._insert(
            self.BLOBS,
            {
                "content_hash": content_hash,
                "hash_algo": hash_algo,
                "size_bytes": size_bytes,
                "blob_ref": blob_ref,
                "created_at": created_at,
            },
        )

    def retire_current(self, document_id: str) -> int:
        """Mark the current ContentVersion of a Document as history."""
        return self._modify(
            self.VERSIONS,
            {"is_current": 0},
            "document_id = ? AND is_current = 1",
            (document_id,),
        )

    def insert_version(
        self,
        *,
        version_id: str,
        source_id: str,
        document_id: str,
        hash_algo: str,
        content_hash: str,
        size_bytes: int,
        origin: str,
        blob_ref: str | None,
        captured_at: int,
    ) -> None:
        """Insert a new current ContentVersion for a Document in scope."""
        self._insert(
            self.VERSIONS,
            {
                "id": version_id,
                "source_id": source_id,
                "document_id": document_id,
                "hash_algo": hash_algo,
                "content_hash": content_hash,
                "size_bytes": size_bytes,
                "origin": origin,
                "blob_ref": blob_ref,
                "captured_at": captured_at,
                "is_current": 1,
            },
        )
