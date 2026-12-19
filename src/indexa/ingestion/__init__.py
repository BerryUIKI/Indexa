"""Import, identity, and content storage for a Knowledge Base (ADR-004, ADR-005).

``ingestion`` sits between the API and the storage package: it reads the
filesystem, decides identity, and writes through scope-bound repositories. It
contains no SQL; every statement lives in ``indexa.storage``.
"""

from indexa.ingestion.blobs import (
    BlobContentMismatch,
    BlobSourceUnreadable,
    BlobStore,
    BlobStoreError,
    BlobTooLarge,
)
from indexa.ingestion.filesystem import ImportPathError
from indexa.ingestion.service import ImportIssue, ImportReport, IngestionService

__all__ = [
    "BlobContentMismatch",
    "BlobSourceUnreadable",
    "BlobStore",
    "BlobStoreError",
    "BlobTooLarge",
    "ImportIssue",
    "ImportPathError",
    "ImportReport",
    "IngestionService",
]
