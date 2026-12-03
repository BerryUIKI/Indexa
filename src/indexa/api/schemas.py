"""Response models for API v1 (ADR-015).

These are the contract. The generated ``openapi/indexa-v1.json`` is checked in and
a test fails when the code and the document disagree, so every change here is
visible in review.

Timestamps cross the boundary as RFC 3339 in UTC. The database stores epoch
milliseconds, which stays an implementation detail of the storage layer.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Literal

from pydantic import BaseModel, Field

from indexa.storage.rows import RowLike

EPOCH = datetime(1970, 1, 1, tzinfo=UTC)

SnapshotMode = Literal["off", "on", "auto_small"]
SourceOriginType = Literal["file", "url", "connector"]
StorageMode = Literal["managed", "linked"]
SourceState = Literal[
    "discovered",
    "probing",
    "registered",
    "hashing",
    "parsing",
    "extracting",
    "indexing",
    "active",
    "missing",
    "offline",
    "tombstoned",
]
QuoteStatus = Literal["ok", "invalid"]
InvalidReason = Literal["span-out-of-range", "quote-hash-mismatch", "unsupported-hash-algo"]


def timestamp(milliseconds: int) -> datetime:
    """Render stored epoch milliseconds as an RFC 3339 UTC instant."""
    return EPOCH + timedelta(milliseconds=milliseconds)


class Page[T](BaseModel):
    """One page of a list endpoint."""

    items: list[T]
    total: int = Field(description="Total rows matching the filter, ignoring the page.")
    limit: int
    offset: int


class Health(BaseModel):
    status: Literal["ok"]
    version: str = Field(description="Application version.")
    schema_version: int = Field(description="Applied database migration version.")


class KnowledgeBaseSummary(BaseModel):
    id: str
    name: str
    description: str
    snapshot_mode: SnapshotMode
    created_at: datetime
    updated_at: datetime | None

    @classmethod
    def from_row(cls, row: RowLike) -> KnowledgeBaseSummary:
        updated_at = row["updated_at"]
        return cls(
            id=row["id"],
            name=row["name"],
            description=row["description"],
            snapshot_mode=row["snapshot_mode"],
            created_at=timestamp(row["created_at"]),
            updated_at=timestamp(updated_at) if updated_at is not None else None,
        )


class SourceLocationSummary(BaseModel):
    id: str
    path: str
    volume_id: str | None
    file_id: str | None
    first_seen_at: datetime
    last_seen_at: datetime

    @classmethod
    def from_row(cls, row: RowLike) -> SourceLocationSummary:
        return cls(
            id=row["id"],
            path=row["path"],
            volume_id=row["volume_id"],
            file_id=row["file_id"],
            first_seen_at=timestamp(row["first_seen_at"]),
            last_seen_at=timestamp(row["last_seen_at"]),
        )


class SourceSummary(BaseModel):
    id: str
    name: str
    origin_type: SourceOriginType
    storage_mode: StorageMode
    state: SourceState
    keep_snapshot: bool
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_row(cls, row: RowLike) -> SourceSummary:
        return cls(
            id=row["id"],
            name=row["name"],
            origin_type=row["origin_type"],
            storage_mode=row["storage_mode"],
            state=row["state"],
            keep_snapshot=bool(row["keep_snapshot"]),
            created_at=timestamp(row["created_at"]),
            updated_at=timestamp(row["updated_at"]),
        )


class SourceDetail(SourceSummary):
    locations: list[SourceLocationSummary] = Field(
        description="Every current path observation. Hard links give one file several."
    )


class DocumentSummary(BaseModel):
    id: str
    source_id: str
    title: str
    media_type: str | None
    language: str | None
    created_at: datetime

    @classmethod
    def from_row(cls, row: RowLike) -> DocumentSummary:
        return cls(
            id=row["id"],
            source_id=row["source_id"],
            title=row["title"],
            media_type=row["media_type"],
            language=row["language"],
            created_at=timestamp(row["created_at"]),
        )


class EvidenceResolution(BaseModel):
    """One anchor resolved to the text it names (ADR-006, CIT-1)."""

    evidence_span_id: str
    status: QuoteStatus
    invalid_reason: InvalidReason | None
    quote: str | None = Field(
        description="The slice the anchor names. Null only when the span is out of "
        "range or the hash algorithm is unknown."
    )
    quote_hash: str
    hash_algo: str
    char_start: int
    char_end: int
    extraction_id: str
    content_version_id: str
    document_id: str
    source_id: str
    offset_encoding_version: str
    page_start: int | None
    page_end: int | None
    section_path: str | None
