"""Public-slice provenance (ADR-011 §1.1).

The public slice is committed, so its integrity is a matter of record: each file
must still be the exact bytes its source entry describes, and every entry must
name a licence and an https URL.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from indexa_eval.gold import DocumentEntry, Manifest
from indexa_eval.public import (
    PublicSliceError,
    build_entries,
    load_sources,
    merge,
    sources_path,
)


def write_corpus(tmp_path: Path) -> tuple[Path, Path]:
    corpus = tmp_path / "corpus"
    directory = corpus / "v1" / "public"
    directory.mkdir(parents=True)
    (directory / "example.md").write_text("# 示例\n\n中文内容。\n", encoding="utf-8")
    digest = hashlib.sha256((directory / "example.md").read_bytes()).hexdigest()
    payload = {
        "version": "v1",
        "documents": [
            {
                "document_id": "pub-01",
                "file": "example.md",
                "title": "示例",
                "url": "https://example.org/example.md",
                "licence": "Apache License 2.0",
                "language": "zh",
                "format": "md",
                "sha256": digest,
            }
        ],
    }
    path = directory / "SOURCES.json"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return corpus, path


def test_sources_round_trip(tmp_path: Path) -> None:
    _, path = write_corpus(tmp_path)
    sources = load_sources(path)
    assert len(sources) == 1
    assert sources[0].language == "zh"
    assert sources[0].to_dict()["document_id"] == "pub-01"


def test_entries_are_built_only_from_matching_bytes(tmp_path: Path) -> None:
    corpus, path = write_corpus(tmp_path)
    entries = build_entries(corpus, load_sources(path))
    assert entries[0].path == "public/example.md"
    assert entries[0].url == "https://example.org/example.md"
    assert (
        entries[0].sha256
        == hashlib.sha256((corpus / "v1" / "public" / "example.md").read_bytes()).hexdigest()
    )

    (corpus / "v1" / "public" / "example.md").write_text("# 改动\n", encoding="utf-8")
    with pytest.raises(PublicSliceError, match="does not match its recorded sha256"):
        build_entries(corpus, load_sources(path))


def test_a_missing_file_is_an_error(tmp_path: Path) -> None:
    corpus, path = write_corpus(tmp_path)
    (corpus / "v1" / "public" / "example.md").unlink()
    with pytest.raises(PublicSliceError, match="does not exist"):
        build_entries(corpus, load_sources(path))


def test_a_source_must_name_a_licence_and_an_https_url(tmp_path: Path) -> None:
    _, path = write_corpus(tmp_path)
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["documents"][0]["licence"] = ""
    payload["documents"][0]["url"] = "http://example.org/example.md"
    payload["documents"][0]["format"] = "pdf"
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(PublicSliceError) as raised:
        load_sources(path)
    message = str(raised.value)
    assert "licence is empty" in message
    assert "url must be https" in message
    assert "is not a pdf" in message


def test_a_duplicate_document_is_rejected(tmp_path: Path) -> None:
    _, path = write_corpus(tmp_path)
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["documents"].append(dict(payload["documents"][0]))
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(PublicSliceError, match="duplicate document id"):
        load_sources(path)


def test_merge_replaces_only_the_public_slice() -> None:
    synthetic = DocumentEntry(
        "syn-01", "synthetic", "md", "en", "a" * 64, path="synthetic/syn-01.md"
    )
    stale = DocumentEntry(
        "pub-99",
        "public",
        "pdf",
        "en",
        "b" * 64,
        path="public/old.pdf",
        url="https://x",
        licence="y",
    )
    manifest = Manifest("v1", "test", [synthetic, stale])
    replacement = DocumentEntry(
        "pub-01",
        "public",
        "md",
        "zh",
        "c" * 64,
        path="public/example.md",
        url="https://example.org",
        licence="Apache-2.0",
    )
    updated = merge(manifest, [replacement])
    assert [document.document_id for document in updated.documents] == ["pub-01", "syn-01"]
    assert updated.by_id()["syn-01"] == synthetic


def test_sources_path_is_next_to_the_documents(tmp_path: Path) -> None:
    assert sources_path(tmp_path) == tmp_path / "v1" / "public" / "SOURCES.json"
