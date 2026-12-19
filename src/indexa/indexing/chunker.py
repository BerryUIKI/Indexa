"""Deterministic chunker over Extraction text (ADR-004, ADR-006).

Chunks are character windows over the immutable extraction text with a
deterministic boundary preference (paragraph, sentence, then whitespace) and an
overlap. They carry code-point offsets, a text hash, page bounds from the page
map, and the section path from the section tree. Chunk IDs are derived from the
generation, extraction, and offsets, so rebuilding a generation produces the
same rows; a chunk is a retrieval unit only and is never cited directly.

Chunk parameters are part of ``IndexGeneration.chunker_version``; changing them
changes the generation identity.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass

_CHUNK_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "urn:indexa:chunk")
_SENTENCE_END = frozenset("\n\u3002\uff01\uff1f.!?;\uff1b")


@dataclass(frozen=True, slots=True)
class ChunkDraft:
    """One chunk to insert for a generation, before it is stored."""

    chunk_id: str
    extraction_id: str
    char_start: int
    char_end: int
    text: str
    text_hash: str
    page_start: int | None
    page_end: int | None
    section_path: str | None


@dataclass(frozen=True, slots=True)
class Chunker:
    """Deterministic character-window chunker with a version identity."""

    max_chars: int = 512
    overlap_chars: int = 64

    def __post_init__(self) -> None:
        if self.max_chars <= 0:
            raise ValueError("max_chars must be positive")
        if self.overlap_chars < 0 or self.overlap_chars >= self.max_chars:
            raise ValueError("overlap_chars must be between 0 and max_chars - 1")

    @property
    def version(self) -> str:
        """Identity recorded on the IndexGeneration."""
        return f"chars-v1:{self.max_chars}:{self.overlap_chars}"

    def spans(self, text: str) -> list[tuple[int, int]]:
        """Return non-overlapping-state code-point spans over ``text``."""
        length = len(text)
        if length == 0:
            return []
        spans: list[tuple[int, int]] = []
        start = 0
        while start < length:
            while start < length and text[start].isspace():
                start += 1
            if start >= length:
                break
            end = min(start + self.max_chars, length)
            if end < length:
                floor = start + max(1, (self.max_chars * 3) // 4)
                boundary = _preferred_boundary(text, floor, end)
                if boundary > start:
                    end = boundary
            while end > start and text[end - 1].isspace():
                end -= 1
            if end <= start:
                break
            spans.append((start, end))
            if end >= length:
                break
            start = max(end - self.overlap_chars, start + 1)
        return spans

    def chunk_extraction(
        self, generation_id: str, extraction: dict[str, object]
    ) -> list[ChunkDraft]:
        """Chunk one Extraction row (as a mapping) for a generation."""
        text = str(extraction["text"])
        extraction_id = str(extraction["id"])
        page_map = json.loads(str(extraction.get("page_map") or "[]"))
        sections = json.loads(str(extraction.get("sections_json") or "[]"))
        drafts: list[ChunkDraft] = []
        for start, end in self.spans(text):
            chunk_text = text[start:end]
            page_start, page_end = _page_bounds(page_map, start, end)
            drafts.append(
                ChunkDraft(
                    chunk_id=str(
                        uuid.uuid5(
                            _CHUNK_NAMESPACE,
                            f"{generation_id}:{extraction_id}:{start}:{end}",
                        )
                    ),
                    extraction_id=extraction_id,
                    char_start=start,
                    char_end=end,
                    text=chunk_text,
                    text_hash=hashlib.sha256(chunk_text.encode("utf-8")).hexdigest(),
                    page_start=page_start,
                    page_end=page_end,
                    section_path=_section_path(sections, start),
                )
            )
        return drafts


def _preferred_boundary(text: str, floor: int, end: int) -> int:
    for index in range(end - 1, floor - 1, -1):
        if text[index] in _SENTENCE_END:
            return index + 1
    for index in range(end - 1, floor - 1, -1):
        if text[index].isspace():
            return index
    return end


def _page_bounds(
    page_map: list[dict[str, object]], start: int, end: int
) -> tuple[int | None, int | None]:
    pages: list[int] = []
    for entry in page_map:
        page = int(entry["page"])
        page_start = int(entry["char_start"])
        page_end = int(entry["char_end"])
        if page_start < end and page_end > start:
            pages.append(page)
    if not pages:
        return None, None
    return min(pages), max(pages)


def _section_path(sections: list[dict[str, object]], position: int) -> str | None:
    containing: int | None = None
    for index, section in enumerate(sections):
        if int(section["char_start"]) <= position < int(section["char_end"]):
            containing = index
    if containing is None:
        return None
    titles: list[str] = []
    while containing is not None:
        section = sections[containing]
        title = str(section.get("title") or "").strip()
        if title:
            titles.append(title)
        parent = section.get("parent")
        containing = int(parent) if parent is not None else None
    if not titles:
        return None
    return " > ".join(reversed(titles))
