"""Document endpoints (ADR-004)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query

from indexa.api.dependencies import DatabaseDep, open_scope
from indexa.api.problems import COMMON_RESPONSES, not_found, response_document
from indexa.api.schemas import DocumentSummary, Page

router = APIRouter(tags=["documents"], responses=COMMON_RESPONSES)

_NOT_FOUND = response_document("No Document with that id exists in this Knowledge Base.")
_NO_KB = response_document("No Knowledge Base with that id exists in this installation.")


@router.get(
    "/knowledge-bases/{kb_id}/documents",
    response_model=Page[DocumentSummary],
    operation_id="listDocuments",
    summary="List the Documents of a Knowledge Base",
    responses={404: _NO_KB},
)
def list_documents(
    kb_id: str,
    database: DatabaseDep,
    source_id: Annotated[str | None, Query(description="Restrict to one Source.")] = None,
    limit: Annotated[int, Query(ge=1, le=200, description="Page size.")] = 50,
    offset: Annotated[int, Query(ge=0, description="Rows to skip.")] = 0,
) -> Page[DocumentSummary]:
    with database.session() as session:
        repository = session.documents(open_scope(session, kb_id))
        rows = repository.list(source_id=source_id, limit=limit, offset=offset)
        return Page[DocumentSummary](
            items=[DocumentSummary.from_row(row) for row in rows],
            total=repository.count(source_id=source_id),
            limit=limit,
            offset=offset,
        )


@router.get(
    "/knowledge-bases/{kb_id}/documents/{document_id}",
    response_model=DocumentSummary,
    operation_id="getDocument",
    summary="Get one Document",
    responses={404: _NOT_FOUND},
)
def get_document(kb_id: str, document_id: str, database: DatabaseDep) -> DocumentSummary:
    with database.session() as session:
        row = session.documents(open_scope(session, kb_id)).get(document_id)
        if row is None:
            raise not_found("Document")
        return DocumentSummary.from_row(row)
