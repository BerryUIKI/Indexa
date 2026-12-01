#!/usr/bin/env python3
"""Run S1 parsers over the generated corpus and report quality and cost."""

from __future__ import annotations

import argparse
import difflib
import json
import re
import threading
import time
from collections import Counter
from pathlib import Path

import psutil

PROCESS_START = time.perf_counter()
ROOT = Path(__file__).resolve().parent
CORPUS = ROOT / "corpus"
OUT = ROOT / "out"


class RssSampler(threading.Thread):
    def __init__(self) -> None:
        super().__init__(daemon=True)
        self._stop_event = threading.Event()
        self.peak = 0

    def run(self) -> None:
        process = psutil.Process()
        while not self._stop_event.is_set():
            try:
                self.peak = max(self.peak, process.memory_info().rss)
            except psutil.Error:
                break
            self._stop_event.wait(0.05)

    def stop(self) -> None:
        self._stop_event.set()
        self.join(timeout=2)


def tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", (text or "").lower())


def text_scores(ground_truth: str, extracted: str) -> tuple[float, float]:
    truth = Counter(tokens(ground_truth))
    found = Counter(tokens(extracted))
    if not truth:
        return 1.0, 1.0
    overlap = sum((truth & found).values())
    recall = overlap / max(1, sum(truth.values()))
    precision = overlap / max(1, sum(found.values()))
    return recall, precision


def order_score(ground_truth: str, extracted: str) -> float:
    truth = tokens(ground_truth)
    found = tokens(extracted)
    if not truth:
        return 1.0
    return difflib.SequenceMatcher(None, truth, found, autojunk=False).ratio()


def table_recall(ground_truth_tables: list[list[str]], extracted: str) -> float:
    flat = " " + " ".join(tokens(extracted)) + " "
    total = 0
    found = 0
    for table in ground_truth_tables:
        for cell in table:
            total += 1
            normalized = " ".join(tokens(cell))
            if normalized and f" {normalized} " in flat:
                found += 1
    return found / total if total else 1.0


def basic_modules():
    import docx
    import openpyxl
    import pdfplumber
    import pptx

    return {"docx": docx, "openpyxl": openpyxl, "pdfplumber": pdfplumber, "pptx": pptx}


def parse_basic(path: Path, kind: str, modules: dict) -> tuple[str, list[list[str]], int]:
    if kind == "pdf":
        pages = []
        tables: list[list[str]] = []
        with modules["pdfplumber"].open(str(path)) as document:
            for page in document.pages:
                pages.append(page.extract_text() or "")
                for table in page.extract_tables():
                    cells = [cell or "" for row in table for cell in row]
                    tables.append(cells)
        return "\n".join(pages), tables, max(1, len(pages))
    if kind == "docx":
        document = modules["docx"].Document(str(path))
        text = [paragraph.text for paragraph in document.paragraphs]
        tables = []
        for table in document.tables:
            cells = [cell.text for row in table.rows for cell in row.cells]
            tables.append(cells)
            text.extend(cells)
        return "\n".join(text), tables, 1
    if kind == "xlsx":
        workbook = modules["openpyxl"].load_workbook(str(path), data_only=True)
        values = []
        for sheet in workbook.worksheets:
            for row in sheet.iter_rows(values_only=True):
                for value in row:
                    if value is not None:
                        values.append(str(value))
        return "\n".join(values), [values], 1
    if kind == "pptx":
        presentation = modules["pptx"].Presentation(str(path))
        text = []
        tables = []
        for slide in presentation.slides:
            for shape in slide.shapes:
                if getattr(shape, "has_text_frame", False):
                    text.append(shape.text)
                if getattr(shape, "has_table", False):
                    cells = [
                        cell.text
                        for row in shape.table.rows
                        for cell in row.cells
                    ]
                    tables.append(cells)
                    text.extend(cells)
        return "\n".join(text), tables, max(1, len(presentation.slides))
    if kind == "md":
        return path.read_text(encoding="utf-8"), [], 1
    raise ValueError(f"unsupported kind: {kind}")


