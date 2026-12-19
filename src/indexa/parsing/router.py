"""Format detection and parser selection (ADR-009 decision 3).

Only Markdown, plain text, and PDF are in MVP-0. Anything else fails with
``unsupported-format`` before any bytes are handed to a parser.
"""

from __future__ import annotations

import os

from indexa.parsing.base import DocumentParser
from indexa.parsing.errors import ParseError
from indexa.parsing.pdf import PdfParser
from indexa.parsing.text import MarkdownParser, PlainTextParser
from indexa.parsing.types import ParsedExtraction, ParserLimits

_SUFFIX_FORMATS = {
    ".md": "markdown",
    ".markdown": "markdown",
    ".txt": "text",
    ".pdf": "pdf",
}


def detect_format(filename: str) -> str:
    """Return the format name for ``filename`` or raise ``unsupported-format``."""
    suffix = os.path.splitext(filename)[1].lower()
    format_name = _SUFFIX_FORMATS.get(suffix)
    if format_name is None:
        raise ParseError(
            "unsupported-format",
            f"unsupported file format {suffix or '(no extension)'}; "
            "supported formats are Markdown, plain text, and text-based PDF",
        )
    return format_name


def parser_for(filename: str, *, limits: ParserLimits | None = None) -> DocumentParser:
    """Return a parser for ``filename``; the router never guesses by content."""
    format_name = detect_format(filename)
    if format_name == "markdown":
        return MarkdownParser(limits)
    if format_name == "text":
        return PlainTextParser(limits)
    return PdfParser(limits)


def parse_bytes(
    filename: str,
    data: bytes,
    *,
    limits: ParserLimits | None = None,
) -> ParsedExtraction:
    """Parse one document chosen by its filename."""
    return parser_for(filename, limits=limits).parse(data)
