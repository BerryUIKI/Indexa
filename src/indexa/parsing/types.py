"""Value types shared by the parsers and the extraction service."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Literal

OFFSET_ENCODING_VERSION = "unicode-code-point-v1"
TEXT_HASH_ALGO = "sha256"

ParseReason = Literal[
    "unsupported-format",
    "empty-document",
    "invalid-encoding",
    "encrypted-pdf",
    "scanned-pdf",
    "corrupt-pdf",
    "input-too-large",
    "too-many-pages",
    "output-too-large",
    "source-unavailable",
    "source-changed",
    "content-mismatch",
    "unsupported-hash-algo",
]


def canonical_json(value: object) -> str:
    """Serialise JSON deterministically for stored extraction metadata.

    Keys are sorted and no incidental whitespace is emitted, so the same parse
    produces byte-identical page maps, section trees, and tables on any machine.
    """
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def text_digest(text: str) -> str:
    """SHA-256 of the UTF-8 encoded extraction text."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class ParserLimits:
    """Resource limits applied to untrusted input (engineering process §1)."""

    max_input_bytes: int = 64 * 1024 * 1024
    max_pages: int = 2_000
    max_text_chars: int = 20_000_000


@dataclass(frozen=True, slots=True)
class ParsedDocument:
    """What one parser produced before metadata and the text digest are attached."""

    text: str
    page_map: tuple[dict[str, object], ...] = ()
    sections: tuple[dict[str, object], ...] = ()
    tables: tuple[dict[str, object], ...] = ()


@dataclass(frozen=True, slots=True)
class ParsedExtraction:
    """One complete, deterministic parse result, ready to be stored."""

    parser_name: str
    parser_version: str
    config_hash: str
    text: str
    text_hash: str
    offset_encoding_version: str
    page_map: tuple[dict[str, object], ...]
    sections: tuple[dict[str, object], ...]
    tables: tuple[dict[str, object], ...]


@dataclass(frozen=True, slots=True)
class StoredExtraction:
    """A new immutable Extraction row, returned by the parsing service."""

    extraction_id: str
    content_version_id: str
    document_id: str
    parser_name: str
    parser_version: str
    config_hash: str
    text: str
    text_hash: str
    offset_encoding_version: str
    page_map: tuple[dict[str, object], ...]
    sections: tuple[dict[str, object], ...]
    tables: tuple[dict[str, object], ...]
    created_at: int
    is_current: bool = True
