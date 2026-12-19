"""Store immutable Extractions for ContentVersions (ADR-004, ADR-006, ADR-009).

The service is the transaction boundary for parsing. It resolves the bytes a
ContentVersion names, parses them deterministically, and writes one new
Extraction row. Re-parsing a version retires the previous current Extraction and
inserts a new one; the old row and every anchor that points at it stay intact.

Bytes come from the blob store when the version kept a copy (Managed storage or
a Linked snapshot). A Linked version without a snapshot has no stored bytes, so
parsing re-reads a current source location and accepts it only when its SHA-256
still equals the recorded ContentVersion hash. Changed or vanished bytes fail
with a reason instead of producing an extraction of the wrong content.
"""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from indexa.domain.scope import Scope
from indexa.ingestion.blobs import BlobStore, BlobStoreError, BlobTooLarge
from indexa.parsing.errors import ParseError, ParseTargetNotFound
from indexa.parsing.router import parse_bytes
from indexa.parsing.types import (
    ParserLimits,
    StoredExtraction,
    canonical_json,
)
from indexa.storage.database import DatabaseSession


def _now_ms() -> int:
    return int(datetime.now(UTC).timestamp() * 1000)


class ParsingService:
    """Parse ContentVersions into immutable Extractions in one Knowledge Base."""

    def __init__(
        self,
        session: DatabaseSession,
        blobs: BlobStore,
        *,
        clock: Callable[[], int] | None = None,
        limits: ParserLimits | None = None,
    ) -> None:
        self._session = session
        self._blobs = blobs
        self._clock = clock or _now_ms
        self._limits = limits or ParserLimits()

    def parse_content_version(self, scope: Scope, content_version_id: str) -> StoredExtraction:
        """Parse one ContentVersion and store it as the current Extraction.

        Raises :class:`ParseTargetNotFound` when the version is not in scope and
        :class:`ParseError` with a stable reason when the bytes cannot be parsed.
        A failed parse leaves the previous current Extraction untouched.
        """
        with self._session.transaction():
            return self._parse(scope, content_version_id)

    def _parse(self, scope: Scope, content_version_id: str) -> StoredExtraction:
        version = self._session.content(scope).get_version(content_version_id)
        if version is None:
            raise ParseTargetNotFound(content_version_id)
        document = self._session.documents(scope).get(version["document_id"])
        if document is None:
            raise ParseTargetNotFound(content_version_id)

        data = self._read_version_bytes(scope, version)
        parsed = parse_bytes(document["title"], data, limits=self._limits)
        now = self._clock()
        extraction_id = str(uuid.uuid4())
        extractions = self._session.extractions(scope)
        extractions.retire_current(content_version_id)
        extractions.insert_extraction(
            extraction_id=extraction_id,
            content_version_id=content_version_id,
            parser_name=parsed.parser_name,
            parser_version=parsed.parser_version,
            config_hash=parsed.config_hash,
            text=parsed.text,
            text_hash=parsed.text_hash,
            offset_encoding_version=parsed.offset_encoding_version,
            page_map=canonical_json(list(parsed.page_map)),
            sections_json=canonical_json(list(parsed.sections)),
            tables_json=canonical_json(list(parsed.tables)),
            created_at=now,
        )
        return StoredExtraction(
            extraction_id=extraction_id,
            content_version_id=content_version_id,
            document_id=version["document_id"],
            parser_name=parsed.parser_name,
            parser_version=parsed.parser_version,
            config_hash=parsed.config_hash,
            text=parsed.text,
            text_hash=parsed.text_hash,
            offset_encoding_version=parsed.offset_encoding_version,
            page_map=parsed.page_map,
            sections=parsed.sections,
            tables=parsed.tables,
            created_at=now,
        )

    def _read_version_bytes(self, scope: Scope, version: Any) -> bytes:
        max_bytes = self._limits.max_input_bytes
        blob_ref = version["blob_ref"]
        if blob_ref is not None:
            try:
                data = self._blobs.read(scope.kb_id, blob_ref, max_bytes=max_bytes)
            except BlobTooLarge as error:
                raise ParseError("input-too-large", str(error)) from error
            except BlobStoreError as error:
                raise ParseError("source-unavailable", str(error)) from error
            self._verify_content(version, data)
            return data

        # Linked storage without a snapshot: the source's own bytes are the only
        # copy, and they are accepted only when they still match this version.
        source_id = version["source_id"]
        locations = self._session.sources(scope).current_locations(source_id)
        saw_a_file = False
        for location in locations:
            try:
                with open(location["path"], "rb") as handle:
                    data = handle.read(max_bytes + 1)
            except OSError:
                continue
            if len(data) > max_bytes:
                raise ParseError(
                    "input-too-large",
                    f"the linked file exceeds the {max_bytes}-byte input limit",
                )
            saw_a_file = True
            if self._matches_hash(version, data):
                return data
        if saw_a_file:
            raise ParseError(
                "source-changed",
                "the linked file no longer has the ContentVersion's bytes; "
                "enable snapshots to parse old versions",
            )
        raise ParseError(
            "source-unavailable",
            "the linked file is not readable at any current location; "
            "enable snapshots to parse old versions",
        )

    @staticmethod
    def _verify_content(version: Any, data: bytes) -> None:
        if not ParsingService._matches_hash(version, data):
            raise ParseError(
                "content-mismatch",
                "the stored bytes do not match the ContentVersion's content hash",
            )

    @staticmethod
    def _matches_hash(version: Any, data: bytes) -> bool:
        if version["hash_algo"] != "sha256":
            raise ParseError(
                "unsupported-hash-algo",
                f"cannot verify bytes for hash algorithm {version['hash_algo']!r}",
            )
        return hashlib.sha256(data).hexdigest() == version["content_hash"]
