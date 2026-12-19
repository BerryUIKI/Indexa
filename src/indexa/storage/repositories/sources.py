"""Source and location reads and writes (ADR-004, ADR-014)."""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence

from indexa.storage.repositories.base import ScopedRepository

SOURCE_COLUMNS = "id, name, origin_type, storage_mode, keep_snapshot, state, created_at, updated_at"

LOCATION_COLUMNS = "id, path, volume_id, file_id, first_seen_at, last_seen_at"

LOCATION_STATE_COLUMNS = (
    "id, source_id, path, path_nfc, volume_id, file_id, link_target, is_current, "
    "first_seen_at, last_seen_at, missing_since, size_bytes, mtime_ns"
)


class SourceRepository(ScopedRepository):
    """Scoped access to the Sources of one Knowledge Base."""

    TABLE = "sources"
    LOCATIONS = "source_locations"

    def get(self, source_id: str) -> sqlite3.Row | None:
        """Return one Source in the current Knowledge Base, or ``None``."""
        return self._select_one(self.TABLE, SOURCE_COLUMNS, "id = ?", (source_id,))

    def all(self) -> list[sqlite3.Row]:
        """Return every Source in the current Knowledge Base, ordered by id."""
        return self._select(self.TABLE, SOURCE_COLUMNS, order_by="id")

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

    def create(
        self,
        *,
        source_id: str,
        name: str,
        origin_type: str,
        storage_mode: str,
        keep_snapshot: bool,
        state: str,
        created_at: int,
    ) -> None:
        """Register a new Source. The creator is the principal on the scope."""
        self._insert(
            self.TABLE,
            {
                "id": source_id,
                "name": name,
                "origin_type": origin_type,
                "storage_mode": storage_mode,
                "keep_snapshot": int(keep_snapshot),
                "state": state,
                "created_by": self.scope.principal_id,
                "created_at": created_at,
                "updated_at": created_at,
            },
        )

    def set_state(self, source_id: str, state: str, updated_at: int) -> bool:
        """Set the lifecycle state of one Source in scope."""
        return (
            self._modify(
                self.TABLE, {"state": state, "updated_at": updated_at}, "id = ?", (source_id,)
            )
            > 0
        )

    def touch(self, source_id: str, updated_at: int) -> bool:
        """Record that a Source was observed again."""
        return self._modify(self.TABLE, {"updated_at": updated_at}, "id = ?", (source_id,)) > 0

    def current_locations(self, source_id: str) -> list[sqlite3.Row]:
        """Return every current path observation for one Source.

        A Source may have several: hard links give one file id several paths
        (ADR-014).
        """
        return self._select(
            self.LOCATIONS,
            LOCATION_COLUMNS,
            "source_id = ? AND is_current = 1",
            (source_id,),
            order_by="path",
        )

    def locations(self) -> list[sqlite3.Row]:
        """Return every location observation in scope, current and historical."""
        return self._select(
            self.LOCATIONS,
            LOCATION_STATE_COLUMNS,
            order_by="path_nfc, last_seen_at, id",
        )

    def add_location(
        self,
        *,
        location_id: str,
        source_id: str,
        path: str,
        path_nfc: str,
        volume_id: str | None,
        file_id: str | None,
        size_bytes: int | None,
        mtime_ns: int | None,
        observed_at: int,
    ) -> None:
        """Record a current path observation for a Source in scope."""
        self._insert(
            self.LOCATIONS,
            {
                "id": location_id,
                "source_id": source_id,
                "path": path,
                "path_nfc": path_nfc,
                "volume_id": volume_id,
                "file_id": file_id,
                "is_current": 1,
                "first_seen_at": observed_at,
                "last_seen_at": observed_at,
                "size_bytes": size_bytes,
                "mtime_ns": mtime_ns,
            },
        )

    def refresh_location(
        self,
        location_id: str,
        *,
        path: str,
        volume_id: str | None,
        file_id: str | None,
        size_bytes: int | None,
        mtime_ns: int | None,
        last_seen_at: int,
    ) -> bool:
        """Refresh a current location's path, native identity, and file metadata."""
        return (
            self._modify(
                self.LOCATIONS,
                {
                    "path": path,
                    "volume_id": volume_id,
                    "file_id": file_id,
                    "size_bytes": size_bytes,
                    "mtime_ns": mtime_ns,
                    "last_seen_at": last_seen_at,
                },
                "id = ? AND is_current = 1",
                (location_id,),
            )
            > 0
        )

    def touch_location(self, location_id: str, *, last_seen_at: int) -> bool:
        """Record that an unchanged current location was seen again."""
        return (
            self._modify(
                self.LOCATIONS,
                {"last_seen_at": last_seen_at},
                "id = ? AND is_current = 1",
                (location_id,),
            )
            > 0
        )

    def retire_location(self, location_id: str, *, missing_since: int) -> bool:
        """Close a current location; the row stays as history (ADR-014 rule 4)."""
        return (
            self._modify(
                self.LOCATIONS,
                {"is_current": 0, "missing_since": missing_since},
                "id = ? AND is_current = 1",
                (location_id,),
            )
            > 0
        )


def _state_filter(state: str | None) -> tuple[str, Sequence[object]]:
    if state is None:
        return "", ()
    return "state = ?", (state,)
