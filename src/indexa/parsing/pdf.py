"""Text-based PDF parser built on ``pdfplumber`` (ADR-009).

Each page contributes its extracted text to one linear extraction text. The page
map records the code-point span of every page in that text, so a citation anchor
can be labelled with the page it came from (ADR-006). Tables are stored as
page-tagged rows; OCR and complex merged-cell reconstruction are out of MVP-0.

Scanned, encrypted, empty, and corrupt PDFs raise :class:`ParseError` with a
distinct reason. A PDF is never turned into an empty extraction.
"""

from __future__ import annotations

import io
from importlib.metadata import version as package_version

from indexa.parsing.base import DocumentParser
from indexa.parsing.errors import ParseError
from indexa.parsing.text import normalize_newlines
from indexa.parsing.types import ParsedDocument

PAGE_SEPARATOR = "\n\n"


class PdfParser(DocumentParser):
    """Extract text, page map, and tables from a text-based PDF."""

    name = "pdfplumber"
    version = package_version("pdfplumber")
    format = "pdf"

    def config(self) -> dict[str, object]:
        return {
            **super().config(),
            "extract_tables": True,
            "page_separator": PAGE_SEPARATOR,
        }

    def _parse(self, data: bytes) -> ParsedDocument:
        import pdfplumber

        try:
            with io.BytesIO(data) as buffer, pdfplumber.open(buffer) as document:
                pages = list(document.pages)
                if not pages:
                    raise ParseError("empty-document", "the PDF contains no pages")
                if len(pages) > self.limits.max_pages:
                    raise ParseError(
                        "too-many-pages",
                        f"the PDF has {len(pages)} pages; the limit is {self.limits.max_pages}",
                    )
                page_texts: list[str] = []
                tables: list[dict[str, object]] = []
                for page_number, page in enumerate(pages, start=1):
                    page_texts.append(normalize_newlines(page.extract_text() or ""))
                    for rows in page.extract_tables():
                        cleaned = [[normalize_newlines(cell or "") for cell in row] for row in rows]
                        tables.append({"page": page_number, "rows": cleaned})
        except ParseError:
            raise
        except Exception as error:
            if isinstance(error, MemoryError):
                raise
            if _means_encrypted(error):
                raise ParseError(
                    "encrypted-pdf", "the PDF is encrypted and cannot be read without a password"
                ) from error
            raise ParseError(
                "corrupt-pdf", f"the PDF could not be read: {type(error).__name__}"
            ) from error

        if not any(text.strip() for text in page_texts):
            raise ParseError(
                "scanned-pdf",
                "the PDF has no text layer; scanned or image-only PDFs are not supported",
            )

        parts: list[str] = []
        page_map: list[dict[str, object]] = []
        offset = 0
        for index, page_text in enumerate(page_texts):
            if index:
                parts.append(PAGE_SEPARATOR)
                offset += len(PAGE_SEPARATOR)
            start = offset
            parts.append(page_text)
            offset += len(page_text)
            if offset > self.limits.max_text_chars:
                raise ParseError(
                    "output-too-large",
                    f"extracted text exceeds {self.limits.max_text_chars} characters",
                )
            page_map.append({"page": index + 1, "char_start": start, "char_end": offset})
        return ParsedDocument(
            text="".join(parts),
            page_map=tuple(page_map),
            tables=tuple(tables),
        )


def _means_encrypted(error: BaseException) -> bool:
    """Recognise pdfminer's password and encryption errors through wrappers."""
    seen: set[int] = set()
    pending: list[BaseException] = [error]
    while pending:
        current = pending.pop()
        if id(current) in seen:
            continue
        seen.add(id(current))
        if type(current).__name__ in {"PDFPasswordIncorrect", "PDFEncryptionError"}:
            return True
        pending.extend(arg for arg in current.args if isinstance(arg, BaseException))
        if current.__cause__ is not None:
            pending.append(current.__cause__)
        if current.__context__ is not None:
            pending.append(current.__context__)
    return False