def parse_docling(path: Path, converter) -> tuple[str, list[list[str]], int]:
    result = converter.convert(str(path))
    document = result.document
    text = document.export_to_markdown()
    pages = len(getattr(document, "pages", {}) or {}) or 1
    return text, [], pages


def aggregate(documents: list[dict]) -> dict:
    by_kind: dict[str, dict] = {}
    for document in documents:
        bucket = by_kind.setdefault(document["kind"], {"count": 0, "seconds": 0.0, "recall": 0.0, "precision": 0.0, "order": 0.0, "table": 0.0, "pages": 0})
        bucket["count"] += 1
        bucket["seconds"] += document["seconds"]
        bucket["recall"] += document["text_recall"]
        bucket["precision"] += document["text_precision"]
        bucket["order"] += document["text_order"]
        bucket["table"] += document["table_recall"]
        bucket["pages"] += document["pages"]
    summary = {}
    for kind, bucket in by_kind.items():
        count = bucket["count"]
        summary[kind] = {
            "count": count,
            "avg_text_recall": round(bucket["recall"] / count, 4),
            "avg_text_precision": round(bucket["precision"] / count, 4),
            "avg_text_order": round(bucket["order"] / count, 4),
            "avg_table_recall": round(bucket["table"] / count, 4),
            "avg_seconds": round(bucket["seconds"] / count, 3),
            "avg_ms_per_page": round(1000 * bucket["seconds"] / max(1, bucket["pages"]), 1),
        }
    return summary


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--stack", choices=["basic", "docling"], required=True)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    manifest = json.loads((CORPUS / "ground_truth.json").read_text(encoding="utf-8"))
    documents = manifest["documents"]
    if args.limit:
        documents = documents[: args.limit]
    OUT.mkdir(parents=True, exist_ok=True)

    modules = basic_modules() if args.stack == "basic" else None
    converter = None
    converter_init_s = 0.0
    if args.stack == "docling":
        from docling.document_converter import DocumentConverter

        started = time.perf_counter()
        converter = DocumentConverter()
        converter_init_s = time.perf_counter() - started

    sampler = RssSampler()
    sampler.start()
    started = time.perf_counter()
    results = []
    for index, document in enumerate(documents):
        path = CORPUS / document["path"]
        doc_started = time.perf_counter()
        try:
            if args.stack == "basic":
                extracted, tables, pages = parse_basic(path, document["kind"], modules)
            else:
                extracted, tables, pages = parse_docling(path, converter)
            recall, precision = text_scores(document["text"], extracted)
            order = order_score(document["text"], extracted)
            table_score = table_recall(document["tables"], extracted)
            error = None
        except Exception as exception:  # noqa: BLE001
            extracted, pages = "", document["pages"]
            recall = precision = order = table_score = 0.0
            error = f"{type(exception).__name__}: {exception}"
        seconds = time.perf_counter() - doc_started
        results.append(
            {
                "id": document["id"],
                "kind": document["kind"],
                "pages": pages,
                "seconds": round(seconds, 4),
                "text_recall": round(recall, 4),
                "text_precision": round(precision, 4),
                "text_order": round(order, 4),
                "table_recall": round(table_score, 4),
                "chars": len(extracted),
                "error": error,
            }
        )
        if index == 0:
            first_doc_s = time.perf_counter() - started
        if (index + 1) % 25 == 0:
            print(f"{args.stack}: {index + 1}/{len(documents)}")
    total_s = time.perf_counter() - started
    sampler.stop()

    report = {
        "stack": args.stack,
        "process_wall_s": round(time.perf_counter() - PROCESS_START, 3),
        "converter_init_s": round(converter_init_s, 3),
        "first_doc_s": round(first_doc_s if documents else 0.0, 3),
        "total_s": round(total_s, 3),
        "peak_rss_mb": round(sampler.peak / (1024 * 1024), 1),
        "documents": results,
        "aggregates": aggregate(results),
        "errors": sum(1 for item in results if item["error"]),
    }
    output = args.out or OUT / f"results-{args.stack}.json"
    output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("stack", "process_wall_s", "converter_init_s", "total_s", "peak_rss_mb", "errors")}, indent=2))
    print(json.dumps(report["aggregates"], indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
