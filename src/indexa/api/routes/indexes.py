"""Index generation, outbox, and reconciliation endpoints (ADR-008, issue #16)."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter

from indexa.api.dependencies import (
    ChunkerDep,
    DatabaseDep,
    EmbedderDep,
    VectorStoreDep,
    open_scope,
)
from indexa.api.problems import COMMON_RESPONSES, response_document
from indexa.api.schemas import (
    GenerationSummary,
    IndexStatus,
    JobSummary,
    OutboxCounts,
    OutboxEntry,
    ReconcileResult,
    RetryDeadLetters,
)
from indexa.indexing import IndexingService, JobService

router = APIRouter(tags=["indexes"], responses=COMMON_RESPONSES)

_NO_KB = response_document("No Knowledge Base with that id exists in this installation.")


@router.post(
    "/knowledge-bases/{kb_id}/indexes",
    response_model=JobSummary,
    operation_id="startIndex",
    summary="Start building a new index generation",
    description=(
        "Queues an index job for the configured embedding tier and chunker. The "
        "worker chunks current Extractions, writes the transactional outbox, embeds "
        "points into Qdrant, verifies the generation, and atomically makes it active. "
        "The previous active generation stays active until then."
    ),
    responses={404: _NO_KB},
)
def start_index(
    kb_id: str,
    database: DatabaseDep,
    embedder: EmbedderDep,
    chunker: ChunkerDep,
) -> JobSummary:
    with database.session() as session:
        scope = open_scope(session, kb_id)
        job_id = JobService(session).create_index_job(scope, embedder=embedder, chunker=chunker)
        row = session.jobs(scope).get(job_id)
        assert row is not None
        return JobSummary.from_row(row)


@router.get(
    "/knowledge-bases/{kb_id}/index",
    response_model=IndexStatus,
    operation_id="getIndexStatus",
    summary="Show index generations, outbox counts, and dead letters",
    description=(
        "Reports the active generation, every generation of the Knowledge Base, "
        "outbox counts by state, and the visible dead-letter rows. Building "
        "generations appear with is_active false and are never queried."
    ),
    responses={404: _NO_KB},
)
def get_index_status(kb_id: str, database: DatabaseDep) -> IndexStatus:
    with database.session() as session:
        scope = open_scope(session, kb_id)
        generations = session.generations(scope)
        counts = session.outbox(scope).counts()
        rows = generations.list()
        active = next((row for row in rows if row["is_active"]), None)
        return IndexStatus(
            active=GenerationSummary.from_row(active) if active is not None else None,
            generations=[GenerationSummary.from_row(row) for row in rows],
            outbox=OutboxCounts(**counts),
            dead_letters=[
                OutboxEntry.from_row(row) for row in session.outbox(scope).dead_letters(limit=100)
            ],
        )


@router.post(
    "/knowledge-bases/{kb_id}/index/reconcile",
    response_model=ReconcileResult,
    operation_id="reconcileIndex",
    summary="Repair the active index from SQLite",
    description=(
        "Compares the active generation's expected points with Qdrant, enqueues "
        "upserts for missing or mismatched points, and removes orphan points. "
        "Returns the expected, actual, missing, orphaned, and repaired counts; the "
        "worker applies queued upserts."
    ),
    responses={404: _NO_KB},
)
def reconcile_index(
    kb_id: str,
    database: DatabaseDep,
    store: VectorStoreDep,
    embedder: EmbedderDep,
    chunker: ChunkerDep,
) -> ReconcileResult:
    with database.session() as session:
        scope = open_scope(session, kb_id)
        report = IndexingService(session, store, embedder, chunker=chunker).reconcile(scope)
        return ReconcileResult(
            generation_id=report.generation_id,
            expected=report.expected,
            actual=report.actual,
            missing=report.missing,
            orphaned=report.orphaned,
            repaired=report.repaired,
        )


@router.post(
    "/knowledge-bases/{kb_id}/index/dead-letters/retry",
    response_model=RetryDeadLetters,
    operation_id="retryDeadLetters",
    summary="Return dead-letter outbox rows to pending",
    description="Resets every dead-letter row in the Knowledge Base for another attempt.",
    responses={404: _NO_KB},
)
def retry_dead_letters(kb_id: str, database: DatabaseDep) -> RetryDeadLetters:
    with database.session() as session:
        scope = open_scope(session, kb_id)
        with session.transaction():
            requeued = session.outbox(scope).retry_dead(_now_ms())
        return RetryDeadLetters(requeued=requeued)


def _now_ms() -> int:
    return int(datetime.now(UTC).timestamp() * 1000)
