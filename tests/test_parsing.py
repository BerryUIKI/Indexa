"""Parsing and immutable Extractions (ADR-004, ADR-006, ADR-009).

The parser tests drive the pure router over fixed bytes, including hand-built
PDF fixtures for pages, tables, CJK text, scans, encryption, and corruption.
The service tests import real files and parse real ContentVersions against a
temporary database. The corpus test parses every Markdown, TXT, and text PDF in
the committed corpus v1.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Callable
from pathlib import Path

import pytest

from indexa.domain.anchors import resolve_quote
from indexa.domain.scope import Scope
from indexa.ingestion import BlobStore, IngestionService
from indexa.parsing import (
    OFFSET_ENCODING_VERSION,
    ParseError,
    ParserLimits,
    ParseTargetNotFound,
    ParsingService,
    detect_format,
    parse_bytes,
    parser_for,
)
from indexa.parsing.types import canonical_json
from indexa.storage.database import Database

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "eval" / "corpus" / "v1"


# ---------------------------------------------------------------------------
# Fixtures and helpers
# ---------------------------------------------------------------------------


def _write(path: Path, content: str | bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, bytes):
        path.write_bytes(content)
    else:
        path.write_text(content, encoding="utf-8")
    return path


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _import(
    database_path: Path,
    kb_id: str,
    path: Path | str,
    *,
    storage_mode: str = "managed",
    keep_snapshot: bool = False,
    clock: Callable[[], int] | None = None,
):
    blobs = BlobStore(database_path.parent)
    with Database(database_path).session() as session:
        service = IngestionService(session, blobs, clock=clock)
        return service.import_path(
            Scope.desktop(kb_id),
            str(path),
            storage_mode=storage_mode,  # type: ignore[arg-type]
            keep_snapshot=keep_snapshot,
        )


def _parse(
    database_path: Path,
    kb_id: str,
    version_id: str,
    *,
    clock: Callable[[], int] | None = None,
    limits: ParserLimits | None = None,
):
    blobs = BlobStore(database_path.parent)
    with Database(database_path).session() as session:
        service = ParsingService(session, blobs, clock=clock, limits=limits)
        return service.parse_content_version(Scope.desktop(kb_id), version_id)


def _version_for(db: sqlite3.Connection, kb_id: str, title: str) -> sqlite3.Row:
    return db.execute(
        "SELECT v.* FROM content_versions AS v"
        " JOIN documents AS d"
        " ON d.tenant_id = v.tenant_id AND d.kb_id = v.kb_id AND d.id = v.document_id"
        " WHERE v.kb_id = ? AND d.title = ? AND v.is_current = 1",
        (kb_id, title),
    ).fetchone()


def _pdf(objects: list[tuple[int, bytes]], *, trailer_extra: bytes = b"") -> bytes:
    """Build a small valid PDF with an accurate xref table for tests."""
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: dict[int, int] = {}
    for number, body in objects:
        offsets[number] = len(out)
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref_at = len(out)
    count = max(offsets) + 1
    out += f"xref\n0 {count}\n".encode() + b"0000000000 65535 f \n"
    for number in range(1, count):
        if number in offsets:
            out += f"{offsets[number]:010d} 00000 n \n".encode()
        else:
            out += b"0000000000 65535 f \n"
    out += f"trailer\n<< /Size {count} /Root 1 0 R".encode() + trailer_extra + b" >>\n"
    out += f"startxref\n{xref_at}\n%%EOF\n".encode()
    return bytes(out)


def _helvetica_page(stream: bytes, *, encrypt: bool = False) -> bytes:
    objects = [
        (1, b"<< /Type /Catalog /Pages 2 0 R >>"),
        (2, b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>"),
        (
            3,
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        ),
        (4, b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"),
        (
            5,
            b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        ),
    ]
    extra = b""
    if encrypt:
        objects.append(
            (
                6,
                b"<< /Filter /Standard /V 1 /R 2 /Length 40 /O <"
                + b"00" * 32
                + b"> /U <"
                + b"00" * 32
                + b"> /P -1 >>",
            )
        )
        extra = (
            b" /Encrypt 6 0 R"
            b" /ID [<0102030405060708090a0b0c0d0e0f10><0102030405060708090a0b0c0d0e0f10>]"
        )
    return _pdf(objects, trailer_extra=extra)


def _cjk_pdf() -> bytes:
    cmap = (
        b"/CIDInit /ProcSet findresource begin\n"
        b"12 dict begin\nbegincmap\n"
        b"/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def\n"
        b"/CMapName /TestCJK def\n/CMapType 2 def\n"
        b"1 begincodespacerange\n<0000> <FFFF>\nendcodespacerange\n"
        b"2 beginbfchar\n<0001> <4F60>\n<0002> <597D>\nendbfchar\n"
        b"endcmap\nCMapName currentdict /CMap defineresource pop\nend\nend\n"
    )
    stream = b"BT /F1 12 Tf 72 720 Td <00010002> Tj ET"
    objects = [
        (1, b"<< /Type /Catalog /Pages 2 0 R >>"),
        (2, b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>"),
        (
            3,
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        ),
        (
            4,
            b"<< /Type /Font /Subtype /Type0 /BaseFont /TestCJK "
            b"/Encoding /Identity-H /DescendantFonts [6 0 R] /ToUnicode 7 0 R >>",
        ),
        (
            5,
            b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        ),
        (
            6,
            b"<< /Type /Font /Subtype /CIDFontType2 /BaseFont /TestCJK "
            b"/CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) /Supplement 0 >> "
            b"/FontDescriptor 8 0 R /DW 1000 >>",
        ),
        (
            7,
            b"<< /Length " + str(len(cmap)).encode() + b" >>\nstream\n" + cmap + b"\nendstream",
        ),
        (
            8,
            b"<< /Type /FontDescriptor /FontName /TestCJK /Flags 4 "
            b"/FontBBox [0 0 1000 1000] /ItalicAngle 0 /Ascent 800 /Descent -200 "
            b"/CapHeight 700 /StemV 80 >>",
        ),
    ]
    return _pdf(objects)


def _table_pdf() -> bytes:
    stream = b"""
