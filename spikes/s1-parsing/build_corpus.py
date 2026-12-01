#!/usr/bin/env python3
"""Build a 100-document corpus with known ground truth for S1.

Layout:
  corpus/pdf/report-000.pdf ... 40
  corpus/docx/report-000.docx ... 20
  corpus/xlsx/report-000.xlsx ... 10
  corpus/pptx/report-000.pptx ... 10
  corpus/md/report-000.md ... 20
  corpus/ground_truth.json
"""

from __future__ import annotations

import json
from pathlib import Path

from docx import Document
from openpyxl import Workbook
from pptx import Presentation
from pptx.util import Inches, Pt
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

ROOT = Path(__file__).resolve().parent
CORPUS = ROOT / "corpus"

PARAGRAPH_SENTENCES = [
    "This report describes the storage subsystem and its measured behaviour.",
    "The evaluation covers throughput, latency, and recovery under failure.",
    "Each section records the method, the observed result, and the limitation.",
    "Numbers are synthetic and exist only to exercise document extraction.",
    "Readers should treat the conclusion as a test fixture, not a product claim.",
]


def paragraph_text(doc_id: str, index: int) -> str:
    base = PARAGRAPH_SENTENCES[index % len(PARAGRAPH_SENTENCES)]
    return f"{doc_id} paragraph {index}: {base}"


def table_rows(doc_id: str, rows: int = 4, cols: int = 3) -> list[list[str]]:
    return [
        [f"{doc_id}-r{row}c{col}" for col in range(cols)]
        for row in range(rows)
    ]


def write_pdf(path: Path, doc_id: str) -> dict:
    title = f"Fixture report {doc_id}"
    paragraphs = [paragraph_text(doc_id, index) for index in range(5)]
    rows = table_rows(doc_id)
    styles = getSampleStyleSheet()
    story = [Paragraph(title, styles["Title"]), Spacer(1, 12)]
    for text in paragraphs:
        story.append(Paragraph(text, styles["BodyText"]))
        story.append(Spacer(1, 6))
    table = Table(rows, colWidths=[150, 150, 150])
    table.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, (0, 0, 0))]))
    story.append(table)
    SimpleDocTemplate(str(path), pagesize=A4).build(story)
    flat_cells = [cell for row in rows for cell in row]
    return {
        "text": "\n".join([title, *paragraphs, *flat_cells]),
        "tables": [flat_cells],
        "pages": 1,
    }


def write_docx(path: Path, doc_id: str) -> dict:
    document = Document()
    title = f"Fixture report {doc_id}"
    document.add_heading(title, level=0)
    paragraphs = [paragraph_text(doc_id, index) for index in range(5)]
    for text in paragraphs:
        document.add_paragraph(text)
    rows = table_rows(doc_id)
    table = document.add_table(rows=len(rows), cols=len(rows[0]))
    for row_index, row in enumerate(rows):
        for col_index, value in enumerate(row):
            table.cell(row_index, col_index).text = value
    document.save(str(path))
    flat_cells = [cell for row in rows for cell in row]
    return {
        "text": "\n".join([title, *paragraphs, *flat_cells]),
        "tables": [flat_cells],
        "pages": 1,
    }


def write_xlsx(path: Path, doc_id: str) -> dict:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Fixture"
    sheet["A1"] = f"Fixture workbook {doc_id}"
    values = []
    for row in range(2, 12):
        for col in range(1, 6):
            value = f"{doc_id}-cell-r{row}c{col}"
            sheet.cell(row=row, column=col, value=value)
            values.append(value)
    workbook.save(str(path))
    return {
        "text": "\n".join([f"Fixture workbook {doc_id}", *values]),
        "tables": [values],
        "pages": 1,
    }


def write_pptx(path: Path, doc_id: str) -> dict:
    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[6])
    title = f"Fixture deck {doc_id}"
    title_box = slide.shapes.add_textbox(Inches(0.5), Inches(0.3), Inches(9), Inches(0.8))
    title_frame = title_box.text_frame
    title_frame.text = title
    title_frame.paragraphs[0].font.size = Pt(24)
    paragraphs = [paragraph_text(doc_id, index) for index in range(4)]
    body_box = slide.shapes.add_textbox(Inches(0.5), Inches(1.2), Inches(9), Inches(2))
    body_frame = body_box.text_frame
    body_frame.text = paragraphs[0]
    for text in paragraphs[1:]:
        body_frame.add_paragraph().text = text
    rows = table_rows(doc_id, rows=3, cols=3)
    shape = slide.shapes.add_table(
        len(rows), len(rows[0]), Inches(0.5), Inches(4), Inches(6), Inches(1.5)
    )
    table = shape.table
    for row_index, row in enumerate(rows):
        for col_index, value in enumerate(row):
            table.cell(row_index, col_index).text = value
    second = presentation.slides.add_slide(presentation.slide_layouts[6])
    second_title = second.shapes.add_textbox(Inches(0.5), Inches(0.3), Inches(9), Inches(0.8))
    second_title.text_frame.text = f"{doc_id} appendix"
    second_body = second.shapes.add_textbox(Inches(0.5), Inches(1.2), Inches(9), Inches(2))
    second_body.text_frame.text = paragraph_text(doc_id, 9)
    presentation.save(str(path))
    flat_cells = [cell for row in rows for cell in row]
    return {
        "text": "\n".join(
            [title, *paragraphs, *flat_cells, f"{doc_id} appendix", paragraph_text(doc_id, 9)]
        ),
        "tables": [flat_cells],
        "pages": 2,
    }


def write_markdown(path: Path, doc_id: str) -> dict:
    title = f"# Fixture note {doc_id}"
    paragraphs = [paragraph_text(doc_id, index) for index in range(4)]
    rows = table_rows(doc_id, rows=2, cols=3)
    table_lines = ["| " + " | ".join(row) + " |" for row in rows]
    table_lines.insert(1, "| --- | --- | --- |")
    content = "\n\n".join([title, *paragraphs, "\n".join(table_lines)]) + "\n"
    path.write_text(content, encoding="utf-8")
    flat_cells = [cell for row in rows for cell in row]
    return {
        "text": "\n".join([title, *paragraphs, *flat_cells]),
        "tables": [flat_cells],
        "pages": 1,
    }


def main() -> None:
    CORPUS.mkdir(parents=True, exist_ok=True)
    for kind in ("pdf", "docx", "xlsx", "pptx", "md"):
        (CORPUS / kind).mkdir(parents=True, exist_ok=True)
    documents = []
    plan = [
        ("pdf", 40, write_pdf),
        ("docx", 20, write_docx),
        ("xlsx", 10, write_xlsx),
        ("pptx", 10, write_pptx),
        ("md", 20, write_markdown),
    ]
    for kind, count, writer in plan:
        for index in range(count):
            doc_id = f"{kind}-{index:03d}"
            path = CORPUS / kind / f"{doc_id}.{kind}"
            truth = writer(path, doc_id)
            documents.append(
                {
                    "id": doc_id,
                    "kind": kind,
                    "path": str(path.relative_to(CORPUS)),
                    "text": truth["text"],
                    "tables": truth["tables"],
                    "pages": truth["pages"],
                }
            )
    manifest = {
        "documents": documents,
        "counts": {kind: sum(1 for doc in documents if doc["kind"] == kind) for kind, _, _ in plan},
    }
    (CORPUS / "ground_truth.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8"
    )
    print(json.dumps(manifest["counts"], indent=2))


if __name__ == "__main__":
    main()
