"""Dependency licence gate (Engineering Process §7).

Every direct runtime dependency must appear in ``APPROVED`` with a licence that is
in ``ALLOWED_LICENSES``. Adding a dependency is therefore a deliberate, reviewed
act rather than something that arrives with a lock file.

Transitive dependencies arrive through ``uv.lock`` rather than through this file.
Their licences are reviewed with the lock file and again when the release SBOM is
produced; this gate covers the decision, not the resolution.
"""

from __future__ import annotations

import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

ALLOWED_LICENSES = frozenset(
    {
        "Apache-2.0",
        "MIT",
        "BSD-2-Clause",
        "BSD-3-Clause",
        "ISC",
        "PSF-2.0",
        "MPL-2.0",
        "Unlicense",
        "CC0-1.0",
    }
)

# Direct runtime dependency -> SPDX licence recorded at review time.
APPROVED: dict[str, str] = {
    # ASGI framework and data validation for the local API (ADR-015).
    "fastapi": "MIT",
    # ASGI server the Tauri shell starts as the Python core.
    "uvicorn": "BSD-3-Clause",
    # Text and table extraction from text-based PDFs (ADR-009).
    "pdfplumber": "MIT",
    # Embedded vector store, one local collection per Knowledge Base (ADR-003).
    "qdrant-client": "Apache-2.0",
    # ONNX Runtime CPU inference for the BGE-M3 dense + sparse tier (S4).
    "onnxruntime": "MIT",
    # Array maths for the ONNX embedding tier (S4).
    "numpy": "BSD-3-Clause",
    # Tokenizer for the BGE-M3 ONNX tier (S4).
    "tokenizers": "Apache-2.0",
}


def _requirement_name(requirement: str) -> str:
    name = requirement
    for separator in ("[", ">", "<", "=", "!", "~", " ", ";"):
        name = name.split(separator, 1)[0]
    return name.strip()


def main() -> int:
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    requirements = data.get("project", {}).get("dependencies", [])
    declared = {_requirement_name(requirement) for requirement in requirements}

    failures: list[str] = []
    for name in sorted(declared):
        licence = APPROVED.get(name)
        if licence is None:
            failures.append(f"{name}: no reviewed licence recorded in APPROVED")
        elif licence not in ALLOWED_LICENSES:
            failures.append(f"{name}: licence {licence} is not on the allowlist")

    for name in sorted(set(APPROVED) - declared):
        failures.append(f"{name}: recorded in APPROVED but no longer a dependency")

    if failures:
        print("dependency licence gate failed:", file=sys.stderr)
        for failure in failures:
            print(f"  {failure}", file=sys.stderr)
        return 1

    print(f"dependency licence gate passed ({len(declared)} runtime dependencies)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
