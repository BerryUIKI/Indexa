#!/usr/bin/env python3
"""Summarize S1 parser results as a markdown comparison table."""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "out"
KINDS = ["pdf", "docx", "xlsx", "pptx", "md"]


def load(name: str) -> dict | None:
    path = OUT / name
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> None:
    reports = {
        "specialized": load("results-basic.json"),
        "docling": load("results-docling.json"),
    }
    print("| Stack | Kind | Recall | Precision | Order | Table | Avg s/doc | ms/page |")
    print("|---|---|---|---|---|---|---|---|")
    for stack, report in reports.items():
        if report is None:
            print(f"| {stack} | — | — | — | — | — | — | — |")
            continue
        for kind in KINDS:
            values = report["aggregates"].get(kind)
            if values is None:
                continue
            print(
                f"| {stack} | {kind} | {values['avg_text_recall']:.3f} | "
                f"{values['avg_text_precision']:.3f} | {values['avg_text_order']:.3f} | "
                f"{values['avg_table_recall']:.3f} | {values['avg_seconds']:.3f} | "
                f"{values['avg_ms_per_page']:.1f} |"
            )
    print()
    for stack, report in reports.items():
        if report is None:
            print(f"- {stack}: not run")
            continue
        print(
            f"- {stack}: process {report.get('process_wall_s', report.get('startup_s'))}s, "
            f"parse {report['total_s']}s, peak RSS {report['peak_rss_mb']} MB, "
            f"errors {report['errors']}"
        )


if __name__ == "__main__":
    main()
