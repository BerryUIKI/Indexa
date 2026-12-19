"""Document reads and writes (ADR-004)."""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence

from indexa.storage.repositories.base import ScopedRepository

DOCUMENT_COLUMNS = "id, source_id, title, media_type, language, created_at"


class DocumentRepository(ScopedRepository):
    """Scoped access to the Documents of one Knowledge Base."""

    TABLE = "documents"

    def get(self, document_id: str) -> sqlite3.Row | None:
        """Return one Document in the current Knowledge Base, or ``None``."""
        return self._select_one(self.TABLE, DOCUMENT_COLUMNS, "id = ?", (document_id,))

    def for_source(self, source_id: str) -> sqlite3.Row | None:
        """Return the Document produced by one Source, or ``None``."""
        rows = self._select(
            self.TABLE, DOCUMENT_COLUMNS, "source_id = ?", (source_id,), order_by="id", limit=1
        )
        return rows[0] if rows else None

    def list(self, *, source_id: str | None = None, limit: int, offset: int) -> list[sqlite3.Row]:
        """Return one page of Documents, optionally restricted to one Source."""
        where, params = _source_filter(source_id)
        return self._select(
            self.TABLE,
            DOCUMENT_COLUMNS,
            where,
            params,
            order_by="title, id",
            limit=limit,
            offset=offset,
        )

    def count(self, *, source_id: str | None = None) -> int:
        """Return the number of Documents in the current Knowledge Base."""
        where, params = _source_filter(source_id)
        return self._count(self.TABLE, where, params)

    def create(
        self,
        *,
        document_id: str,
        source_id: str,
        title: str,
        media_type: str | None,
        language: str | None,
        created_at: int,
    ) -> None:
        """Create the Document produced by a Source in scope."""
        self._insert(
            self.TABLE,
            {
                "id": document_id,
                "source_id": source_id,
                "title": title,
                "media_type": media_type,
                "language": language,
                "created_at": created_at,
            },
        )


def _source_filter(source_id: str | None) -> tuple[str, Sequence[object]]:
    if source_id is None:
        return "", ()
    return "source_id = ?", (source_id,)
