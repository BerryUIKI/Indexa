"""Knowledge Base reads (ADR-002, ADR-012).

``knowledge_bases`` has no ``kb_id`` column: it is the root that every KB scope
points at, so its repository is tenant-scoped rather than KB-scoped.
"""

from __future__ import annotations

import sqlite3

from indexa.storage.repositories.base import TenantScopedRepository

KNOWLEDGE_BASE_COLUMNS = "id, name, description, snapshot_mode, created_at, updated_at"


class KnowledgeBaseRepository(TenantScopedRepository):
    """Tenant-scoped access to the Knowledge Bases of one installation."""

    TABLE = "knowledge_bases"

    def get(self, kb_id: str) -> sqlite3.Row | None:
        """Return one Knowledge Base in the current tenant, or ``None``."""
        return self._select_one(self.TABLE, KNOWLEDGE_BASE_COLUMNS, "id = ?", (kb_id,))

    def list(self, *, limit: int, offset: int) -> list[sqlite3.Row]:
        """Return one page of Knowledge Bases, ordered by name."""
        return self._select(
            self.TABLE,
            KNOWLEDGE_BASE_COLUMNS,
            order_by="name, id",
            limit=limit,
            offset=offset,
        )

    def count(self) -> int:
        """Return the number of Knowledge Bases in the current tenant."""
        return self._count(self.TABLE)
