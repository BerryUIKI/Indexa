"""Parsing: immutable Extractions from ContentVersions (ADR-004, ADR-006, ADR-009).

The product parses Markdown, plain text, and text-based PDF into an immutable
``Extraction`` whose text is the coordinate space for citation anchors (ADR-006).
Offsets are Unicode code points and every parser's output is deterministic: the
same bytes and parser configuration produce the same text and digest.

Parsing is pure with respect to the data model apart from the service that stores
the extraction. It contains no SQL; every statement lives in ``indexa.storage``.
"""

from indexa.parsing.base import DocumentParser
from indexa.parsing.errors import ParseError, ParseTargetNotFound
from indexa.parsing.pdf import PdfParser
from indexa.parsing.router import detect_format, parse_bytes, parser_for
from indexa.parsing.service import ParsingService
from indexa.parsing.text import MarkdownParser, PlainTextParser
from indexa.parsing.types import (
    OFFSET_ENCODING_VERSION,
    TEXT_HASH_ALGO,
    ParsedDocument,
    ParsedExtraction,
    ParserLimits,
    StoredExtraction,
)

__all__ = [
    "OFFSET_ENCODING_VERSION",
    "TEXT_HASH_ALGO",
    "DocumentParser",
    "MarkdownParser",
    "ParseError",
    "ParseTargetNotFound",
    "ParsedDocument",
    "ParsedExtraction",
    "ParserLimits",
    "ParsingService",
    "PdfParser",
    "PlainTextParser",
    "StoredExtraction",
    "detect_format",
    "parse_bytes",
    "parser_for",
]
