"""The OpenAPI document as a file in the repository (ADR-015).

The document is generated from the application, not hand-written, so it cannot
describe endpoints that do not exist. It is then committed, so a change to the
contract shows up as a diff in review instead of appearing silently in a running
process. ``tests/test_openapi.py`` fails when the two disagree.
"""

from __future__ import annotations

import json
from pathlib import Path

from indexa.api.app import create_app
from indexa.api.config import ApiConfig

SPEC_PATH = Path(__file__).resolve().parents[3] / "openapi" / "indexa-v1.json"

# Not a credential. Generating the schema needs an app, and an app needs a
# configuration; this value is never used to serve a request.
_SCHEMA_TOKEN = "schema-export-only-not-a-credential-0000"


def build() -> dict[str, object]:
    """Return the OpenAPI document for the current code."""
    app = create_app(ApiConfig(token=_SCHEMA_TOKEN, db_path=Path("indexa.db")))
    return app.openapi()


def render() -> str:
    """Return the document as it is committed, newline-terminated."""
    return json.dumps(build(), indent=2, ensure_ascii=False) + "\n"
