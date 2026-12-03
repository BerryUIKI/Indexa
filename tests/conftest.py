"""Shared fixtures: a migrated database, a populated KB, and a running app."""

from __future__ import annotations

import hashlib
import sqlite3
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from indexa.api.app import create_app
from indexa.api.config import ApiConfig
from indexa.storage import connection as connection_module
from indexa.storage.migrations import upgrade

TENANT = "local"
PRINCIPAL = "local-user"

# Not a credential: every test builds its own app against a temporary database.
TOKEN = "test-token-0123456789abcdef0123456789abcdef"
LOOPBACK = "127.0.0.1:8765"


@pytest.fixture
def database_path(tmp_path: Path) -> Path:
    """The SQLite file a test's connection and app both open."""
    return tmp_path / "indexa.db"


@pytest.fixture
def db(database_path: Path) -> Iterator[sqlite3.Connection]:
    """An empty file-backed database with client/schema-v1 applied."""
    connection = connection_module.connect(database_path)
    upgrade(connection)
    try:
        yield connection
    finally:
        connection.close()


@pytest.fixture
def tenant(db: sqlite3.Connection) -> str:
    """A tenant with one principal, matching the desktop deployment."""
    db.execute(
        "INSERT INTO tenants (id, name, created_at) VALUES (?, ?, 0)",
        (TENANT, "Local"),
    )
    db.execute(
        "INSERT INTO principals (tenant_id, id, kind, display_name, created_at) "
        "VALUES (?, ?, 'user', ? , 0)",
        (TENANT, PRINCIPAL, "Local user"),
    )
    return TENANT


@pytest.fixture
def make_kb(db: sqlite3.Connection, tenant: str) -> Callable[[str], str]:
    """Create a Knowledge Base and return its id."""

    def _make(kb_id: str) -> str:
        db.execute(
            "INSERT INTO knowledge_bases (tenant_id, id, name, created_by, created_at) "
            "VALUES (?, ?, ?, ?, 0)",
            (tenant, kb_id, kb_id, PRINCIPAL),
        )
        return kb_id

    return _make


@pytest.fixture
def api_config(database_path: Path) -> ApiConfig:
    return ApiConfig(token=TOKEN, db_path=database_path)


@pytest.fixture
def api(api_config: ApiConfig) -> Iterator[TestClient]:
    """A client for the real app, addressed the way the Tauri shell addresses it.

    The base URL and the peer address are both loopback, because the request guard
    rejects anything else.
    """
    app = create_app(api_config)
    with TestClient(app, base_url=f"http://{LOOPBACK}", client=("127.0.0.1", 50000)) as client:
        yield client


