"""The vector index port and its Qdrant embedded adapter (ADR-003, ADR-008).

One Qdrant collection per Knowledge Base, named opaquely as ``kb_<uuid>``. Every
write takes a :class:`Scope`, points carry the scope's ``kb_id`` in their
payload, and point IDs are deterministic: ``uuid5(generation_id, chunk_id)``.
Search filters on both ``kb_id`` and an explicit ``generation_id``; the service
passes the active generation so non-active generations are never queried.

Qdrant local mode is held open by one process. The adapter serialises every
call through one lock because the embedded engine is not guaranteed safe for
concurrent reads and writes (S6).
"""

from __future__ import annotations

import math
import threading
import uuid
from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from indexa.domain.scope import Scope

_COLLECTION_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "urn:indexa:collection")
_RRF_K = 60


class VectorStoreError(RuntimeError):
    """The vector store refused an operation or could not complete it."""


@dataclass(frozen=True, slots=True)
class IndexedPoint:
    """One point to write: vectors plus the payload the outbox row describes."""

    generation_id: str
    chunk_id: str
    document_id: str
    payload_hash: str
    dense: tuple[float, ...]
    sparse: tuple[tuple[int, float], ...]


@dataclass(frozen=True, slots=True)
class StoredPoint:
    """One point read back from the store without its vectors."""

    point_id: str
    generation_id: str
    chunk_id: str
    document_id: str
    payload_hash: str


@dataclass(frozen=True, slots=True)
class SearchHit:
    """One fused retrieval hit restricted to one generation and Knowledge Base."""

    point_id: str
    chunk_id: str
    document_id: str
    payload_hash: str
    score: float


def collection_name(kb_id: str) -> str:
    """Opaque, stable collection name for one Knowledge Base (ADR-003)."""
    return f"kb_{uuid.uuid5(_COLLECTION_NAMESPACE, kb_id)}"


def point_id(generation_id: str, chunk_id: str) -> str:
    """Deterministic point ID: ``uuid5(generation_id, chunk_id)`` (ADR-008 S3)."""
    try:
        namespace = uuid.UUID(generation_id)
    except (ValueError, AttributeError) as error:
        raise VectorStoreError(f"generation id is not a UUID: {generation_id!r}") from error
    if not isinstance(chunk_id, str) or not chunk_id:
        raise VectorStoreError("chunk id must be a non-empty string")
    return str(uuid.uuid5(namespace, chunk_id))


class VectorStore(ABC):
    """Scope-bound vector access; there is no unscoped query."""

    @abstractmethod
    def ensure_collection(self, scope: Scope, dimensions: int) -> None:
        """Create the KB collection if absent, or verify its dimension."""

    @abstractmethod
    def upsert(self, scope: Scope, points: Sequence[IndexedPoint]) -> int:
        """Write idempotent points for one Knowledge Base."""

    @abstractmethod
    def delete(self, scope: Scope, point_ids: Sequence[str]) -> int:
        """Delete points by ID; absent IDs are a no-op."""

    @abstractmethod
    def drop(self, scope: Scope) -> None:
        """Drop the Knowledge Base's collection if it exists."""

    @abstractmethod
    def scroll(self, scope: Scope, generation_id: str) -> list[StoredPoint]:
        """Return every point tagged with one generation in the KB collection."""

    @abstractmethod
    def search(
        self,
        scope: Scope,
        generation_id: str,
        dense: Sequence[float],
        sparse: Sequence[tuple[int, float]],
        *,
        limit: int = 10,
    ) -> list[SearchHit]:
        """Fuse dense and sparse legs, filtered to one KB and generation."""


