"""ADR-002 invariant I4: SQL exists only in the storage layer.

The test scans product code for database access. It is deliberately crude — a
regex over source text — because its job is to fail loudly the first time someone
opens a connection outside the storage package, not to be a linter replacement.
"""

from __future__ import annotations

import re
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src" / "indexa"
STORAGE = SRC / "storage"

FORBIDDEN = {
    "sqlite3 import": re.compile(r"\bimport\s+sqlite3\b|\bfrom\s+sqlite3\b"),
    "cursor execution": re.compile(r"\.executescript?\s*\("),
    "raw SQL": re.compile(r"(?i)\b(?:SELECT|INSERT\s+INTO|UPDATE|DELETE\s+FROM|CREATE\s+TABLE)\b"),
}


def _product_modules() -> list[Path]:
    return [path for path in SRC.rglob("*.py") if STORAGE not in path.parents and path != STORAGE]


def test_sql_is_confined_to_the_storage_package() -> None:
    offenders: list[str] = []
    for path in _product_modules():
        source = path.read_text(encoding="utf-8")
        for label, pattern in FORBIDDEN.items():
            for match in pattern.finditer(source):
                line = source.count("\n", 0, match.start()) + 1
                offenders.append(f"{path.relative_to(SRC)}:{line}: {label}")

    assert offenders == [], "SQL found outside indexa/storage:\n" + "\n".join(offenders)


def test_the_scan_covers_product_code() -> None:
    """Guard against the scan silently matching nothing after a layout change."""
    modules = _product_modules()
    assert any(path.name == "__init__.py" for path in modules)
    assert not any(STORAGE in path.parents for path in modules)