@pytest.fixture
def auth() -> dict[str, str]:
    """Headers that satisfy the launch-token check."""
    return {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture(scope="session")
def token() -> str:
    """The token every test app is built with."""
    return TOKEN


@pytest.fixture(scope="session")
def loopback() -> str:
    """The loopback authority the test client addresses."""
    return LOOPBACK


def build_kb_graph(db: sqlite3.Connection, tenant_id: str, kb_id: str) -> dict[str, str]:
    """Insert one complete row chain for a KB and return the ids.

    The chain covers every layer of ADR-004, ADR-006, and ADR-007 so that
    isolation tests exercise real foreign-key paths rather than single tables.
    """
    ids = {
        "source": f"src-{kb_id}",
        "document": f"doc-{kb_id}",
        "version": f"ver-{kb_id}",
        "extraction": f"ext-{kb_id}",
        "generation": f"gen-{kb_id}",
        "chunk": f"chunk-{kb_id}",
        "evidence": f"ev-{kb_id}",
        "claim": f"claim-{kb_id}",
        "ai_claim": f"aiclaim-{kb_id}",
        "link": f"link-{kb_id}",
        "artifact": f"art-{kb_id}",
        "artifact_version": f"artver-{kb_id}",
    }
    text = f"canary text for {kb_id}"
    quote_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()

    db.execute(
        "INSERT INTO sources (tenant_id, kb_id, id, name, origin_type, storage_mode, "
        "state, created_by, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, 'file', 'managed', 'active', ?, 0, 0)",
        (tenant_id, kb_id, ids["source"], "notes.md", PRINCIPAL),
    )
    db.execute(
        "INSERT INTO documents (tenant_id, kb_id, id, source_id, title, created_at) "
        "VALUES (?, ?, ?, ?, 'notes.md', 0)",
        (tenant_id, kb_id, ids["document"], ids["source"]),
    )
    db.execute(
        "INSERT INTO content_versions (tenant_id, kb_id, id, source_id, document_id, "
        "hash_algo, content_hash, size_bytes, origin, blob_ref, captured_at) "
        "VALUES (?, ?, ?, ?, ?, 'sha256', ?, ?, 'managed', ?, 0)",
        (
            tenant_id,
            kb_id,
            ids["version"],
            ids["source"],
            ids["document"],
            f"hash-{kb_id}",
            len(text),
            f"blobs/{kb_id}/hash",
        ),
    )
    db.execute(
        "INSERT INTO extractions (tenant_id, kb_id, id, content_version_id, parser_name, "
        "parser_version, config_hash, text, text_hash, created_at) "
        "VALUES (?, ?, ?, ?, 'plaintext', '1', 'cfg', ?, 'texthash', 0)",
        (tenant_id, kb_id, ids["extraction"], ids["version"], text),
    )
    db.execute(
        "INSERT INTO index_generations (tenant_id, kb_id, id, embedding_model, dimensions, "
        "chunker_version, state, is_active, created_at) "
        "VALUES (?, ?, ?, 'bge-m3', 1024, 'v1', 'ready', 1, 0)",
        (tenant_id, kb_id, ids["generation"]),
    )
    db.execute(
        "INSERT INTO chunks (tenant_id, kb_id, id, generation_id, extraction_id, "
        "char_start, char_end, text, text_hash, created_at) "
        "VALUES (?, ?, ?, ?, ?, 0, ?, ?, 'chunkhash', 0)",
        (tenant_id, kb_id, ids["chunk"], ids["generation"], ids["extraction"], len(text), text),
    )
    db.execute(
        "INSERT INTO evidence_spans (tenant_id, kb_id, id, extraction_id, char_start, "
        "char_end, quote_hash, hash_algo, created_at) "
        "VALUES (?, ?, ?, ?, 0, ?, ?, 'sha256', 0)",
        (tenant_id, kb_id, ids["evidence"], ids["extraction"], len(text), quote_hash),
    )
    db.execute(
        "INSERT INTO claims (tenant_id, kb_id, id, origin, text, normalized_text, created_at) "
        "VALUES (?, ?, ?, 'source', ?, ?, 0)",
        (tenant_id, kb_id, ids["claim"], text, text),
    )
    db.execute(
        "INSERT INTO claims (tenant_id, kb_id, id, origin, text, normalized_text, model, "
        "prompt_version, created_at) VALUES (?, ?, ?, 'ai', ?, ?, 'stub-model', 'p1', 0)",
        (tenant_id, kb_id, ids["ai_claim"], text, text),
    )
    db.execute(
        "INSERT INTO claim_occurrences (tenant_id, kb_id, claim_id, evidence_span_id, created_at) "
        "VALUES (?, ?, ?, ?, 0)",
        (tenant_id, kb_id, ids["claim"], ids["evidence"]),
    )
    db.execute(
        "INSERT INTO claim_evidence_spans (tenant_id, kb_id, id, claim_id, evidence_span_id, "
        "relation, strength, basis, confidence, method_version, created_at) "
        "VALUES (?, ?, ?, ?, ?, 'supports', 'strong', 'explicit', 0.9, 'v1', 0)",
        (tenant_id, kb_id, ids["link"], ids["claim"], ids["evidence"]),
    )
    db.execute(
        "INSERT INTO artifacts (tenant_id, kb_id, id, kind, title, created_by, created_at) "
        "VALUES (?, ?, ?, 'answer', 'Answer', ?, 0)",
        (tenant_id, kb_id, ids["artifact"], PRINCIPAL),
    )
    db.execute(
        "INSERT INTO artifact_versions (tenant_id, kb_id, id, artifact_id, version, content, "
        "created_by, created_at) VALUES (?, ?, ?, ?, 1, 'body', ?, 0)",
        (tenant_id, kb_id, ids["artifact_version"], ids["artifact"], PRINCIPAL),
    )
    db.execute(
        "INSERT INTO artifact_claims (tenant_id, kb_id, artifact_version_id, claim_id, "
        "position, rendered_as) VALUES (?, ?, ?, ?, 0, 'source')",
        (tenant_id, kb_id, ids["artifact_version"], ids["claim"]),
    )
    db.execute(
        "INSERT INTO verifications (tenant_id, kb_id, id, claim_id, claim_evidence_span_id, "
        "verdict, score, method_version, created_at) "
        "VALUES (?, ?, ?, ?, ?, 'supported', 1.0, 'v1', 0)",
        (tenant_id, kb_id, f"verif-{kb_id}", ids["claim"], ids["link"]),
    )
    return ids


@pytest.fixture
def seed() -> Callable[[sqlite3.Connection, str, str], dict[str, str]]:
    """Expose the graph builder as a fixture."""
    return build_kb_graph
