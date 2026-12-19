"""The application factory (ADR-015).

One factory builds both the serving app and the app the OpenAPI document is
generated from, so the checked-in contract cannot be produced by a different code
path than the one that answers requests.

The server exposes no HTML documentation and no schema endpoint: the contract is a
file in this repository, and there is nothing at the API origin that a browser
could load as a page. That is what makes "reject every request carrying Origin"
safe rather than merely strict.
"""

from __future__ import annotations

import threading
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any

from fastapi import Depends, FastAPI

from indexa import __version__
from indexa.api import problems
from indexa.api.config import ApiConfig
from indexa.api.routes import (
    documents,
    evidence,
    health,
    imports,
    indexes,
    jobs,
    knowledge_bases,
    sources,
)
from indexa.api.security import guard
from indexa.indexing import (
    BgeM3OnnxEmbedder,
    Chunker,
    Embedder,
    HashingEmbedder,
    QdrantVectorStore,
    WorkerLoop,
)
from indexa.ingestion.blobs import BlobStore
from indexa.storage.database import Database

API_VERSION = "1.0.0"
PREFIX = "/v1"


class _ApiApplication(FastAPI):
    """FastAPI whose document references one problem schema instead of inlining it."""

    def openapi(self) -> dict[str, Any]:
        return problems.hoist_schema(super().openapi())


DESCRIPTION = f"""
The local API of Indexa {__version__}.

It is consumed by the Tauri shell, which calls it on behalf of the renderer; the
renderer itself never holds the launch token and never talks to this socket.

**Authentication.** Every request needs `Authorization: Bearer <token>`, where the
token is generated per launch by the shell and passed in `INDEXA_API_TOKEN`.

**Errors.** Every error is an RFC 9457 problem document served as
`application/problem+json`. Branch on the `type` member, for example
`urn:indexa:problem:knowledge-base-not-found`.

**Scope.** Every path below `/v1/knowledge-bases/{{kb_id}}` reads only that
Knowledge Base. An id that is absent and an id that belongs elsewhere are
indistinguishable: both are the same 404 (ADR-002).

**Versioning.** Within `/v1` the contract changes additively only. Removing a
field, changing a type, or changing what an operation means requires `/v2`.
"""

TAGS = [
    {"name": "service", "description": "Readiness and build information."},
    {"name": "knowledge-bases", "description": "The Knowledge Bases on this installation."},
    {"name": "sources", "description": "Files and locations a Knowledge Base knows about."},
    {"name": "documents", "description": "Documents produced from a Source."},
    {"name": "imports", "description": "Import a file or folder and rescan it."},
    {"name": "jobs", "description": "Durable import, parse, and index jobs."},
    {"name": "indexes", "description": "Index generations, outbox state, and repair."},
    {
        "name": "evidence",
        "description": "Resolve a citation anchor to the text it names.",
    },
]


def create_app(
    config: ApiConfig,
    *,
    on_ready: Callable[[], None] | None = None,
    embedder: Embedder | None = None,
    start_worker: bool = True,
) -> FastAPI:
    """Build the application.

    ``on_ready`` runs once the database is migrated and audited and the process is
    about to serve. The launcher uses it to announce the bound port. The worker
    loop owns background jobs, outbox maintenance, and startup reconciliation.
    """
    database = Database(config.db_path)
    blob_store = BlobStore(config.db_path.parent)
    vector_store = QdrantVectorStore(config.db_path.parent / "qdrant")
    chunker = Chunker()
    if embedder is not None:
        selected_embedder = embedder
    elif config.model_dir is not None:
        selected_embedder = BgeM3OnnxEmbedder(config.model_dir)
    else:
        selected_embedder = HashingEmbedder()

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        database.prepare()
        stop_event = threading.Event()
        thread: threading.Thread | None = None
        if start_worker:
            loop = WorkerLoop(
                database, blob_store, vector_store, selected_embedder, chunker=chunker
            )
            thread = threading.Thread(
                target=loop.run_forever,
                args=(stop_event,),
                name="indexa-worker",
                daemon=True,
            )
            thread.start()
        if on_ready is not None:
            on_ready()
        try:
            yield
        finally:
            stop_event.set()
            if thread is not None:
                thread.join(timeout=10)
            vector_store.close()

    app = _ApiApplication(
        title="Indexa API",
        version=API_VERSION,
        description=DESCRIPTION,
        openapi_tags=TAGS,
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        servers=[
            {
                "url": "http://127.0.0.1:{port}",
                "description": "The loopback port assigned at launch and reported on stdout.",
                "variables": {"port": {"default": "8765"}},
            }
        ],
        license_info={
            "name": "Apache-2.0",
            "url": "https://www.apache.org/licenses/LICENSE-2.0",
        },
    )
    app.state.config = config
    app.state.database = database
    # Blob refs already start with ``blobs/``; the store root is the directory
    # holding the database, so files land at <database directory>/blobs/<kb>/...
    app.state.blob_store = blob_store
    app.state.vector_store = vector_store
    app.state.embedder = selected_embedder
    app.state.chunker = chunker

    problems.install(app)

    for router in (
        health.router,
        knowledge_bases.router,
        sources.router,
        documents.router,
        evidence.router,
        imports.router,
        jobs.router,
        indexes.router,
    ):
        app.include_router(router, prefix=PREFIX, dependencies=[Depends(guard)])

    return app
