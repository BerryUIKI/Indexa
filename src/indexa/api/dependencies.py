"""Dependencies shared by the v1 routes."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request

from indexa.api.problems import not_found
from indexa.domain.scope import Scope, TenantScope
from indexa.ingestion.blobs import BlobStore
from indexa.storage.database import Database, DatabaseSession

# ADR-012: the desktop has one tenant and one principal. Server Edition replaces
# this with the authenticated principal carried on the request.
TENANT_SCOPE = TenantScope.desktop()


def get_database(request: Request) -> Database:
    """Return the database handle created with the application."""
    return request.app.state.database


DatabaseDep = Annotated[Database, Depends(get_database)]


def get_blob_store(request: Request) -> BlobStore:
    """Return the content-addressed blob store created with the application."""
    return request.app.state.blob_store


BlobStoreDep = Annotated[BlobStore, Depends(get_blob_store)]


def open_scope(session: DatabaseSession, kb_id: str) -> Scope:
    """Return a scope for ``kb_id``, or raise 404 if it is not in this tenant.

    Checking that the Knowledge Base exists before reading anything inside it is
    what keeps a nonexistent id and an out-of-scope id indistinguishable
    (ADR-002 invariant I8).
    """
    if session.knowledge_bases(TENANT_SCOPE).get(kb_id) is None:
        raise not_found("Knowledge Base", container="this installation")
    return Scope.desktop(kb_id)
