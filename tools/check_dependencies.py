"""Dependency licence gate (Engineering Process §7).

Every runtime dependency must appear in ``APPROVED`` with a licence that is in
``ALLOWED_LICENSES``. Adding a dependency is therefore a deliberate, reviewed act
rather than something that arrives with a lock file.

The project has no runtime dependencies at schema v1; this script exists so that
the first one cannot be added without a decision.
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

# dependency name -> SPDX licence recorded at review time.
APPROVED: dict[str, str] = {}


def _requirement_name(requirement: str) -> str:
    name = requirement
    for separator in ("[", ">", "<", "=", "!", "~", " ", ";"):
        name = name.split(separator, 1)[0]
    return name.strip()


def main() -> int:
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    requirements = data.get("project", {}).get("dependencies", [])

    failures: list[str] = []
    for requirement in requirements:
        name = _requirement_name(requirement)
        licence = APPROVED.get(name)
        if licence is None:
            failures.append(f"{name}: no reviewed licence recorded in APPROVED")
        elif licence not in ALLOWED_LICENSES:
            failures.append(f"{name}: licence {licence} is not on the allowlist")

    if failures:
        print("dependency licence gate failed:", file=sys.stderr)
        for failure in failures:
            print(f"  {failure}", file=sys.stderr)
        return 1

    print(f"dependency licence gate passed ({len(requirements)} runtime dependencies)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
