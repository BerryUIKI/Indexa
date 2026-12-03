"""The product must never depend on the evaluation harness (ADR-011 §6.2).

Importing `indexa_eval` into the runtime would let evaluation-only code paths
reach users and would ship gold data inside the sidecar. The dependency arrow
points one way: the harness may import the product, never the reverse.
"""

from __future__ import annotations

import ast
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _imported_modules(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    modules: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            modules.append(node.module)
    return modules


def test_the_product_does_not_import_the_harness() -> None:
    offenders: list[str] = []
    for path in sorted((ROOT / "src" / "indexa").rglob("*.py")):
        for module in _imported_modules(path):
            if module == "indexa_eval" or module.startswith("indexa_eval."):
                offenders.append(f"{path.relative_to(ROOT)}: {module}")
    assert offenders == []


def test_the_harness_is_only_a_development_dependency() -> None:
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    runtime = data["project"]["dependencies"]
    development = data["dependency-groups"]["dev"]
    assert not any("indexa-eval" in requirement for requirement in runtime)
    assert any("indexa-eval" in requirement for requirement in development)


def test_the_desktop_shell_does_not_reference_the_harness() -> None:
    offenders = [
        str(path.relative_to(ROOT))
        for path in sorted((ROOT / "src-tauri").rglob("*.rs"))
        if "indexa_eval" in path.read_text(encoding="utf-8")
    ]
    assert offenders == []
