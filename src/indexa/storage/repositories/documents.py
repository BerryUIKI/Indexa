"""Document reads (ADR-004)."""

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


def _source_filter(source_id: str | None) -> tuple[str, Sequence[object]]:
    if source_id is None:
        return "", ()
    return "source_id = ?", (source_id,)
