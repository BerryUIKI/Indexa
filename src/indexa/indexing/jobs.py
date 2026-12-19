"""Persisted import, parse, and index jobs (ADR-008, issue #16).

A job row survives a restart. ``JobRunner`` claims the oldest queued job, runs
its kind with periodic checkpoint writes, and records success or a visible
failure. Running jobs left by a dead process are returned to the queue; parse
and index jobs resume from their checkpoints and idempotent persisted rows.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from indexa.domain.scope import Scope
from indexa.indexing.chunker import Chunker
from indexa.indexing.embedding import Embedder
from indexa.indexing.service import IndexingError, IndexingService
from indexa.indexing.vector_store import VectorStore
from indexa.ingestion import BlobStore, IngestionService
from indexa.parsing import ParseError, ParseTargetNotFound, ParsingService
from indexa.storage.database import DatabaseSession

JOB_KINDS = ("import", "parse", "index")


class JobError(RuntimeError):
    """A job payload or its execution environment is invalid."""


@dataclass(frozen=True, slots=True)
class JobOutcome:
    succeeded: bool
    result: dict[str, object]
    error: str | None = None


def _now_ms() -> int:
    return int(datetime.now(UTC).timestamp() * 1000)


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


class JobService:
    """Create durable jobs in one Knowledge Base."""

    def __init__(self, session: DatabaseSession, *, clock: Callable[[], int] | None = None) -> None:
        self._session = session
        self._clock = clock or _now_ms

    def create(self, scope: Scope, kind: str, payload: dict[str, object]) -> str:
        """Queue a job and return its id."""
        if kind not in JOB_KINDS:
            raise JobError(f"unknown job kind: {kind!r}")
        job_id = str(uuid.uuid4())
        now = self._clock()
        with self._session.transaction():
            self._session.jobs(scope).create(
                job_id=job_id, kind=kind, payload=_json(payload), created_at=now
            )
        return job_id

    def create_import_job(
        self,
        scope: Scope,
        *,
        path: str,
        storage_mode: str = "managed",
        keep_snapshot: bool = False,
    ) -> str:
        return self.create(
            scope,
            "import",
            {
                "path": path,
                "storage_mode": storage_mode,
                "keep_snapshot": bool(keep_snapshot),
            },
        )

    def create_parse_job(self, scope: Scope, *, content_version_id: str | None = None) -> str:
        payload: dict[str, object] = {}
        if content_version_id is not None:
            payload["content_version_id"] = content_version_id
        return self.create(scope, "parse", payload)

    def create_index_job(
        self,
        scope: Scope,
        *,
        embedder: Embedder,
        chunker: Chunker | None = None,
    ) -> str:
        """Queue an index generation build for the configured embedding tier."""
        chunker = chunker or Chunker()
        return self.create(
            scope,
            "index",
            {
                "embedding_model": embedder.identity,
                "dimensions": embedder.dimensions,
                "chunker_version": chunker.version,
            },
        )


class JobRunner:
    """Claim and run queued jobs for one Knowledge Base."""

    def __init__(
        self,
        session: DatabaseSession,
        blobs: BlobStore,
        store: VectorStore,
        embedder: Embedder,
        *,
        chunker: Chunker | None = None,
        clock: Callable[[], int] | None = None,
    ) -> None:
        self._session = session
        self._blobs = blobs
        self._store = store
        self._embedder = embedder
        self._chunker = chunker or Chunker()
        self._clock = clock or _now_ms

    def recover(self, scope: Scope) -> int:
        """Return running jobs left by a dead process to the queue."""
        with self._session.transaction():
            return self._session.jobs(scope).recover_running(self._clock())

    def run_next(self, scope: Scope) -> str | None:
        """Claim and run the oldest queued job; return its id or ``None``."""
        with self._session.transaction():
            job = self._session.jobs(scope).claim_next(self._clock())
        if job is None:
            return None
        self._execute(scope, job)
        return str(job["id"])

    def _execute(self, scope: Scope, job: Any) -> None:
        payload = json.loads(job["payload"] or "{}")
        checkpoint = json.loads(job["checkpoint"] or "{}")
        kind = job["kind"]
        try:
            if kind == "import":
                outcome = self._run_import(scope, job, payload)
            elif kind == "parse":
                outcome = self._run_parse(scope, job, payload, checkpoint)
            elif kind == "index":
                outcome = self._run_index(scope, job, payload, checkpoint)
            else:
                outcome = JobOutcome(False, {}, f"unknown job kind: {kind!r}")
        except Exception as error:
            outcome = JobOutcome(False, {}, f"{type(error).__name__}: {error}")
        now = self._clock()
        jobs = self._session.jobs(scope)
        with self._session.transaction():
            if outcome.succeeded:
                jobs.succeed(job["id"], result=_json(outcome.result), updated_at=now)
            else:
                jobs.fail(
                    job["id"],
                    error=outcome.error or "job failed",
                    result=_json(outcome.result),
                    updated_at=now,
                )

    def _save_progress(
        self,
        scope: Scope,
        job_id: str,
        *,
        progress: int,
        total: int,
        checkpoint: dict[str, object],
    ) -> None:
        with self._session.transaction():
            self._session.jobs(scope).set_progress(
                job_id,
                progress=progress,
                total=total,
                checkpoint=_json(checkpoint),
                updated_at=self._clock(),
            )

    def _run_import(self, scope: Scope, job: Any, payload: dict[str, object]) -> JobOutcome:
        path = payload.get("path")
        if not isinstance(path, str) or not path:
            raise JobError("import job requires a path")
        service = IngestionService(self._session, self._blobs, clock=self._clock)
        report = service.import_path(
            scope,
            path,
            storage_mode=payload.get("storage_mode", "managed"),  # type: ignore[arg-type]
            keep_snapshot=bool(payload.get("keep_snapshot", False)),
        )
        result: dict[str, object] = {
            "path": report.path,
            "storage_mode": report.storage_mode,
            "scanned": report.scanned,
            "created": report.created,
            "moved": report.moved,
            "updated": report.updated,
            "unchanged": report.unchanged,
            "deduplicated": report.deduplicated,
            "missing": report.missing,
            "skipped": report.skipped,
            "failed": report.failed,
            "errors": [{"path": item.path, "reason": item.reason} for item in report.errors],
            "warnings": [{"path": item.path, "reason": item.reason} for item in report.warnings],
        }
        self._save_progress(scope, job["id"], progress=1, total=1, checkpoint={})
        return JobOutcome(True, result)

    def _run_parse(
        self,
        scope: Scope,
        job: Any,
        payload: dict[str, object],
        checkpoint: dict[str, object],
    ) -> JobOutcome:
        parser = ParsingService(self._session, self._blobs, clock=self._clock)
        explicit = payload.get("content_version_id")
        if "target_ids" in checkpoint:
            targets = [str(item) for item in checkpoint["target_ids"]]  # type: ignore[union-attr]
        elif isinstance(explicit, str) and explicit:
            targets = [explicit]
        else:
            targets = [
                row["id"] for row in self._session.content(scope).versions_missing_extraction()
            ]
        processed = [str(item) for item in checkpoint.get("processed", [])]
        failures = list(checkpoint.get("failures", []))
        processed_set = set(processed)
        total = len(targets)
        self._save_progress(
            scope,
            job["id"],
            progress=len(processed_set),
            total=total,
            checkpoint={
                "target_ids": targets,
                "processed": processed,
                "failures": failures,
            },
        )
        for version_id in targets:
            if version_id in processed_set:
                continue
            if not isinstance(explicit, str) and (
                self._session.extractions(scope).current_for_version(version_id) is not None
            ):
                processed_set.add(version_id)
                processed.append(version_id)
            else:
                try:
                    parser.parse_content_version(scope, version_id)
                except ParseError as error:
                    failures.append({"content_version_id": version_id, "reason": error.reason})
                    processed_set.add(version_id)
                    processed.append(version_id)
                except ParseTargetNotFound:
                    failures.append(
                        {"content_version_id": version_id, "reason": "content-version-not-found"}
                    )
                    processed_set.add(version_id)
                    processed.append(version_id)
                else:
                    processed_set.add(version_id)
                    processed.append(version_id)
            self._save_progress(
                scope,
                job["id"],
                progress=len(processed_set),
                total=total,
                checkpoint={
                    "target_ids": targets,
                    "processed": processed,
                    "failures": failures,
                },
            )
        failed = len(failures)
        result: dict[str, object] = {
            "parsed": max(0, total - failed),
            "failed": failed,
            "failures": failures,
        }
        if failed:
            reasons = sorted({str(item.get("reason")) for item in failures})
            return JobOutcome(False, result, f"{failed} document(s) failed: {', '.join(reasons)}")
        return JobOutcome(True, result)

    def _run_index(
        self,
        scope: Scope,
        job: Any,
        payload: dict[str, object],
        checkpoint: dict[str, object],
    ) -> JobOutcome:
        expected_identity = str(payload.get("embedding_model", ""))
        expected_dimensions = int(payload.get("dimensions", 0))  # type: ignore[arg-type]
        expected_chunker = str(payload.get("chunker_version", ""))
        if self._embedder.identity != expected_identity:
            raise JobError("the worker embedder does not match the queued index job")
        if self._embedder.dimensions != expected_dimensions:
            raise JobError("the worker embedder dimensions do not match the queued index job")
        if self._chunker.version != expected_chunker:
            raise JobError("the worker chunker does not match the queued index job")

        service = IndexingService(
            self._session,
            self._store,
            self._embedder,
            chunker=self._chunker,
            clock=self._clock,
        )
        generation_id = checkpoint.get("generation_id")
        if not isinstance(generation_id, str) or not generation_id:
            created = service.create_generation(scope)
            generation_id = created.generation_id
            checkpoint = {"generation_id": generation_id, "chunks": created.chunks}
            self._save_progress(
                scope, job["id"], progress=0, total=created.chunks, checkpoint=checkpoint
            )
        total_chunks = int(checkpoint.get("chunks", 0))

        def _progress(applied: int, total: int) -> None:
            self._save_progress(
                scope,
                job["id"],
                progress=min(applied, total),
                total=total,
                checkpoint=checkpoint,
            )

        try:
            service.drain_generation(scope, generation_id, progress=_progress)
            service.verify_and_activate(scope, generation_id)
        except IndexingError as error:
            with self._session.transaction():
                self._session.generations(scope).set_state(generation_id, "failed")
            return JobOutcome(
                False,
                {"generation_id": generation_id, "chunks": total_chunks},
                str(error),
            )
        result = service.generation_payload(scope, generation_id)
        result["chunks"] = total_chunks
        self._save_progress(
            scope,
            job["id"],
            progress=total_chunks,
            total=total_chunks,
            checkpoint=checkpoint,
        )
        return JobOutcome(True, result)
