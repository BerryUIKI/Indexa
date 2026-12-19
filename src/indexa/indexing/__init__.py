"""Chunking, embedding, the Qdrant port, the outbox worker, and durable jobs.

The package sits between the parsing/ingestion services and the storage and
vector adapters. It contains no SQL; every statement lives in ``indexa.storage``.
"""

from indexa.indexing.chunker import ChunkDraft, Chunker
from indexa.indexing.embedding import (
    BgeM3OnnxEmbedder,
    Embedder,
    EmbedderError,
    Embedding,
    HashingEmbedder,
)
from indexa.indexing.jobs import JobError, JobOutcome, JobRunner, JobService
from indexa.indexing.outbox_worker import OutboxWorker, OutboxWorkerError, WorkerReport
from indexa.indexing.service import (
    CreatedGeneration,
    IndexingError,
    IndexingService,
    ReconciliationReport,
)
from indexa.indexing.vector_store import (
    IndexedPoint,
    QdrantVectorStore,
    SearchHit,
    StoredPoint,
    VectorStore,
    VectorStoreError,
    collection_name,
    point_id,
)
from indexa.indexing.worker_loop import WorkerLoop

__all__ = [
    "BgeM3OnnxEmbedder",
    "ChunkDraft",
    "Chunker",
    "CreatedGeneration",
    "Embedder",
    "EmbedderError",
    "Embedding",
    "HashingEmbedder",
    "IndexedPoint",
    "IndexingError",
    "IndexingService",
    "JobError",
    "JobOutcome",
    "JobRunner",
    "JobService",
    "OutboxWorker",
    "OutboxWorkerError",
    "QdrantVectorStore",
    "ReconciliationReport",
    "SearchHit",
    "StoredPoint",
    "VectorStore",
    "VectorStoreError",
    "WorkerLoop",
    "WorkerReport",
    "collection_name",
    "point_id",
]
