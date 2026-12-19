"""Index generations, their active pointer, and rebuild state (ADR-008)."""

from __future__ import annotations

import sqlite3

from indexa.storage.repositories.base import ScopedRepository

GENERATION_COLUMNS = (
    "id, embedding_model, dimensions, chunker_version, state, is_active, created_at, activated_at"
)


class GenerationRepository(ScopedRepository):
    """Scoped access to the IndexGenerations of one Knowledge Base."""

    TABLE = "index_generations"

    def create(
        self,
        *,
        generation_id: str,
        embedding_model: str,
        dimensions: int,
        chunker_version: str,
        created_at: int,
    ) -> None:
        """Create a building generation. It is never active until verified."""
        self._insert(
            self.TABLE,
            {
                "id": generation_id,
                "embedding_model": embedding_model,
                "dimensions": dimensions,
                "chunker_version": chunker_version,
                "state": "building",
                "is_active": 0,
                "created_at": created_at,
            },
        )

    def get(self, generation_id: str) -> sqlite3.Row | None:
        """Return one generation in scope, or ``None``."""
        return self._select_one(self.TABLE, GENERATION_COLUMNS, "id = ?", (generation_id,))

    def active(self) -> sqlite3.Row | None:
        """Return the active generation of this Knowledge Base, or ``None``."""
        return self._select_one(self.TABLE, GENERATION_COLUMNS, "is_active = 1")

    def list(self) -> list[sqlite3.Row]:
        """Return every generation in creation order (oldest first)."""
        return self._select(self.TABLE, GENERATION_COLUMNS, order_by="created_at, id")

    def set_state(self, generation_id: str, state: str, *, activated_at: int | None = None) -> bool:
        """Change a generation's lifecycle state without activating it."""
        assignments: dict[str, object] = {"state": state}
        if activated_at is not None:
            assignments["activated_at"] = activated_at
        return self._modify(self.TABLE, assignments, "id = ?", (generation_id,)) > 0

    def activate(self, generation_id: str, *, activated_at: int) -> bool:
        """Atomically retire the current active generation and activate a ready one.

        The caller checks that the generation is complete before calling. SQLite
        enforces the single active generation with a partial unique index and the
        ``is_active = 0 OR state = 'ready'`` check.
        """
        if self.active() is not None:
            self._modify(
                self.TABLE,
                {"state": "retired", "is_active": 0},
                "is_active = 1",
                (),
            )
        return (
            self._modify(
                self.TABLE,
                {"state": "ready", "is_active": 1, "activated_at": activated_at},
                "id = ? AND state = 'building'",
                (generation_id,),
            )
            > 0
        )
