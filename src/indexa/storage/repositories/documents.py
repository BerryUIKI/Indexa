"""Document reads (ADR-004)."""

from __future__ import annotations

import sqlite3

from indexa.storage.repositories.base import ScopedRepository

DOCUMENT_COLUMNS = "id, source_id, title, media_type, language, created_at"


class DocumentRepository(ScopedRepository):
    """Scoped access to the Documents of one Knowledge Base."""

    TABLE = "documents"

    def get(self, document_id: str) -> sqlite3.Row | None:
        """Return one Document in the current Knowledge Base, or ``None``."""
        return self._select_one(self.TABLE, DOCUMENT_COLUMNS, "id = ?", (document_id,))

    def list_for_source(self, source_id: str) -> list[sqlite3.Row]:
        """Return the Documents produced by one Source."""
        return self._select(
            self.TABLE, DOCUMENT_COLUMNS, "source_id = ?", (source_id,), order_by="id"
        )

    def count(self) -> int:
        """Return the number of Documents in the current Knowledge Base."""
        row = self._select_one(self.TABLE, "COUNT(*) AS total")
        return int(row["total"]) if row is not None else 0
