"""Transactional outbox for the Qdrant index (ADR-008).

Every chunk change commits with an outbox row in the same SQLite transaction.
The worker claims rows with a lease, applies them idempotently, and marks them
applied; repeated failures back off exponentially and end in ``dead`` rows that
remain visible until retried. The outbox is append-only in meaning.
"""

from __future__ import annotations

import sqlite3

from indexa.storage.repositories.base import ScopedRepository

OUTBOX_COLUMNS = (
    "id, generation_id, op, chunk_id, payload_hash, state, attempts, available_at, "
    "lease_owner, lease_until, created_at, applied_at"
)

OUTBOX_STATES = ("pending", "leased", "applied", "dead")


class IndexOutboxRepository(ScopedRepository):
    """Scoped access to the index outbox of one Knowledge Base."""

    TABLE = "index_outbox"

    def insert_upsert(
        self,
        *,
        generation_id: str,
        chunk_id: str,
        payload_hash: str,
        created_at: int,
        available_at: int | None = None,
    ) -> None:
        """Enqueue an idempotent point upsert."""
        self._insert(
            self.TABLE,
            {
                "generation_id": generation_id,
                "op": "upsert",
                "chunk_id": chunk_id,
                "payload_hash": payload_hash,
                "state": "pending",
                "attempts": 0,
                "available_at": created_at if available_at is None else available_at,
                "created_at": created_at,
            },
        )

    def insert_delete(self, *, generation_id: str, chunk_id: str, created_at: int) -> None:
        """Enqueue an idempotent point delete."""
        self._insert(
            self.TABLE,
            {
                "generation_id": generation_id,
                "op": "delete",
                "chunk_id": chunk_id,
                "state": "pending",
                "attempts": 0,
                "available_at": created_at,
                "created_at": created_at,
            },
        )

    def insert_drop_collection(self, *, generation_id: str, created_at: int) -> None:
        """Enqueue a collection drop for a deleted Knowledge Base."""
        self._insert(
            self.TABLE,
            {
                "generation_id": generation_id,
                "op": "drop_collection",
                "state": "pending",
                "attempts": 0,
                "available_at": created_at,
                "created_at": created_at,
            },
        )

    def counts(self, generation_id: str | None = None) -> dict[str, int]:
        """Return the number of rows in each state, optionally for one generation."""
        counts = {state: 0 for state in OUTBOX_STATES}
        for state in OUTBOX_STATES:
            if generation_id is None:
                counts[state] = self._count(self.TABLE, "state = ?", (state,))
            else:
                counts[state] = self._count(
                    self.TABLE, "generation_id = ? AND state = ?", (generation_id, state)
                )
        return counts

    def dead_letters(self, *, limit: int = 100) -> list[sqlite3.Row]:
        """Return dead-letter rows in creation order."""
        return self._select(
            self.TABLE, OUTBOX_COLUMNS, "state = 'dead'", order_by="id", limit=limit
        )

    def pending(
        self, now: int, *, limit: int, generation_id: str | None = None
    ) -> list[sqlite3.Row]:
        """Return pending rows that are due, oldest first."""
        if generation_id is None:
            return self._select(
                self.TABLE,
                OUTBOX_COLUMNS,
                "state = 'pending' AND available_at <= ?",
                (now,),
                order_by="id",
                limit=limit,
            )
        return self._select(
            self.TABLE,
            OUTBOX_COLUMNS,
            "generation_id = ? AND state = 'pending' AND available_at <= ?",
            (generation_id, now),
            order_by="id",
            limit=limit,
        )

    def lease(self, row_ids: list[int], *, owner: str, lease_until: int, now: int) -> int:
        """Lease pending rows atomically for one worker."""
        if not row_ids:
            return 0
        placeholders = ", ".join("?" for _ in row_ids)
        return self._modify(
            self.TABLE,
            {"state": "leased", "lease_owner": owner, "lease_until": lease_until},
            f"id IN ({placeholders}) AND state = 'pending' AND available_at <= ?",
            (*row_ids, now),
        )

    def mark_applied(self, row_id: int, *, applied_at: int) -> bool:
        """Mark a leased row applied."""
        return (
            self._modify(
                self.TABLE,
                {
                    "state": "applied",
                    "applied_at": applied_at,
                    "lease_owner": None,
                    "lease_until": None,
                },
                "id = ? AND state = 'leased'",
                (row_id,),
            )
            > 0
        )

    def mark_failed(
        self,
        row_id: int,
        *,
        attempts: int,
        state: str,
        available_at: int,
    ) -> bool:
        """Record a failed attempt: pending with backoff, or dead."""
        return (
            self._modify(
                self.TABLE,
                {
                    "state": state,
                    "attempts": attempts,
                    "available_at": available_at,
                    "lease_owner": None,
                    "lease_until": None,
                },
                "id = ? AND state = 'leased'",
                (row_id,),
            )
            > 0
        )

    def release_expired(self, now: int) -> int:
        """Return expired leases to pending."""
        return self._modify(
            self.TABLE,
            {"state": "pending", "lease_owner": None, "lease_until": None},
            "state = 'leased' AND lease_until <= ?",
            (now,),
        )

    def release_leases(self) -> int:
        """Return every leased row to pending.

        One process owns the index, so on worker start or job resume any leased
        row belongs to a dead attempt and is safe to reclaim.
        """
        return self._modify(
            self.TABLE,
            {"state": "pending", "lease_owner": None, "lease_until": None},
            "state = 'leased'",
            (),
        )

    def has_open_upsert(self, generation_id: str, chunk_id: str) -> bool:
        """Whether an upsert for this chunk is already pending or leased."""
        row = self._select_one(
            self.TABLE,
            "id",
            "generation_id = ? AND chunk_id = ? AND op = 'upsert' "
            "AND state IN ('pending', 'leased')",
            (generation_id, chunk_id),
        )
        return row is not None

    def retry_dead(self, now: int) -> int:
        """Return dead-letter rows to pending with a fresh attempt budget."""
        return self._modify(
            self.TABLE,
            {"state": "pending", "attempts": 0, "available_at": now},
            "state = 'dead'",
            (),
        )
