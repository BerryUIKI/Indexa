"""Response models for API v1 (ADR-015).

These are the contract. The generated ``openapi/indexa-v1.json`` is checked in and
a test fails when the code and the document disagree, so every change here is
visible in review.

Timestamps cross the boundary as RFC 3339 in UTC. The database stores epoch
milliseconds, which stays an implementation detail of the storage layer.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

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
JobKind = Literal["import", "parse", "index"]
JobState = Literal["queued", "running", "succeeded", "failed"]
GenerationState = Literal["building", "ready", "failed", "retired"]
OutboxOp = Literal["upsert", "delete", "drop_collection"]
OutboxState = Literal["pending", "leased", "applied", "dead"]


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


class ImportRequest(BaseModel):
    """A file or folder to import, or to rescan when it was imported before."""

    path: str = Field(
        min_length=1,
        description="Absolute path to a file or a folder. Links and junctions are rejected.",
    )
    storage_mode: StorageMode = Field(
        default="managed",
        description="Storage mode for Sources created by this import. Managed copies the "
        "bytes into the Knowledge Base; Linked keeps them in place and stores the "
        "extraction text only.",
    )
    keep_snapshot: bool = Field(
        default=False,
        description="Linked storage only: keep a compressed snapshot of every version so "
        "the original bytes remain available. Managed Sources always keep their bytes.",
    )


class ImportIssue(BaseModel):
    """One path that was not imported as a Source change, and why."""

    path: str
    reason: str = Field(
        description="A stable reason: unreadable, unreadable-directory, "
        "file-changed-during-hash, symlink, junction, special-file, ambiguous-move."
    )


class ImportReport(BaseModel):
    """What one import or rescan did."""

    path: str = Field(description="The normalised absolute path that was scanned.")
    storage_mode: StorageMode = Field(
        description="The storage mode this call asked for; existing Sources keep their own."
    )
    scanned: int = Field(description="Regular files examined, including failed ones.")
    created: int = Field(description="New Sources registered by this scan.")
    moved: int = Field(description="Existing Sources found at a new path or hard link.")
    updated: int = Field(description="Existing Sources whose content changed: a new version.")
    unchanged: int = Field(description="Existing Sources whose content is the same.")
    deduplicated: int = Field(
        description="Content versions whose bytes were already stored in this Knowledge "
        "Base, so no second copy was written."
    )
    missing: int = Field(
        description="Sources that lost their last current location in this scan and became missing."
    )
    skipped: int = Field(description="Links, junctions, and special files that were skipped.")
    failed: int = Field(description="Entries in errors that could not be imported.")
    errors: list[ImportIssue]
    warnings: list[ImportIssue]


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


class JobRequest(BaseModel):
    """Start a durable import, parse, or index job."""

    kind: JobKind = Field(description="Job kind: import, parse, or index.")
    path: str | None = Field(
        default=None,
        description="Absolute source path, required when kind is import.",
    )
    storage_mode: StorageMode = Field(
        default="managed", description="Storage mode for an import job's new Sources."
    )
    keep_snapshot: bool = Field(
        default=False, description="Linked snapshot flag for an import job."
    )
    content_version_id: str | None = Field(
        default=None,
        description="Optional ContentVersion for a parse job; omitted parses every current "
        "version that has no current Extraction.",
    )

    @model_validator(mode="after")
    def _check_kind_fields(self) -> JobRequest:
        if self.kind == "import":
            if self.path is None or not self.path.strip():
                raise ValueError("an import job requires a non-empty path")
        elif self.path is not None:
            raise ValueError("path is only accepted for import jobs")
        if self.kind == "parse":
            if self.content_version_id is not None and not self.content_version_id.strip():
                raise ValueError("content_version_id must be non-empty when supplied")
        elif self.content_version_id is not None:
            raise ValueError("content_version_id is only accepted for parse jobs")
        return self


class JobSummary(BaseModel):
    """Visible state of one durable background job."""

    id: str
    kind: JobKind
    state: JobState
    progress: int
    total: int
    attempts: int
    error: str | None
    created_at: datetime
    started_at: datetime | None
    updated_at: datetime
    finished_at: datetime | None

    @classmethod
    def from_row(cls, row: RowLike) -> JobSummary:
        return cls(
            id=row["id"],
            kind=row["kind"],
            state=row["state"],
            progress=row["progress"],
            total=row["total"],
            attempts=row["attempts"],
            error=row["error"],
            created_at=timestamp(row["created_at"]),
            started_at=timestamp(row["started_at"]) if row["started_at"] is not None else None,
            updated_at=timestamp(row["updated_at"]),
            finished_at=timestamp(row["finished_at"]) if row["finished_at"] is not None else None,
        )


class JobDetail(JobSummary):
    """A job with its persisted result payload."""

    result: dict[str, Any]

    @classmethod
    def from_row(cls, row: RowLike) -> JobDetail:
        summary = JobSummary.from_row(row)
        return cls(
            **summary.model_dump(),
            result=json.loads(row["result"] or "{}"),
        )


class GenerationSummary(BaseModel):
    """One IndexGeneration."""

    id: str
    embedding_model: str
    dimensions: int
    chunker_version: str
    state: GenerationState
    is_active: bool
    created_at: datetime
    activated_at: datetime | None

    @classmethod
    def from_row(cls, row: RowLike) -> GenerationSummary:
        return cls(
            id=row["id"],
            embedding_model=row["embedding_model"],
            dimensions=row["dimensions"],
            chunker_version=row["chunker_version"],
            state=row["state"],
            is_active=bool(row["is_active"]),
            created_at=timestamp(row["created_at"]),
            activated_at=timestamp(row["activated_at"])
            if row["activated_at"] is not None
            else None,
        )


class OutboxCounts(BaseModel):
    pending: int
    leased: int
    applied: int
    dead: int


class OutboxEntry(BaseModel):
    """One outbox row, exposed for visible dead letters."""

    id: int
    generation_id: str
    op: OutboxOp
    chunk_id: str | None
    payload_hash: str | None
    state: OutboxState
    attempts: int
    available_at: datetime
    created_at: datetime
    applied_at: datetime | None

    @classmethod
    def from_row(cls, row: RowLike) -> OutboxEntry:
        return cls(
            id=row["id"],
            generation_id=row["generation_id"],
            op=row["op"],
            chunk_id=row["chunk_id"],
            payload_hash=row["payload_hash"],
            state=row["state"],
            attempts=row["attempts"],
            available_at=timestamp(row["available_at"]),
            created_at=timestamp(row["created_at"]),
            applied_at=timestamp(row["applied_at"]) if row["applied_at"] is not None else None,
        )


class IndexStatus(BaseModel):
    """Visible index state for one Knowledge Base."""

    active: GenerationSummary | None
    generations: list[GenerationSummary]
    outbox: OutboxCounts
    dead_letters: list[OutboxEntry]


class RetryDeadLetters(BaseModel):
    requeued: int


class ReconcileResult(BaseModel):
    generation_id: str | None
    expected: int
    actual: int
    missing: int
    orphaned: int
    repaired: int
