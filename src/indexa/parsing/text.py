"""Markdown and plain-text parsers (ADR-009: direct read).

Text is kept as authored apart from two deterministic normalisations applied to
every text format: a leading UTF-8 BOM is dropped and line endings become LF.
Character offsets are therefore code-point offsets into the stored UTF-8 text
(ADR-006).
"""

from __future__ import annotations

import re

from indexa.parsing.base import DocumentParser
from indexa.parsing.errors import ParseError
from indexa.parsing.types import ParsedDocument

_HEADING = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.*)$")
_CLOSING_HASHES = re.compile(r"[ \t]+#+[ \t]*$")
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")


def normalize_newlines(text: str) -> str:
    """Convert CRLF and lone CR line endings to LF, independent of platform."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def decode_text(data: bytes) -> str:
    """Decode an untrusted text file as UTF-8 and normalise line endings."""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise ParseError("invalid-encoding", "the file is not valid UTF-8 text") from error
    return normalize_newlines(text)


class PlainTextParser(DocumentParser):
    """Plain text: the file content is the extraction text."""

    name = "plaintext"
    version = "1"
    format = "text"

    def _parse(self, data: bytes) -> ParsedDocument:
        text = decode_text(data)
        if not text.strip():
            raise ParseError("empty-document", "the text file has no content")
        return ParsedDocument(text=text)


class MarkdownParser(DocumentParser):
    """Markdown: direct read plus an ATX heading section tree."""

    name = "markdown"
    version = "1"
    format = "markdown"

    def config(self) -> dict[str, object]:
        return {**super().config(), "section_tree": True}

    def _parse(self, data: bytes) -> ParsedDocument:
        text = decode_text(data)
        if not text.strip():
            raise ParseError("empty-document", "the Markdown file has no content")
        return ParsedDocument(text=text, sections=_section_tree(text))


def _section_tree(text: str) -> tuple[dict[str, object], ...]:
    """Return heading sections with code-point spans and parent links.

    Headings inside fenced code blocks are content, not structure. Each section
    starts at its heading line and ends where the next heading of the same or a
    higher level starts, or at the end of the text.
    """
    headings: list[tuple[int, int, str]] = []
    offset = 0
    fence_char = ""
    fence_length = 0
    for line in text.splitlines(keepends=True):
        content = line.rstrip("\n")
        fence = _FENCE.match(content)
        if fence_char:
            if (
                fence
                and fence.group(1)[0] == fence_char
                and len(fence.group(1)) >= fence_length
                and not fence.group(2).strip()
            ):
                fence_char = ""
                fence_length = 0
        elif fence:
            fence_char = fence.group(1)[0]
            fence_length = len(fence.group(1))
        else:
            heading = _HEADING.match(content)
            if heading is not None:
                headings.append((offset, len(heading.group(1)), _heading_title(heading.group(2))))
        offset += len(line)

    sections: list[dict[str, object]] = []
    stack: list[tuple[int, int]] = []
    for index, (start, level, title) in enumerate(headings):
        end = len(text)
        for later_start, later_level, _ in headings[index + 1 :]:
            if later_level <= level:
                end = later_start
                break
        while stack and stack[-1][0] >= level:
            stack.pop()
        parent = stack[-1][1] if stack else None
        stack.append((level, index))
        sections.append(
            {
                "title": title,
                "level": level,
                "char_start": start,
                "char_end": end,
                "parent": parent,
            }
        )
    return tuple(sections)


def _heading_title(raw: str) -> str:
    title = raw.rstrip()
    if re.fullmatch(r"#+", title):
        return ""
    return _CLOSING_HASHES.sub("", title).rstrip()
