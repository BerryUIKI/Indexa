"""Immutable Extractions of ContentVersions (ADR-004, ADR-006).

An Extraction is never rewritten in meaning. Re-parsing retires the previous
current row and inserts a new one, so evidence bound to the old row stays
resolvable. The table's trigger rejects any change other than the current flag.
"""

from __future__ import annotations

import sqlite3

from indexa.storage.repositories.base import ScopedRepository

EXTRACTION_COLUMNS = (
    "id, content_version_id, parser_name, parser_version, config_hash, text, text_hash, "
    "offset_encoding_version, page_map, sections_json, tables_json, is_current, created_at"
)

INDEXABLE_SELECT = (
    "extractions AS x"
    " JOIN content_versions AS c"
    " ON c.tenant_id = x.tenant_id AND c.kb_id = x.kb_id AND c.id = x.content_version_id"
)
INDEXABLE_COLUMNS = (
    "x.id, x.content_version_id, x.parser_name, x.parser_version, x.config_hash, x.text,"
    " x.text_hash, x.offset_encoding_version, x.page_map, x.sections_json, x.tables_json,"
    " x.is_current, x.created_at, c.document_id AS document_id, c.source_id AS source_id,"
    " c.content_hash AS content_hash"
)


class ExtractionRepository(ScopedRepository):
    """Scoped access to the Extractions of one Knowledge Base."""

    TABLE = "extractions"

    def get(self, extraction_id: str) -> sqlite3.Row | None:
        """Return one Extraction in the current Knowledge Base, or ``None``."""
        return self._select_one(self.TABLE, EXTRACTION_COLUMNS, "id = ?", (extraction_id,))

    def current_for_version(self, content_version_id: str) -> sqlite3.Row | None:
        """Return the current Extraction of one ContentVersion, or ``None``."""
        return self._select_one(
            self.TABLE,
            EXTRACTION_COLUMNS,
            "content_version_id = ? AND is_current = 1",
            (content_version_id,),
        )

    def for_version(self, content_version_id: str) -> list[sqlite3.Row]:
        """Return every Extraction of one ContentVersion, oldest first."""
        return self._select(
            self.TABLE,
            EXTRACTION_COLUMNS,
            "content_version_id = ?",
            (content_version_id,),
            order_by="created_at, id",
        )

    def current_indexable(self) -> list[sqlite3.Row]:
        """Return current Extractions of current ContentVersions for indexing."""
        return self._select(
            INDEXABLE_SELECT,
            INDEXABLE_COLUMNS,
            "x.is_current = 1 AND c.is_current = 1",
            order_by="c.document_id, x.id",
            alias="x.",
        )

    def retire_current(self, content_version_id: str) -> int:
        """Mark the current Extraction of a ContentVersion as history."""
        return self._modify(
            self.TABLE,
            {"is_current": 0},
            "content_version_id = ? AND is_current = 1",
            (content_version_id,),
        )

    def insert_extraction(
        self,
        *,
        extraction_id: str,
        content_version_id: str,
        parser_name: str,
        parser_version: str,
        config_hash: str,
        text: str,
        text_hash: str,
        offset_encoding_version: str,
        page_map: str,
        sections_json: str,
        tables_json: str,
        created_at: int,
    ) -> None:
        """Insert a new immutable Extraction and make it current."""
        self._insert(
            self.TABLE,
            {
                "id": extraction_id,
                "content_version_id": content_version_id,
                "parser_name": parser_name,
                "parser_version": parser_version,
                "config_hash": config_hash,
                "text": text,
                "text_hash": text_hash,
                "offset_encoding_version": offset_encoding_version,
                "page_map": page_map,
                "sections_json": sections_json,
                "tables_json": tables_json,
                "is_current": 1,
                "created_at": created_at,
            },
        )
