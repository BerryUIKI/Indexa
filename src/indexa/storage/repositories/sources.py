"""Source and location reads (ADR-004)."""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence

from indexa.storage.repositories.base import ScopedRepository

SOURCE_COLUMNS = "id, name, origin_type, storage_mode, keep_snapshot, state, created_at, updated_at"

LOCATION_COLUMNS = "id, path, volume_id, file_id, first_seen_at, last_seen_at"


class SourceRepository(ScopedRepository):
    """Scoped access to the Sources of one Knowledge Base."""

    TABLE = "sources"

    def get(self, source_id: str) -> sqlite3.Row | None:
        """Return one Source in the current Knowledge Base, or ``None``."""
        return self._select_one(self.TABLE, SOURCE_COLUMNS, "id = ?", (source_id,))

    def list(self, *, state: str | None = None, limit: int, offset: int) -> list[sqlite3.Row]:
        """Return one page of Sources, optionally filtered by state."""
        where, params = _state_filter(state)
        return self._select(
            self.TABLE,
            SOURCE_COLUMNS,
            where,
            params,
            order_by="name, id",
            limit=limit,
            offset=offset,
        )

    def count(self, *, state: str | None = None) -> int:
        """Return the number of Sources in the current Knowledge Base."""
        where, params = _state_filter(state)
        return self._count(self.TABLE, where, params)

    def current_locations(self, source_id: str) -> list[sqlite3.Row]:
        """Return every current path observation for one Source.

        A Source may have several: hard links give one file id several paths
        (ADR-014).
        """
        return self._select(
            "source_locations",
            LOCATION_COLUMNS,
            "source_id = ? AND is_current = 1",
            (source_id,),
            order_by="path",
        )


def _state_filter(state: str | None) -> tuple[str, Sequence[object]]:
    if state is None:
        return "", ()
    return "state = ?", (state,)
