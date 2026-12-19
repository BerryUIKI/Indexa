"""The ``DocumentParser`` interface (ADR-009 decision 3).

A parser reads bytes of one supported format and returns deterministic text plus
display metadata (page map, section tree, tables). Metadata and provenance are
attached here so every parser records the same fields and the same kind of
config hash.
"""

from __future__ import annotations

import hashlib
from abc import ABC, abstractmethod
from typing import ClassVar

from indexa.parsing.errors import ParseError
from indexa.parsing.types import (
    OFFSET_ENCODING_VERSION,
    ParsedDocument,
    ParsedExtraction,
    ParserLimits,
    canonical_json,
    text_digest,
)


class DocumentParser(ABC):
    """Parse one format into an immutable extraction (ADR-009)."""

    name: ClassVar[str]
    version: ClassVar[str]
    format: ClassVar[str]

    def __init__(self, limits: ParserLimits | None = None) -> None:
        self.limits = limits or ParserLimits()

    def config(self) -> dict[str, object]:
        """The parser configuration that participates in ``config_hash``."""
        return {
            "limits": {
                "max_input_bytes": self.limits.max_input_bytes,
                "max_pages": self.limits.max_pages,
                "max_text_chars": self.limits.max_text_chars,
            },
            "offset_encoding_version": OFFSET_ENCODING_VERSION,
        }

    @property
    def config_hash(self) -> str:
        """SHA-256 of the deterministic parser identity and configuration."""
        payload = {
            "parser_name": self.name,
            "parser_version": self.version,
            "config": self.config(),
        }
        return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()

    def parse(self, data: bytes) -> ParsedExtraction:
        """Parse ``data`` or raise :class:`ParseError` with a stable reason."""
        if len(data) > self.limits.max_input_bytes:
            raise ParseError(
                "input-too-large",
                f"input is {len(data)} bytes; the limit is {self.limits.max_input_bytes}",
            )
        parsed = self._parse(data)
        if len(parsed.text) > self.limits.max_text_chars:
            raise ParseError(
                "output-too-large",
                f"extracted text is {len(parsed.text)} characters; "
                f"the limit is {self.limits.max_text_chars}",
            )
        return ParsedExtraction(
            parser_name=self.name,
            parser_version=self.version,
            config_hash=self.config_hash,
            text=parsed.text,
            text_hash=text_digest(parsed.text),
            offset_encoding_version=OFFSET_ENCODING_VERSION,
            page_map=parsed.page_map,
            sections=parsed.sections,
            tables=parsed.tables,
        )

    @abstractmethod
    def _parse(self, data: bytes) -> ParsedDocument:
        """Format-specific extraction."""
