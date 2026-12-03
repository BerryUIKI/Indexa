"""Knowledge Base endpoints.

``knowledge_bases`` is the one entity read through a tenant scope rather than a KB
scope: it has no ``kb_id`` of its own.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query

from indexa.api.dependencies import TENANT_SCOPE, DatabaseDep
from indexa.api.problems import COMMON_RESPONSES, not_found, response_document
from indexa.api.schemas import KnowledgeBaseSummary, Page

router = APIRouter(tags=["knowledge-bases"], responses=COMMON_RESPONSES)


@router.get(
    "/knowledge-bases",
    response_model=Page[KnowledgeBaseSummary],
    operation_id="listKnowledgeBases",
    summary="List Knowledge Bases",
)
def list_knowledge_bases(
    database: DatabaseDep,
    limit: Annotated[int, Query(ge=1, le=200, description="Page size.")] = 50,
    offset: Annotated[int, Query(ge=0, description="Rows to skip.")] = 0,
) -> Page[KnowledgeBaseSummary]:
    with database.session() as session:
        repository = session.knowledge_bases(TENANT_SCOPE)
        rows = repository.list(limit=limit, offset=offset)
        return Page[KnowledgeBaseSummary](
            items=[KnowledgeBaseSummary.from_row(row) for row in rows],
            total=repository.count(),
            limit=limit,
            offset=offset,
        )


@router.get(
    "/knowledge-bases/{kb_id}",
    response_model=KnowledgeBaseSummary,
    operation_id="getKnowledgeBase",
    summary="Get one Knowledge Base",
    responses={
        404: response_document("No Knowledge Base with that id exists in this installation.")
    },
)
def get_knowledge_base(kb_id: str, database: DatabaseDep) -> KnowledgeBaseSummary:
    with database.session() as session:
        row = session.knowledge_bases(TENANT_SCOPE).get(kb_id)
        if row is None:
            raise not_found("Knowledge Base", container="this installation")
        return KnowledgeBaseSummary.from_row(row)
