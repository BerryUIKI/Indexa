"""Chunks of an IndexGeneration (ADR-004, ADR-008).

A chunk is a retrieval unit only; nothing cites a chunk (ADR-006 rule 5). The
row carries the code-point span into its Extraction, the text hash, and the
display page/section metadata.
"""

from __future__ import annotations

import sqlite3

from indexa.storage.repositories.base import ScopedRepository

CHUNK_COLUMNS = (
    "id, generation_id, extraction_id, char_start, char_end, text, text_hash, "
    "page_start, page_end, section_path, created_at"
)

# Chunk rows joined to the Document they came from, so the outbox worker can
# build the Qdrant payload without a second query from the API layer.
INDEXED_CHUNK_SELECT = (
    "chunks AS k"
    " JOIN extractions AS x"
    " ON x.tenant_id = k.tenant_id AND x.kb_id = k.kb_id AND x.id = k.extraction_id"
    " JOIN content_versions AS c"
    " ON c.tenant_id = k.tenant_id AND c.kb_id = k.kb_id AND c.id = x.content_version_id"
)
INDEXED_CHUNK_COLUMNS = (
    "k.id, k.generation_id, k.extraction_id, k.char_start, k.char_end, k.text, k.text_hash,"
    " k.page_start, k.page_end, k.section_path, k.created_at,"
    " c.document_id AS document_id, c.source_id AS source_id, c.content_hash AS content_hash"
)


class ChunkRepository(ScopedRepository):
    """Scoped access to the Chunks of one Knowledge Base."""

    TABLE = "chunks"

    def insert_chunk(
        self,
        *,
        chunk_id: str,
        generation_id: str,
        extraction_id: str,
        char_start: int,
        char_end: int,
        text: str,
        text_hash: str,
        page_start: int | None,
        page_end: int | None,
        section_path: str | None,
        created_at: int,
    ) -> None:
        """Insert one chunk row."""
        self._insert(
            self.TABLE,
            {
                "id": chunk_id,
                "generation_id": generation_id,
                "extraction_id": extraction_id,
                "char_start": char_start,
                "char_end": char_end,
                "text": text,
                "text_hash": text_hash,
                "page_start": page_start,
                "page_end": page_end,
                "section_path": section_path,
                "created_at": created_at,
            },
        )

    def get(self, chunk_id: str) -> sqlite3.Row | None:
        """Return one chunk in scope, or ``None``."""
        return self._select_one(self.TABLE, CHUNK_COLUMNS, "id = ?", (chunk_id,))

    def get_indexed(self, chunk_id: str) -> sqlite3.Row | None:
        """Return a chunk with its Document id and source ContentVersion hash."""
        return self._select_one(
            INDEXED_CHUNK_SELECT,
            INDEXED_CHUNK_COLUMNS,
            "k.id = ?",
            (chunk_id,),
            alias="k.",
        )

    def for_generation(self, generation_id: str) -> list[sqlite3.Row]:
        """Return every chunk of one generation, ordered by id."""
        return self._select(
            self.TABLE,
            CHUNK_COLUMNS,
            "generation_id = ?",
            (generation_id,),
            order_by="id",
        )

    def count_for_generation(self, generation_id: str) -> int:
        """Return how many chunks one generation has."""
        return self._count(self.TABLE, "generation_id = ?", (generation_id,))
