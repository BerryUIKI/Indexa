"""Persisted background jobs (ADR-008, issue #16).

A job row is the durable state a worker resumes from. ``payload`` is the input,
``checkpoint`` is resumable progress state owned by the worker, and ``result`` is
the finished outcome. Running jobs left by a dead process are returned to the
queue at startup because one core process owns the database.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence

from indexa.storage.repositories.base import ScopedRepository

JOB_COLUMNS = (
    "id, kind, state, payload, checkpoint, result, progress, total, attempts, error, "
    "created_at, started_at, updated_at, finished_at"
)


class JobRepository(ScopedRepository):
    """Scoped access to the background jobs of one Knowledge Base."""

    TABLE = "jobs"

    def create(
        self,
        *,
        job_id: str,
        kind: str,
        payload: str,
        created_at: int,
    ) -> None:
        """Queue a new job."""
        self._insert(
            self.TABLE,
            {
                "id": job_id,
                "kind": kind,
                "state": "queued",
                "payload": payload,
                "created_at": created_at,
                "updated_at": created_at,
            },
        )

    def get(self, job_id: str) -> sqlite3.Row | None:
        """Return one job in scope, or ``None``."""
        return self._select_one(self.TABLE, JOB_COLUMNS, "id = ?", (job_id,))

    def list(
        self,
        *,
        state: str | None = None,
        kind: str | None = None,
        limit: int,
        offset: int,
    ) -> list[sqlite3.Row]:
        """Return one page of jobs, newest first."""
        where, params = _job_filter(state, kind)
        return self._select(
            self.TABLE,
            JOB_COLUMNS,
            where,
            params,
            order_by="created_at DESC, id DESC",
            limit=limit,
            offset=offset,
        )

    def count(self, *, state: str | None = None, kind: str | None = None) -> int:
        """Return the number of matching jobs in scope."""
        where, params = _job_filter(state, kind)
        return self._count(self.TABLE, where, params)

    def claim_next(self, now: int) -> sqlite3.Row | None:
        """Move the oldest queued job to ``running`` and return it atomically.

        Callers run this inside a transaction so two workers cannot claim the
        same row.
        """
        rows = self._select(
            self.TABLE,
            JOB_COLUMNS,
            "state = 'queued'",
            order_by="created_at, id",
            limit=1,
        )
        if not rows:
            return None
        job_id = rows[0]["id"]
        changed = self._modify(
            self.TABLE,
            {"state": "running", "started_at": now, "updated_at": now},
            "id = ? AND state = 'queued'",
            (job_id,),
        )
        if changed == 0:
            return None
        return self.get(job_id)

    def recover_running(self, now: int) -> int:
        """Return jobs left running by a dead process to the queue."""
        return self._modify(
            self.TABLE,
            {"state": "queued", "updated_at": now},
            "state = 'running'",
            (),
        )

    def set_progress(
        self,
        job_id: str,
        *,
        progress: int,
        total: int,
        checkpoint: str,
        updated_at: int,
    ) -> None:
        """Persist resumable progress and checkpoint."""
        self._modify(
            self.TABLE,
            {
                "progress": progress,
                "total": total,
                "checkpoint": checkpoint,
                "updated_at": updated_at,
            },
            "id = ? AND state = 'running'",
            (job_id,),
        )

    def succeed(self, job_id: str, *, result: str, updated_at: int) -> None:
        """Mark a running job succeeded and store its result."""
        self._modify(
            self.TABLE,
            {
                "state": "succeeded",
                "result": result,
                "error": None,
                "updated_at": updated_at,
                "finished_at": updated_at,
            },
            "id = ? AND state = 'running'",
            (job_id,),
        )

    def fail(self, job_id: str, *, error: str, result: str, updated_at: int) -> None:
        """Mark a running job failed and record its error and partial result."""
        row = self.get(job_id)
        attempts = int(row["attempts"]) + 1 if row is not None else 0
        self._modify(
            self.TABLE,
            {
                "state": "failed",
                "attempts": attempts,
                "error": error,
                "result": result,
                "updated_at": updated_at,
                "finished_at": updated_at,
            },
            "id = ? AND state = 'running'",
            (job_id,),
        )


def _job_filter(state: str | None, kind: str | None) -> tuple[str, Sequence[object]]:
    clauses: list[str] = []
    params: list[object] = []
    if state is not None:
        clauses.append("state = ?")
        params.append(state)
    if kind is not None:
        clauses.append("kind = ?")
        params.append(kind)
    return " AND ".join(clauses), tuple(params)
