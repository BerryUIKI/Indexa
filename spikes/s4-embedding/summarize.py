"""Render the measured runs as the Markdown tables used in README.md.

    python summarize.py out/results-t6.json out/results-t12.json out/results-small-t6.json
"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def render(path: Path) -> str:
    data = json.loads(path.read_text(encoding="utf-8"))
    lines = [
        f"### {path.stem}",
        "",
        f"- model: `{data['model']}`, pooling `{data['pooling']}`",
        f"- load: {data['load_seconds']:.2f} s, resident after load: "
        f"{data['rss_after_load_mb']:.0f} MB, peak: {data['peak_rss_mb']:.0f} MB",
        "",
        "| tokens | batch | median | chunks/s | ms/chunk | h per 100k chunks |",
        "|---:|---:|---:|---:|---:|---:|",
    ]
    for row in data["measurements"]:
        lines.append(
            f"| {row['tokens']} | {row['batch']} | {row['median_seconds'] * 1000:.0f} ms | "
            f"{row['chunks_per_second']:.1f} | {row['ms_per_chunk']:.0f} | "
            f"{row['hours_per_100k_chunks']:.1f} |"
        )
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    for argument in argv[1:]:
        print(render(Path(argument)))
        print()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
