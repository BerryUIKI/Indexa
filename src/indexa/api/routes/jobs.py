"""Durable job endpoints (ADR-008, issue #16).

Jobs are created here and executed by the core's worker loop. The API exposes
their state, progress, and final result; the same rows are what a restarted
worker resumes from.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query

from indexa.api.dependencies import ChunkerDep, DatabaseDep, EmbedderDep, open_scope
from indexa.api.problems import COMMON_RESPONSES, not_found, response_document
from indexa.api.schemas import JobDetail, JobKind, JobRequest, JobState, JobSummary, Page
from indexa.indexing import JobService

router = APIRouter(tags=["jobs"], responses=COMMON_RESPONSES)

_NO_KB = response_document("No Knowledge Base with that id exists in this installation.")
_NOT_FOUND = response_document("No job with that id exists in this Knowledge Base.")


@router.post(
    "/knowledge-bases/{kb_id}/jobs",
    response_model=JobSummary,
    operation_id="createJob",
    summary="Queue an import, parse, or index job",
    description=(
        "Creates a durable job row and returns its initial state. The core's worker "
        "loop claims queued jobs, persists progress and a checkpoint, and resumes an "
        "interrupted job after restart. An import job reuses the ingestion rules; a "
        "parse job extracts current ContentVersions; an index job builds a new "
        "IndexGeneration from current Extractions."
    ),
    responses={404: _NO_KB},
)
def create_job(
    kb_id: str,
    request: JobRequest,
    database: DatabaseDep,
    embedder: EmbedderDep,
    chunker: ChunkerDep,
) -> JobSummary:
    with database.session() as session:
        scope = open_scope(session, kb_id)
        service = JobService(session)
        if request.kind == "import":
            assert request.path is not None
            job_id = service.create_import_job(
                scope,
                path=request.path,
                storage_mode=request.storage_mode,
                keep_snapshot=request.keep_snapshot,
            )
        elif request.kind == "parse":
            job_id = service.create_parse_job(scope, content_version_id=request.content_version_id)
        else:
            job_id = service.create_index_job(scope, embedder=embedder, chunker=chunker)
        row = session.jobs(scope).get(job_id)
        assert row is not None
        return JobSummary.from_row(row)


@router.get(
    "/knowledge-bases/{kb_id}/jobs",
    response_model=Page[JobSummary],
    operation_id="listJobs",
    summary="List background jobs",
    description="Newest first, optionally filtered by state or kind.",
    responses={404: _NO_KB},
)
def list_jobs(
    kb_id: str,
    database: DatabaseDep,
    state: Annotated[JobState | None, Query(description="Filter by job state.")] = None,
    kind: Annotated[JobKind | None, Query(description="Filter by job kind.")] = None,
    limit: Annotated[int, Query(ge=1, le=200, description="Page size.")] = 50,
    offset: Annotated[int, Query(ge=0, description="Rows to skip.")] = 0,
) -> Page[JobSummary]:
    with database.session() as session:
        repository = session.jobs(open_scope(session, kb_id))
        rows = repository.list(state=state, kind=kind, limit=limit, offset=offset)
        return Page[JobSummary](
            items=[JobSummary.from_row(row) for row in rows],
            total=repository.count(state=state, kind=kind),
            limit=limit,
            offset=offset,
        )


@router.get(
    "/knowledge-bases/{kb_id}/jobs/{job_id}",
    response_model=JobDetail,
    operation_id="getJob",
    summary="Get one background job",
    description="Returns its state, progress, error, and final result payload.",
    responses={404: _NOT_FOUND},
)
def get_job(kb_id: str, job_id: str, database: DatabaseDep) -> JobDetail:
    with database.session() as session:
        row = session.jobs(open_scope(session, kb_id)).get(job_id)
        if row is None:
            raise not_found("Job")
        return JobDetail.from_row(row)
