"""Source endpoints (ADR-004)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query

from indexa.api.dependencies import DatabaseDep, open_scope
from indexa.api.problems import COMMON_RESPONSES, not_found, response_document
from indexa.api.schemas import Page, SourceDetail, SourceLocationSummary, SourceState, SourceSummary

router = APIRouter(tags=["sources"], responses=COMMON_RESPONSES)

_NOT_FOUND = response_document("No Source with that id exists in this Knowledge Base.")
_NO_KB = response_document("No Knowledge Base with that id exists in this installation.")


@router.get(
    "/knowledge-bases/{kb_id}/sources",
    response_model=Page[SourceSummary],
    operation_id="listSources",
    summary="List the Sources of a Knowledge Base",
    responses={404: _NO_KB},
)
def list_sources(
    kb_id: str,
    database: DatabaseDep,
    state: Annotated[SourceState | None, Query(description="Filter by lifecycle state.")] = None,
    limit: Annotated[int, Query(ge=1, le=200, description="Page size.")] = 50,
    offset: Annotated[int, Query(ge=0, description="Rows to skip.")] = 0,
) -> Page[SourceSummary]:
    with database.session() as session:
        repository = session.sources(open_scope(session, kb_id))
        rows = repository.list(state=state, limit=limit, offset=offset)
        return Page[SourceSummary](
            items=[SourceSummary.from_row(row) for row in rows],
            total=repository.count(state=state),
            limit=limit,
            offset=offset,
        )


@router.get(
    "/knowledge-bases/{kb_id}/sources/{source_id}",
    response_model=SourceDetail,
    operation_id="getSource",
    summary="Get one Source and its current locations",
    responses={404: _NOT_FOUND},
)
def get_source(kb_id: str, source_id: str, database: DatabaseDep) -> SourceDetail:
    with database.session() as session:
        repository = session.sources(open_scope(session, kb_id))
        row = repository.get(source_id)
        if row is None:
            raise not_found("Source")
        locations = repository.current_locations(source_id)
        return SourceDetail(
            **SourceSummary.from_row(row).model_dump(),
            locations=[SourceLocationSummary.from_row(location) for location in locations],
        )
