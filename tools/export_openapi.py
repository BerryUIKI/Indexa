"""Regenerate the committed OpenAPI document.

Run after any change to the API, and commit the result::

    uv run python tools/export_openapi.py
"""

from __future__ import annotations

from pathlib import Path

from indexa.api.openapi import SPEC_PATH, render

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    SPEC_PATH.parent.mkdir(parents=True, exist_ok=True)
    SPEC_PATH.write_text(render(), encoding="utf-8", newline="\n")
    print(f"wrote {SPEC_PATH.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
