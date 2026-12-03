"""Private-slice tooling (ADR-011 §1.1).

The private slice is the only one whose content must never be committed. These
tests pin the two properties that make that safe: no path is recorded, and the
digest cannot be reproduced without the salt.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from indexa_eval.gold import DocumentEntry, Manifest, validate_manifest
from indexa_eval.private import (
    MINIMUM_SALT_BYTES,
    PrivateSliceError,
    build_entries,
    discover,
    merge,
    salt_id,
    salted_hash,
)

SALT = b"a" * MINIMUM_SALT_BYTES


def slice_directory(tmp_path: Path) -> Path:
    directory = tmp_path / "documents"
    directory.mkdir(exist_ok=True)
    (directory / "one.md").write_text("# One\n\ntext\n", encoding="utf-8")
    (directory / "two.txt").write_text("two\n", encoding="utf-8")
    (directory / "ignored.docx").write_bytes(b"not in scope")
    return directory


def test_a_private_entry_records_neither_path_nor_filename(tmp_path: Path) -> None:
    entries = build_entries(slice_directory(tmp_path), SALT)
    assert [entry.document_id for entry in entries] == ["priv-01", "priv-02"]
    assert [entry.format for entry in entries] == ["md", "txt"]
    assert all(entry.path is None for entry in entries)
    assert all(entry.salt_id == salt_id(SALT) for entry in entries)
    assert "one.md" not in repr(entries)
    assert validate_manifest(Manifest("v1", "test", entries)) == []


def test_discovery_ignores_formats_the_parser_does_not_support(tmp_path: Path) -> None:
    assert [path.name for path in discover(slice_directory(tmp_path))] == ["one.md", "two.txt"]
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(PrivateSliceError, match="no PDF, Markdown, or TXT"):
        discover(empty)


def test_the_digest_depends_on_the_salt(tmp_path: Path) -> None:
    path = slice_directory(tmp_path) / "one.md"
    assert salted_hash(path, SALT) != salted_hash(path, b"b" * MINIMUM_SALT_BYTES)
    assert len(salted_hash(path, SALT)) == 64
    assert salt_id(SALT) != salt_id(b"b" * MINIMUM_SALT_BYTES)


def test_a_short_salt_is_refused(tmp_path: Path) -> None:
    with pytest.raises(PrivateSliceError, match="at least"):
        build_entries(slice_directory(tmp_path), b"short")


def test_a_language_map_overrides_the_default(tmp_path: Path) -> None:
    entries = build_entries(
        slice_directory(tmp_path), SALT, language="en", languages={"two.txt": "zh"}
    )
    assert [entry.language for entry in entries] == ["en", "zh"]
    with pytest.raises(PrivateSliceError, match="unknown language"):
        build_entries(slice_directory(tmp_path), SALT, languages={"one.md": "fr"})


def test_merging_replaces_only_the_private_slice(tmp_path: Path) -> None:
    kept = DocumentEntry("syn-01", "synthetic", "md", "en", "a" * 64, path="synthetic/syn-01.md")
    stale = DocumentEntry("priv-09", "private", "pdf", "en", "b" * 64, salt_id="old")
    manifest = Manifest("v1", "test", [kept, stale])
    updated = merge(manifest, build_entries(slice_directory(tmp_path), SALT))
    assert [document.document_id for document in updated.documents] == [
        "priv-01",
        "priv-02",
        "syn-01",
    ]
    assert updated.by_id()["syn-01"] == kept