BT /F1 10 Tf 80 690 Td (Name) Tj 120 0 Td (Value) Tj ET
BT /F1 10 Tf 80 660 Td (Alpha) Tj 120 0 Td (42) Tj ET
72 720 m 272 720 l S
72 700 m 272 700 l S
72 670 m 272 670 l S
72 640 m 272 640 l S
72 640 m 72 720 l S
172 640 m 172 720 l S
272 640 m 272 720 l S
"""
    return _helvetica_page(stream)


def _two_page_pdf() -> bytes:
    first = b"BT /F1 12 Tf 72 720 Td (First page.) Tj ET"
    second = b"BT /F1 12 Tf 72 720 Td (Second page.) Tj ET"
    objects = [
        (1, b"<< /Type /Catalog /Pages 2 0 R >>"),
        (2, b"<< /Type /Pages /Kids [3 0 R 4 0 R] /Count 2 >>"),
        (
            3,
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 5 0 R >> >> /Contents 6 0 R >>",
        ),
        (
            4,
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 5 0 R >> >> /Contents 7 0 R >>",
        ),
        (5, b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"),
        (
            6,
            b"<< /Length " + str(len(first)).encode() + b" >>\nstream\n" + first + b"\nendstream",
        ),
        (
            7,
            b"<< /Length " + str(len(second)).encode() + b" >>\nstream\n" + second + b"\nendstream",
        ),
    ]
    return _pdf(objects)


# ---------------------------------------------------------------------------
# Pure parsers and the format router
# ---------------------------------------------------------------------------


def test_router_selects_known_formats_and_rejects_others() -> None:
    assert detect_format("notes.md") == "markdown"
    assert detect_format("NOTES.MARKDOWN") == "markdown"
    assert detect_format("notes.txt") == "text"
    assert detect_format("report.PDF") == "pdf"
    for name in ("notes.docx", "sheet.xlsx", "no-extension", "archive.json"):
        with pytest.raises(ParseError) as caught:
            detect_format(name)
        assert caught.value.reason == "unsupported-format"


def test_markdown_normalises_text_and_builds_a_section_tree() -> None:
    raw = (
        "\ufeff# Title\r\n\r\nIntro\r\n\r\n```\r\n# not a heading\r\n```\r\n\r\n"
        "## Sub\r\nBody\r\n\r\n### Deep\r\nx\r\n\r\n## Again\r\ny\r\n"
    ).encode("utf-8")

    parsed = parse_bytes("notes.md", raw)

    assert "\r" not in parsed.text and not parsed.text.startswith("\ufeff")
    assert parsed.parser_name == "markdown" and parsed.parser_version == "1"
    assert parsed.page_map == () and parsed.tables == ()
    sections = list(parsed.sections)
    assert [(s["title"], s["level"], s["parent"]) for s in sections] == [
        ("Title", 1, None),
        ("Sub", 2, 0),
        ("Deep", 3, 1),
        ("Again", 2, 0),
    ]
    assert "not a heading" not in [s["title"] for s in sections]
    assert sections[0]["char_start"] == 0
    assert sections[0]["char_end"] == len(parsed.text)
    assert parsed.text[sections[1]["char_start"] :].startswith("## Sub")
    assert parsed.text[sections[2]["char_start"] :].startswith("### Deep")
    assert parsed.text[sections[3]["char_start"] :].startswith("## Again")
    assert sections[2]["char_end"] == sections[3]["char_start"]


def test_cjk_and_emoji_offsets_are_code_points() -> None:
    text = "# 标题\n\n第一段 😀 结束\n\n## 小节\n内容\n"
    parsed = parse_bytes("cjk.md", text.encode("utf-8"))

    assert parsed.text == text
    heading = parsed.sections[1]
    start, end = int(heading["char_start"]), int(heading["char_end"])
    assert parsed.text[start:end] == "## 小节\n内容\n"
    assert parsed.text[start : start + 2] == "##"
    quote = "第一段 😀"
    quote_start = parsed.text.index(quote)
    quote_end = quote_start + len(quote)
    assert parsed.text[quote_start:quote_end] == quote
    assert quote_end - quote_start == 5  # code points, not UTF-8 bytes
    assert len(quote.encode("utf-8")) == 14
    resolved = resolve_quote(
        text=parsed.text,
        char_start=quote_start,
        char_end=quote_end,
        quote_hash=hashlib.sha256(quote.encode("utf-8")).hexdigest(),
        hash_algo="sha256",
    )
    assert resolved.valid and resolved.text == quote
    assert parsed.text_hash == hashlib.sha256(text.encode("utf-8")).hexdigest()
    assert parsed.offset_encoding_version == OFFSET_ENCODING_VERSION


def test_plain_text_is_deterministic_and_reports_bad_input() -> None:
    data = b"line one\r\nline two\rline three\r\n"
    first = parse_bytes("notes.txt", data)
    second = parse_bytes("notes.txt", data)

    assert first == second
    assert first.text == "line one\nline two\nline three\n"
    assert first.parser_name == "plaintext" and first.sections == ()
    assert first.text_hash == hashlib.sha256(first.text.encode("utf-8")).hexdigest()

    with pytest.raises(ParseError) as invalid:
        parse_bytes("bad.txt", b"\xff\xfe\x00")
    assert invalid.value.reason == "invalid-encoding"
    for empty in (b"", b"  \n\t\r\n"):
        with pytest.raises(ParseError) as blank:
            parse_bytes("empty.txt", empty)
        assert blank.value.reason == "empty-document"


def test_parser_limits_and_config_identity() -> None:
    data = b"hello world"
    big = parser_for("a.txt", limits=ParserLimits(max_input_bytes=100))
    small = parser_for("a.txt", limits=ParserLimits(max_input_bytes=2))

    assert big.config_hash != small.config_hash
    with pytest.raises(ParseError) as too_large:
        parse_bytes("a.txt", data, limits=ParserLimits(max_input_bytes=2))
    assert too_large.value.reason == "input-too-large"
    with pytest.raises(ParseError) as too_long:
        parse_bytes("a.txt", data, limits=ParserLimits(max_text_chars=3))
    assert too_long.value.reason == "output-too-large"


def test_pdf_page_map_aligns_with_code_point_offsets() -> None:
    parsed = parse_bytes("two.pdf", _two_page_pdf())

    assert parsed.parser_name == "pdfplumber"
    assert parsed.text == "First page.\n\nSecond page."
    assert list(parsed.page_map) == [
        {"page": 1, "char_start": 0, "char_end": 11},
        {"page": 2, "char_start": 13, "char_end": 25},
    ]
    for entry in parsed.page_map:
        start, end = int(entry["char_start"]), int(entry["char_end"])
        assert parsed.text[start:end] in {"First page.", "Second page."}
    assert parsed.text_hash == hashlib.sha256(parsed.text.encode("utf-8")).hexdigest()


def test_pdf_cjk_text_uses_code_point_offsets() -> None:
    parsed = parse_bytes("cjk.pdf", _cjk_pdf())

    assert parsed.text == "你好"
    assert parsed.page_map == ({"page": 1, "char_start": 0, "char_end": 2},)
    assert parsed.text[0:2] == "你好"
    assert len(parsed.text.encode("utf-8")) == 6


def test_pdf_tables_are_extracted_with_page_numbers() -> None:
    parsed = parse_bytes("table.pdf", _table_pdf())

    assert parsed.tables
    cells = {cell for table in parsed.tables for row in table["rows"] for cell in row if cell}
    assert {"Name", "Value", "Alpha", "42"} <= cells
    assert {table["page"] for table in parsed.tables} == {1}
    assert parse_bytes("table.pdf", _table_pdf()) == parsed


def test_pdf_failures_have_explicit_reasons() -> None:
    zero_page_pdf = _pdf(
        [
            (1, b"<< /Type /Catalog /Pages 2 0 R >>"),
            (2, b"<< /Type /Pages /Kids [] /Count 0 >>"),
        ]
    )
    cases = [
        ("scanned.pdf", _helvetica_page(b"q Q"), "scanned-pdf"),
        ("encrypted.pdf", _helvetica_page(b"BT ET", encrypt=True), "encrypted-pdf"),
        ("corrupt.pdf", b"%PDF-1.4\nnot a real pdf", "corrupt-pdf"),
        ("zero.pdf", zero_page_pdf, "empty-document"),
    ]
    for name, data, reason in cases:
        with pytest.raises(ParseError) as caught:
            parse_bytes(name, data)
        assert caught.value.reason == reason, name

    with pytest.raises(ParseError) as pages:
        parse_bytes("two.pdf", _two_page_pdf(), limits=ParserLimits(max_pages=1))
    assert pages.value.reason == "too-many-pages"
    assert pages.value.detail


# ---------------------------------------------------------------------------
# Extraction storage and immutable history
# ---------------------------------------------------------------------------


def test_parse_managed_version_stores_an_extraction(
    db: sqlite3.Connection,
    tenant: str,
    make_kb: Callable[[str], str],
    database_path: Path,
    tmp_path: Path,
) -> None:
    make_kb("kb-a")
    folder = tmp_path / "docs"
    _write(folder / "notes.md", "# Notes\n\nAlpha is a fact.\n")
    _import(database_path, "kb-a", folder)
    version = _version_for(db, "kb-a", "notes.md")

    record = _parse(database_path, "kb-a", version["id"], clock=lambda: 5_000)

    assert record.content_version_id == version["id"]
    assert record.document_id == version["document_id"]
    assert record.parser_name == "markdown" and record.parser_version == "1"
    assert len(record.config_hash) == 64
    assert record.offset_encoding_version == OFFSET_ENCODING_VERSION
    assert record.text == "# Notes\n\nAlpha is a fact.\n"
    assert record.text_hash == _digest(record.text.encode("utf-8"))
    assert record.sections[0]["title"] == "Notes"
    assert record.page_map == () and record.tables == ()
    assert record.created_at == 5_000 and record.is_current

    row = db.execute("SELECT * FROM extractions WHERE id = ?", (record.extraction_id,)).fetchone()
    assert row["tenant_id"] == tenant and row["kb_id"] == "kb-a"
    assert row["content_version_id"] == version["id"]
    assert row["parser_name"] == "markdown"
    assert row["config_hash"] == record.config_hash
    assert row["text"] == record.text and row["text_hash"] == record.text_hash
    assert row["offset_encoding_version"] == OFFSET_ENCODING_VERSION
    assert row["page_map"] == "[]"
    assert row["sections_json"] == canonical_json(list(record.sections))
    assert row["tables_json"] == "[]"
    assert row["is_current"] == 1 and row["created_at"] == 5_000


def test_reparsing_adds_an_extraction_and_keeps_old_evidence_resolvable(
    db: sqlite3.Connection,
    tenant: str,
    make_kb: Callable[[str], str],
    database_path: Path,
    tmp_path: Path,
) -> None:
    make_kb("kb-a")
    folder = tmp_path / "docs"
    _write(folder / "notes.txt", "Alpha is a fact.\n")
    _import(database_path, "kb-a", folder)
    version = _version_for(db, "kb-a", "notes.txt")
    first = _parse(database_path, "kb-a", version["id"], clock=lambda: 1_000)
    quote = "Alpha"
    quote_hash = hashlib.sha256(quote.encode("utf-8")).hexdigest()
    db.execute(
        "INSERT INTO evidence_spans (tenant_id, kb_id, id, extraction_id, char_start, "
        "char_end, quote_hash, hash_algo, created_at) VALUES (?, 'kb-a', 'span-1', ?, 0, 5, ?, "
        "'sha256', 1_000)",
        (tenant, first.extraction_id, quote_hash),
    )

    second = _parse(database_path, "kb-a", version["id"], clock=lambda: 2_000)

    assert second.extraction_id != first.extraction_id
    assert second.text == first.text and second.text_hash == first.text_hash
    rows = db.execute("SELECT id, text, is_current FROM extractions ORDER BY created_at").fetchall()
    assert [(row["id"], row["is_current"]) for row in rows] == [
        (first.extraction_id, 0),
        (second.extraction_id, 1),
    ]
    assert rows[0]["text"] == first.text
    with Database(database_path).session() as session:
        resolved = session.evidence(Scope.desktop("kb-a")).resolve("span-1")
    assert resolved is not None
    assert resolved["extraction_id"] == first.extraction_id
    assert resolved["extraction_text"] == first.text
    assert resolve_quote(
        text=resolved["extraction_text"],
        char_start=resolved["char_start"],
        char_end=resolved["char_end"],
        quote_hash=resolved["quote_hash"],
        hash_algo=resolved["hash_algo"],
    ).valid


def test_a_failed_reparse_leaves_the_current_extraction(
    db: sqlite3.Connection,
    tenant: str,
    make_kb: Callable[[str], str],
    database_path: Path,
    tmp_path: Path,
) -> None:
    make_kb("kb-a")
    folder = tmp_path / "docs"
    data = b"managed text bytes"
    _write(folder / "notes.txt", data)
    _import(database_path, "kb-a", folder)
    version = _version_for(db, "kb-a", "notes.txt")
    first = _parse(database_path, "kb-a", version["id"], clock=lambda: 1_000)
    digest = _digest(data)
    blob = tmp_path / "blobs" / "kb-a" / digest[:2] / digest
    blob.write_bytes(b"tampered stored bytes")

    with pytest.raises(ParseError) as caught:
        _parse(database_path, "kb-a", version["id"], clock=lambda: 2_000)

    assert caught.value.reason == "content-mismatch"
    rows = db.execute("SELECT id, is_current FROM extractions").fetchall()
    assert [(row["id"], row["is_current"]) for row in rows] == [(first.extraction_id, 1)]


def test_extraction_rows_are_immutable_except_the_current_flag(
    db: sqlite3.Connection,
    tenant: str,
    make_kb: Callable[[str], str],
    database_path: Path,
    tmp_path: Path,
) -> None:
    make_kb("kb-a")
    folder = tmp_path / "docs"
    _write(folder / "notes.txt", "immutable text")
    _import(database_path, "kb-a", folder)
    version = _version_for(db, "kb-a", "notes.txt")
    record = _parse(database_path, "kb-a", version["id"])

    with pytest.raises(sqlite3.DatabaseError, match="immutable"):
        db.execute("UPDATE extractions SET text = 'changed' WHERE id = ?", (record.extraction_id,))
    db.execute("UPDATE extractions SET is_current = 0 WHERE id = ?", (record.extraction_id,))
    assert db.execute("SELECT is_current FROM extractions").fetchone()["is_current"] == 0


def test_unsupported_format_fails_without_creating_an_extraction(
    db: sqlite3.Connection,
    tenant: str,
    make_kb: Callable[[str], str],
    database_path: Path,
    tmp_path: Path,
) -> None:
    make_kb("kb-a")
    folder = tmp_path / "docs"
    _write(folder / "notes.docx", "not a supported format")
    _import(database_path, "kb-a", folder)
    version = _version_for(db, "kb-a", "notes.docx")

    with pytest.raises(ParseError) as caught:
        _parse(database_path, "kb-a", version["id"])

    assert caught.value.reason == "unsupported-format"
    assert db.execute("SELECT COUNT(*) FROM extractions").fetchone()[0] == 0


def test_linked_storage_parses_from_the_source_and_rejects_changed_bytes(
    db: sqlite3.Connection,
    tenant: str,
    make_kb: Callable[[str], str],
    database_path: Path,
    tmp_path: Path,
) -> None:
    make_kb("kb-a")
    folder = tmp_path / "docs"
    notes = _write(folder / "notes.txt", "version one")
    _import(database_path, "kb-a", folder, storage_mode="linked")
    version_one = _version_for(db, "kb-a", "notes.txt")
    first = _parse(database_path, "kb-a", version_one["id"])
    assert first.text == "version one"

    _write(notes, "version two, longer")
    _import(database_path, "kb-a", folder, storage_mode="linked")
    version_two = _version_for(db, "kb-a", "notes.txt")
    assert version_two["id"] != version_one["id"]

    with pytest.raises(ParseError) as changed:
        _parse(database_path, "kb-a", version_one["id"])
    assert changed.value.reason == "source-changed"
    second = _parse(database_path, "kb-a", version_two["id"])
    assert second.text == "version two, longer"

    notes.unlink()
    _import(database_path, "kb-a", folder, storage_mode="linked")
    with pytest.raises(ParseError) as unavailable:
        _parse(database_path, "kb-a", version_two["id"])
    assert unavailable.value.reason == "source-unavailable"


def test_linked_snapshot_parses_retained_versions_after_change_and_delete(
    db: sqlite3.Connection,
    tenant: str,
    make_kb: Callable[[str], str],
    database_path: Path,
    tmp_path: Path,
) -> None:
    make_kb("kb-a")
    folder = tmp_path / "docs"
    notes = _write(folder / "notes.txt", "first snapshot")
    _import(database_path, "kb-a", folder, storage_mode="linked", keep_snapshot=True)
    version_one = _version_for(db, "kb-a", "notes.txt")

    _write(notes, "second snapshot, longer")
    _import(database_path, "kb-a", folder, storage_mode="linked", keep_snapshot=True)
    version_two = _version_for(db, "kb-a", "notes.txt")
    notes.unlink()
    _import(database_path, "kb-a", folder, storage_mode="linked", keep_snapshot=True)

    replayed = _parse(database_path, "kb-a", version_one["id"])
    assert replayed.text == "first snapshot"
    latest = _parse(database_path, "kb-a", version_two["id"])
    assert latest.text == "second snapshot, longer"


def test_content_versions_do_not_cross_knowledge_base_scopes(
    db: sqlite3.Connection,
    tenant: str,
    make_kb: Callable[[str], str],
    database_path: Path,
    tmp_path: Path,
) -> None:
    make_kb("kb-a")
    make_kb("kb-b")
    folder = tmp_path / "docs"
    _write(folder / "notes.txt", "canary text for kb-a")
    _import(database_path, "kb-a", folder)
    version = _version_for(db, "kb-a", "notes.txt")

    with pytest.raises(ParseTargetNotFound):
        _parse(database_path, "kb-b", version["id"])
    with pytest.raises(ParseTargetNotFound):
        _parse(database_path, "kb-a", "missing-version")

    record_a = _parse(database_path, "kb-a", version["id"])
    with Database(database_path).session() as session:
        other = session.extractions(Scope.desktop("kb-b"))
        assert other.get(record_a.extraction_id) is None
        assert other.current_for_version(version["id"]) is None
        assert other.for_version(version["id"]) == []
        own = session.extractions(Scope.desktop("kb-a"))
        assert own.current_for_version(version["id"])["id"] == record_a.extraction_id


# ---------------------------------------------------------------------------
# Corpus v1
# ---------------------------------------------------------------------------


def test_every_supported_document_in_corpus_v1_parses(
    db: sqlite3.Connection,
    tenant: str,
    make_kb: Callable[[str], str],
    database_path: Path,
) -> None:
    manifest = json.loads((CORPUS / "MANIFEST.json").read_text(encoding="utf-8"))
    documents = manifest["documents"]
    assert len(documents) == 50

    make_kb("kb-a")
    _import(database_path, "kb-a", CORPUS / "public")
    _import(database_path, "kb-a", CORPUS / "synthetic")
    rows = db.execute(
        "SELECT v.id, d.title FROM content_versions AS v"
        " JOIN documents AS d"
        " ON d.tenant_id = v.tenant_id AND d.kb_id = v.kb_id AND d.id = v.document_id"
        " WHERE v.kb_id = 'kb-a' AND v.is_current = 1"
    ).fetchall()
    version_by_title = {row["title"]: row["id"] for row in rows}
    manifest_titles = {Path(document["path"]).name for document in documents}
    assert len(manifest_titles) == 50
    assert manifest_titles <= set(version_by_title)

    expected_parser = {"md": "markdown", "txt": "plaintext", "pdf": "pdfplumber"}
    blobs = BlobStore(database_path.parent)
    results = {}
    with Database(database_path).session() as session:
        service = ParsingService(session, blobs, clock=lambda: 1_000)
        scope = Scope.desktop("kb-a")
        for document in documents:
            title = Path(document["path"]).name
            record = service.parse_content_version(scope, version_by_title[title])
            results[title] = record
            assert record.parser_name == expected_parser[document["format"]], title
            assert record.text.strip(), title
            assert record.text_hash == _digest(record.text.encode("utf-8")), title
            assert record.offset_encoding_version == OFFSET_ENCODING_VERSION
            for section in record.sections:
                start, end = int(section["char_start"]), int(section["char_end"])
                assert 0 <= start < end <= len(record.text), title
            if document["format"] == "pdf":
                assert record.page_map, title
                previous_end = 0
                for entry in record.page_map:
                    start, end = int(entry["char_start"]), int(entry["char_end"])
                    assert previous_end <= start <= end <= len(record.text), title
                    previous_end = end
            else:
                assert record.page_map == (), title

    # Re-parsing all text formats and one PDF gives the same text and digest.
    rerun_titles = [
        Path(document["path"]).name for document in documents if document["format"] in {"md", "txt"}
    ]
    pdf_records = [
        (len(results[Path(document["path"]).name].text), Path(document["path"]).name)
        for document in documents
        if document["format"] == "pdf"
    ]
    rerun_titles.append(min(pdf_records)[1])
    with Database(database_path).session() as session:
        service = ParsingService(session, blobs, clock=lambda: 2_000)
        scope = Scope.desktop("kb-a")
        for title in rerun_titles:
            again = service.parse_content_version(scope, version_by_title[title])
            original = results[title]
            assert again.extraction_id != original.extraction_id, title
            assert again.text == original.text, title
            assert again.text_hash == original.text_hash, title
            assert again.config_hash == original.config_hash, title