class QdrantVectorStore(VectorStore):
    """Qdrant embedded-mode adapter; one open client per process (S6)."""

    def __init__(self, path: str | Path) -> None:
        self._path = Path(path)
        self._client: object | None = None
        self._lock = threading.RLock()

    @property
    def path(self) -> Path:
        return self._path

    def _get_client(self) -> object:
        if self._client is None:
            from qdrant_client import QdrantClient

            self._path.mkdir(parents=True, exist_ok=True)
            try:
                self._client = QdrantClient(path=str(self._path))
            except Exception as error:
                raise VectorStoreError(f"Qdrant could not open: {error}") from error
        return self._client

    def close(self) -> None:
        """Close the embedded client and release the storage directory."""
        with self._lock:
            if self._client is not None:
                try:
                    self._client.close()  # type: ignore[attr-defined]
                finally:
                    self._client = None

    def __enter__(self) -> QdrantVectorStore:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def ensure_collection(self, scope: Scope, dimensions: int) -> None:
        if dimensions <= 0:
            raise VectorStoreError("collection dimensions must be positive")
        with self._lock:
            self._ensure_collection_locked(scope, dimensions)

    def _ensure_collection_locked(self, scope: Scope, dimensions: int) -> None:
        from qdrant_client import models

        client = self._get_client()
        name = collection_name(scope.kb_id)
        try:
            exists = client.collection_exists(name)  # type: ignore[attr-defined]
            if not exists:
                client.create_collection(  # type: ignore[attr-defined]
                    collection_name=name,
                    vectors_config={
                        "dense": models.VectorParams(
                            size=dimensions, distance=models.Distance.COSINE
                        )
                    },
                    sparse_vectors_config={"sparse": models.SparseVectorParams()},
                )
                return
            info = client.get_collection(name)  # type: ignore[attr-defined]
            vectors = info.config.params.vectors
            configured = vectors["dense"] if isinstance(vectors, dict) else vectors
            size = int(getattr(configured, "size", 0))
            if size != dimensions:
                raise VectorStoreError(
                    f"collection {name} has dense size {size}, not {dimensions}; "
                    "changing embedding dimensions requires a rebuilt collection"
                )
        except VectorStoreError:
            raise
        except Exception as error:
            raise VectorStoreError(f"Qdrant collection setup failed: {error}") from error

    def upsert(self, scope: Scope, points: Sequence[IndexedPoint]) -> int:
        if not points:
            return 0
        from qdrant_client import models

        with self._lock:
            try:
                dimensions = len(points[0].dense)
                for point in points:
                    if len(point.dense) != dimensions:
                        raise VectorStoreError("a batch must share one dense dimension")
                    if not all(math.isfinite(value) for value in point.dense):
                        raise VectorStoreError("dense vectors must be finite")
                    previous = -1
                    for index, value in point.sparse:
                        if not isinstance(index, int) or index < 0:
                            raise VectorStoreError("sparse indices must be non-negative integers")
                        if index <= previous:
                            raise VectorStoreError("sparse indices must be strictly increasing")
                        if not math.isfinite(value):
                            raise VectorStoreError("sparse values must be finite")
                        previous = index
                self._ensure_collection_locked(scope, dimensions)
                payloads = []
                for point in points:
                    try:
                        pid = point_id(point.generation_id, point.chunk_id)
                    except VectorStoreError:
                        raise
                    payloads.append(
                        models.PointStruct(
                            id=pid,
                            vector={
                                "dense": list(point.dense),
                                "sparse": models.SparseVector(
                                    indices=[index for index, _ in point.sparse],
                                    values=[float(value) for _, value in point.sparse],
                                ),
                            },
                            payload={
                                "kb_id": scope.kb_id,
                                "generation_id": point.generation_id,
                                "chunk_id": point.chunk_id,
                                "document_id": point.document_id,
                                "payload_hash": point.payload_hash,
                            },
                        )
                    )
                self._get_client().upsert(  # type: ignore[attr-defined]
                    collection_name=collection_name(scope.kb_id),
                    points=payloads,
                    wait=True,
                )
            except VectorStoreError:
                raise
            except Exception as error:
                raise VectorStoreError(f"Qdrant upsert failed: {error}") from error
        return len(points)

    def delete(self, scope: Scope, point_ids: Sequence[str]) -> int:
        if not point_ids:
            return 0
        from qdrant_client import models

        with self._lock:
            try:
                client = self._get_client()
                name = collection_name(scope.kb_id)
                if not client.collection_exists(name):  # type: ignore[attr-defined]
                    return 0
                client.delete(  # type: ignore[attr-defined]
                    collection_name=name,
                    points_selector=models.PointIdsList(points=list(point_ids)),
                    wait=True,
                )
            except Exception as error:
                raise VectorStoreError(f"Qdrant delete failed: {error}") from error
        return len(point_ids)

    def drop(self, scope: Scope) -> None:
        with self._lock:
            try:
                client = self._get_client()
                name = collection_name(scope.kb_id)
                if client.collection_exists(name):  # type: ignore[attr-defined]
                    client.delete_collection(name)  # type: ignore[attr-defined]
            except Exception as error:
                raise VectorStoreError(f"Qdrant drop failed: {error}") from error

    def scroll(self, scope: Scope, generation_id: str) -> list[StoredPoint]:
        from qdrant_client import models

        with self._lock:
            try:
                client = self._get_client()
                name = collection_name(scope.kb_id)
                if not client.collection_exists(name):  # type: ignore[attr-defined]
                    return []
                query_filter = models.Filter(
                    must=[
                        models.FieldCondition(
                            key="kb_id", match=models.MatchValue(value=scope.kb_id)
                        ),
                        models.FieldCondition(
                            key="generation_id",
                            match=models.MatchValue(value=generation_id),
                        ),
                    ]
                )
                records: list[StoredPoint] = []
                offset: object = None
                while True:
                    batch, offset = client.scroll(  # type: ignore[attr-defined]
                        collection_name=name,
                        scroll_filter=query_filter,
                        limit=256,
                        offset=offset,
                        with_payload=True,
                        with_vectors=False,
                    )
                    for point in batch:
                        payload = point.payload or {}
                        if payload.get("kb_id") != scope.kb_id:
                            continue
                        if payload.get("generation_id") != generation_id:
                            continue
                        records.append(
                            StoredPoint(
                                point_id=str(point.id),
                                generation_id=str(payload.get("generation_id", "")),
                                chunk_id=str(payload.get("chunk_id", "")),
                                document_id=str(payload.get("document_id", "")),
                                payload_hash=str(payload.get("payload_hash", "")),
                            )
                        )
                    if offset is None:
                        break
                return records
            except Exception as error:
                raise VectorStoreError(f"Qdrant scroll failed: {error}") from error

    def search(
        self,
        scope: Scope,
        generation_id: str,
        dense: Sequence[float],
        sparse: Sequence[tuple[int, float]],
        *,
        limit: int = 10,
    ) -> list[SearchHit]:
        if limit <= 0:
            return []
        from qdrant_client import models

        with self._lock:
            try:
                client = self._get_client()
                name = collection_name(scope.kb_id)
                if not client.collection_exists(name):  # type: ignore[attr-defined]
                    return []
                query_filter = models.Filter(
                    must=[
                        models.FieldCondition(
                            key="kb_id", match=models.MatchValue(value=scope.kb_id)
                        ),
                        models.FieldCondition(
                            key="generation_id",
                            match=models.MatchValue(value=generation_id),
                        ),
                    ]
                )
                fused: dict[str, float] = {}
                payloads: dict[str, dict[str, object]] = {}
                legs: list[tuple[str, object]] = []
                if dense:
                    legs.append(("dense", list(dense)))
                if sparse:
                    legs.append(
                        (
                            "sparse",
                            models.SparseVector(
                                indices=[index for index, _ in sparse],
                                values=[float(value) for _, value in sparse],
                            ),
                        )
                    )
                for using, query in legs:
                    result = client.query_points(  # type: ignore[attr-defined]
                        collection_name=name,
                        query=query,
                        using=using,
                        query_filter=query_filter,
                        limit=limit,
                        with_payload=True,
                    )
                    for rank, point in enumerate(result.points, start=1):
                        pid = str(point.id)
                        payload = point.payload or {}
                        if payload.get("kb_id") != scope.kb_id:
                            continue
                        if payload.get("generation_id") != generation_id:
                            continue
                        fused[pid] = fused.get(pid, 0.0) + 1.0 / (_RRF_K + rank)
                        payloads[pid] = payload
            except Exception as error:
                raise VectorStoreError(f"Qdrant search failed: {error}") from error
        ordered = sorted(fused.items(), key=lambda item: (-item[1], item[0]))[:limit]
        return [
            SearchHit(
                point_id=pid,
                chunk_id=str(payloads[pid].get("chunk_id", "")),
                document_id=str(payloads[pid].get("document_id", "")),
                payload_hash=str(payloads[pid].get("payload_hash", "")),
                score=score,
            )
            for pid, score in ordered
        ]
