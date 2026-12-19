"""Folder import, identity, versions, and storage modes (ADR-004, ADR-005).

These tests drive the ingestion service against a real temporary directory and
a real SQLite file, so rename, delete, and hash behaviour is exercised on the
platform's own filesystem.
"""

from __future__ import annotations

import gzip
import hashlib
import os
import sqlite3
from collections.abc import Callable
from pathlib import Path

import pytest

from indexa.domain.scope import Scope
from indexa.ingestion import ImportIssue, ImportPathError, IngestionService, filesystem
from indexa.ingestion.blobs import BlobStore, BlobStoreError
from indexa.storage.database import Database


def _write(path: Path, content: str | bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, bytes):
        path.write_bytes(content)
    else:
        path.write_text(content, encoding="utf-8")
    return path


def _bump_mtime(path: Path) -> None:
    info = path.stat()
    os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns + 2_000_000_000))


def _run(
    database_path: Path,
    kb_id: str,
    path: Path | str,
    *,
    clock: Callable[[], int] | None = None,
    storage_mode: str = "managed",
    keep_snapshot: bool = False,
):
    blobs = BlobStore(database_path.parent)
    with Database(database_path).session() as session:
        service = IngestionService(session, blobs, clock=clock)
        return service.import_path(
            Scope.desktop(kb_id),
            str(path),
            storage_mode=storage_mode,  # type: ignore[arg-type]
            keep_snapshot=keep_snapshot,
        )


def _count(db: sqlite3.Connection, table: str, kb_id: str) -> int:
    row = db.execute(f"SELECT COUNT(*) FROM {table} WHERE kb_id = ?", (kb_id,)).fetchone()
    return int(row[0])


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ---------------------------------------------------------------------------
# Registration and the identity chain
# ---------------------------------------------------------------------------


def test_import_registers_the_identity_chain(
    db: sqlite3.Connection,
    tenant: str,
    make_kb: Callable[[str], str],
    database_path: Path,
    tmp_path: Path,
) -> None:
    make_kb("kb-a")
    data = b"# Notes\nAlpha is a fact.\n"
    notes = _write(tmp_path / "docs" / "notes.md", data)

    report = _run(database_path, "kb-a", tmp_path / "docs")

    assert (report.scanned, report.created, report.moved, report.updated) == (1, 1, 0, 0)
    assert report.unchanged == 0
    assert report.failed == 0 and report.errors == ()

    source = db.execute("SELECT * FROM sources WHERE kb_id = 'kb-a'").fetchone()
    assert source["name"] == "notes.md"
    assert source["origin_type"] == "file"
    assert source["storage_mode"] == "managed"
    assert source["keep_snapshot"] == 0
    assert source["state"] == "registered"
    assert source["created_by"] == "local-user"

    document = db.execute("SELECT * FROM documents WHERE kb_id = 'kb-a'").fetchone()
    assert document["source_id"] == source["id"]
    assert document["title"] == "notes.md"
    assert document["media_type"] == "text/markdown"

    digest = _digest(data)
    blob_ref = f"blobs/kb-a/{digest[:2]}/{digest}"
    version = db.execute("SELECT * FROM content_versions WHERE kb_id = 'kb-a'").fetchone()
    assert version["source_id"] == source["id"]
    assert version["document_id"] == document["id"]
    assert version["content_hash"] == digest
    assert version["hash_algo"] == "sha256"
    assert version["size_bytes"] == len(data)
    assert version["origin"] == "managed"
    assert version["blob_ref"] == blob_ref
    assert version["is_current"] == 1

    blob = db.execute("SELECT * FROM content_blobs WHERE kb_id = 'kb-a'").fetchone()
    assert blob["content_hash"] == digest
    assert blob["blob_ref"] == blob_ref
    assert blob["size_bytes"] == len(data)
    assert (tmp_path / blob_ref).read_bytes() == data

    location = db.execute("SELECT * FROM source_locations WHERE kb_id = 'kb-a'").fetchone()
    assert location["source_id"] == source["id"]
    assert location["path"] == str(notes)
    assert location["path_nfc"] == filesystem.path_key(str(notes))
    assert location["is_current"] == 1
    assert location["missing_since"] is None
    assert location["size_bytes"] == len(data)
    assert location["mtime_ns"] == notes.stat().st_mtime_ns
    assert location["volume_id"] is not None and location["file_id"] is not None


def test_a_single_file_can_be_imported(
    db: sqlite3.Connection,
    tenant: str,
    make_kb: Callable[[str], str],
    database_path: Path,
    tmp_path: Path,
) -> None:
    make_kb("kb-a")
    notes = _write(tmp_path / "notes.txt", "plain text")

    report = _run(database_path, "kb-a", notes)

    assert report.created == 1 and report.scanned == 1
    assert db.execute("SELECT title FROM documents").fetchone()["title"] == "notes.txt"


def test_identical_copies_share_one_blob_in_one_kb(
    db: sqlite3.Connection,
    tenant: str,
    make_kb: Callable[[str], str],
    database_path: Path,
    tmp_path: Path,
) -> None:
    make_kb("kb-a")
    folder = tmp_path / "docs"
    _write(folder / "a.txt", "the same bytes")
    _write(folder / "b.txt", "the same bytes")

    report = _run(database_path, "kb-a", folder)

    assert report.scanned == 2 and report.created == 2
    assert report.deduplicated == 1
    assert _count(db, "sources", "kb-a") == 2
    assert _count(db, "content_versions", "kb-a") == 2
    assert _count(db, "content_blobs", "kb-a") == 1
    refs = {
        row["blob_ref"]
        for row in db.execute("SELECT blob_ref FROM content_versions WHERE kb_id = 'kb-a'")
    }
    assert len(refs) == 1
    stored = [path for path in (tmp_path / "blobs").rglob("*") if path.is_file()]
    assert len(stored) == 1


def test_blobs_and_rows_never_cross_knowledge_bases(
    db: sqlite3.Connection,
    tenant: str,
    make_kb: Callable[[str], str],
    database_path: Path,
    tmp_path: Path,
) -> None:
    make_kb("kb-a")
    make_kb("kb-b")
    data = b"shared content across two knowledge bases"
    folder_a = tmp_path / "a"
    folder_b = tmp_path / "b"
    _write(folder_a / "doc.txt", data)
    _write(folder_b / "doc.txt", data)

    report_a = _run(database_path, "kb-a", folder_a)
    report_b = _run(database_path, "kb-b", folder_b)

    assert report_a.created == 1 and report_a.deduplicated == 0
    # The second Knowledge Base never reuses the first one's blob (ADR-002 I6).
    assert report_b.created == 1 and report_b.deduplicated == 0
    assert _count(db, "content_blobs", "kb-a") == 1
    assert _count(db, "content_blobs", "kb-b") == 1
    digest = _digest(data)
    assert (tmp_path / "blobs" / "kb-a" / digest[:2] / digest).is_file()
    assert (tmp_path / "blobs" / "kb-b" / digest[:2] / digest).is_file()

    sources_a = {row["id"] for row in db.execute("SELECT id FROM sources WHERE kb_id = 'kb-a'")}
    sources_b = {row["id"] for row in db.execute("SELECT id FROM sources WHERE kb_id = 'kb-b'")}
    assert sources_a and sources_b and sources_a.isdisjoint(sources_b)


# ---------------------------------------------------------------------------
# Rescan: unchanged, edited, renamed, missing, restored
# ---------------------------------------------------------------------------


def test_rescan_skips_hashing_when_size_and_mtime_match(
    db: sqlite3.Connection,
    tenant: str,
    make_kb: Callable[[str], str],
    database_path: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    make_kb("kb-a")
    folder = tmp_path / "docs"
    _write(folder / "notes.md", "unchanged content")

    first = _run(database_path, "kb-a", folder, clock=lambda: 1_000)
    assert first.created == 1

    def _must_not_hash(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("an unchanged file must not be hashed again")

    monkeypatch.setattr(filesystem, "hash_file_stable", _must_not_hash)
    second = _run(database_path, "kb-a", folder, clock=lambda: 2_000)

    assert second.scanned == 1 and second.unchanged == 1
    assert second.created == 0 and second.updated == 0
    assert _count(db, "sources", "kb-a") == 1
    assert _count(db, "content_versions", "kb-a") == 1
    location = db.execute("SELECT * FROM source_locations WHERE kb_id = 'kb-a'").fetchone()
    assert location["first_seen_at"] == 1_000
    assert location["last_seen_at"] == 2_000


def test_an_edit_creates_a_new_version_and_retains_the_old_one(
    db: sqlite3.Connection,
    tenant: str,
    make_kb: Callable[[str], str],
    database_path: Path,
    tmp_path: Path,
) -> None:
    make_kb("kb-a")
    folder = tmp_path / "docs"
    notes = _write(folder / "notes.md", "version one")
    _run(database_path, "kb-a", folder)
    original = db.execute("SELECT * FROM content_versions WHERE kb_id = 'kb-a'").fetchone()

    _write(notes, "version two, longer")
    _bump_mtime(notes)
    report = _run(database_path, "kb-a", folder)

    assert report.updated == 1 and report.created == 0 and report.unchanged == 0
    versions = db.execute(
        "SELECT * FROM content_versions WHERE kb_id = 'kb-a' ORDER BY is_current DESC"
    ).fetchall()
    assert len(versions) == 2
    current, retired = versions[0], versions[1]
    assert current["is_current"] == 1
    assert current["content_hash"] == _digest(b"version two, longer")
    assert current["document_id"] == original["document_id"]
    assert current["source_id"] == original["source_id"]
    assert retired["id"] == original["id"]
    assert retired["is_current"] == 0
    assert retired["content_hash"] == _digest(b"version one")
    assert _count(db, "sources", "kb-a") == 1
    assert _count(db, "documents", "kb-a") == 1
    assert _count(db, "content_blobs", "kb-a") == 2


def test_rename_within_the_volume_keeps_the_source(
    db: sqlite3.Connection,
    tenant: str,
    make_kb: Callable[[str], str],
    database_path: Path,
    tmp_path: Path,
) -> None:
    make_kb("kb-a")
    folder = tmp_path / "docs"
    original = _write(folder / "a.md", "rename me")
    _run(database_path, "kb-a", folder)
    source_id = db.execute("SELECT id FROM sources WHERE kb_id = 'kb-a'").fetchone()["id"]

    renamed = folder / "sub" / "b.md"
    renamed.parent.mkdir()
    original.rename(renamed)
    report = _run(database_path, "kb-a", folder)

    assert report.moved == 1 and report.created == 0 and report.missing == 0
    assert _count(db, "sources", "kb-a") == 1
    assert _count(db, "content_versions", "kb-a") == 1
    assert db.execute("SELECT id FROM sources WHERE kb_id = 'kb-a'").fetchone()["id"] == source_id
    locations = db.execute(
        "SELECT * FROM source_locations WHERE kb_id = 'kb-a' ORDER BY is_current"
    ).fetchall()
    assert len(locations) == 2
    old, new = locations
    assert old["is_current"] == 0 and old["missing_since"] is not None
    assert old["path"] == str(original)
    assert new["is_current"] == 1 and new["path"] == str(renamed)
    assert new["source_id"] == source_id


def test_delete_sets_missing_and_keeps_versions_and_blob(
    db: sqlite3.Connection,
    tenant: str,
    make_kb: Callable[[str], str],
    database_path: Path,
    tmp_path: Path,
) -> None:
    make_kb("kb-a")
    folder = tmp_path / "docs"
    notes = _write(folder / "notes.md", "still here in the index")
    _run(database_path, "kb-a", folder, clock=lambda: 1_000)
    source_id = db.execute("SELECT id FROM sources WHERE kb_id = 'kb-a'").fetchone()["id"]

    notes.unlink()
    report = _run(database_path, "kb-a", folder, clock=lambda: 2_000)

    assert report.missing == 1 and report.scanned == 0 and report.created == 0
    source = db.execute("SELECT * FROM sources WHERE kb_id = 'kb-a'").fetchone()
    assert source["id"] == source_id and source["state"] == "missing"
    assert _count(db, "content_versions", "kb-a") == 1
    assert db.execute("SELECT is_current FROM content_versions").fetchone()["is_current"] == 1
    location = db.execute("SELECT * FROM source_locations WHERE kb_id = 'kb-a'").fetchone()
    assert location["is_current"] == 0
    assert location["missing_since"] == 2_000
    digest = _digest(b"still here in the index")
    assert (tmp_path / "blobs" / "kb-a" / digest[:2] / digest).is_file()

    # The file reappears at the same path: the same Source is registered again.
    _write(notes, "still here in the index")
    restored = _run(database_path, "kb-a", folder, clock=lambda: 3_000)

    assert restored.unchanged == 1 and restored.created == 0 and restored.missing == 0
    assert _count(db, "sources", "kb-a") == 1
    assert _count(db, "content_versions", "kb-a") == 1
    assert db.execute("SELECT state FROM sources").fetchone()["state"] == "registered"
    current = db.execute("SELECT * FROM source_locations WHERE is_current = 1").fetchall()
    assert len(current) == 1 and current[0]["path"] == str(notes)


def test_hash_fallback_detects_a_move_without_native_identity(
    db: sqlite3.Connection,
    tenant: str,
    make_kb: Callable[[str], str],
    database_path: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    make_kb("kb-a")
    folder = tmp_path / "docs"
    original = _write(folder / "a.md", "moved bytes")
    _run(database_path, "kb-a", folder)
    source_id = db.execute("SELECT id FROM sources WHERE kb_id = 'kb-a'").fetchone()["id"]

    monkeypatch.setattr("indexa.ingestion.native_id.identify", lambda path: None)
    renamed = folder / "b.md"
    original.rename(renamed)
    # A moved file looks new by path and has no native id; its content hash finds
    # the one disappeared Source (ADR-004 rule 3).
    db.execute("UPDATE source_locations SET volume_id = NULL, file_id = NULL WHERE kb_id = 'kb-a'")
    report = _run(database_path, "kb-a", folder)

    assert report.moved == 1 and report.created == 0 and report.missing == 0
    assert _count(db, "sources", "kb-a") == 1
    assert db.execute("SELECT id FROM sources").fetchone()["id"] == source_id
    current = db.execute("SELECT path FROM source_locations WHERE is_current = 1").fetchall()
    assert [row["path"] for row in current] == [str(renamed)]


def test_an_ambiguous_move_warns_and_registers_a_new_source(
    db: sqlite3.Connection,
    tenant: str,
    make_kb: Callable[[str], str],
    database_path: Path,
    tmp_path: Path,
) -> None:
    make_kb("kb-a")
    folder = tmp_path / "docs"
    a = _write(folder / "a.txt", "identical bytes")
    b = _write(folder / "b.txt", "identical bytes")
    _run(database_path, "kb-a", folder)
    assert _count(db, "sources", "kb-a") == 2

    a.unlink()
    b.unlink()
    _write(folder / "c.txt", "identical bytes")
    report = _run(database_path, "kb-a", folder)

    assert report.created == 1 and report.missing == 2
    assert report.warnings == (ImportIssue(str(folder / "c.txt"), "ambiguous-move"),)
    states = sorted(row["state"] for row in db.execute("SELECT state FROM sources"))
    assert states == ["missing", "missing", "registered"]


def test_hard_link_is_a_second_location_of_one_source(
    db: sqlite3.Connection,
    tenant: str,
    make_kb: Callable[[str], str],
    database_path: Path,
    tmp_path: Path,
) -> None:
    make_kb("kb-a")
    folder = tmp_path / "docs"
    first = _write(folder / "a.txt", "one file, two names")
    try:
        os.link(first, folder / "b.txt")
    except (OSError, NotImplementedError):
        pytest.skip("hard links are not supported in this environment")

    report = _run(database_path, "kb-a", folder)

    assert report.created == 1 and report.moved == 1
    assert _count(db, "sources", "kb-a") == 1
    assert _count(db, "content_versions", "kb-a") == 1
    current = db.execute("SELECT path FROM source_locations WHERE is_current = 1").fetchall()
    assert sorted(row["path"] for row in current) == sorted(
        [str(folder / "a.txt"), str(folder / "b.txt")]
    )


def test_importing_one_folder_does_not_retire_another(
    db: sqlite3.Connection,
    tenant: str,
    make_kb: Callable[[str], str],
    database_path: Path,
    tmp_path: Path,
) -> None:
    make_kb("kb-a")
    folder_a = tmp_path / "a"
    folder_b = tmp_path / "b"
    a_file = _write(folder_a / "a.md", "from a")
    _write(folder_b / "b.md", "from b")
    _run(database_path, "kb-a", folder_a)
    _run(database_path, "kb-a", folder_b)

    a_file.unlink()
    report = _run(database_path, "kb-a", folder_a)

    assert report.missing == 1
    states = {row["name"]: row["state"] for row in db.execute("SELECT name, state FROM sources")}
    assert states == {"a.md": "missing", "b.md": "registered"}
    current = db.execute("SELECT path FROM source_locations WHERE is_current = 1").fetchall()
    assert [row["path"] for row in current] == [str(folder_b / "b.md")]


# ---------------------------------------------------------------------------
# Storage modes
# ---------------------------------------------------------------------------


def test_linked_storage_keeps_no_bytes_by_default(
    db: sqlite3.Connection,
    tenant: str,
    make_kb: Callable[[str], str],
    database_path: Path,
    tmp_path: Path,
) -> None:
    make_kb("kb-a")
    folder = tmp_path / "docs"
    _write(folder / "notes.md", "linked content")

    report = _run(database_path, "kb-a", folder, storage_mode="linked")

    assert report.created == 1
    source = db.execute("SELECT * FROM sources WHERE kb_id = 'kb-a'").fetchone()
    assert source["storage_mode"] == "linked" and source["keep_snapshot"] == 0
    version = db.execute("SELECT * FROM content_versions WHERE kb_id = 'kb-a'").fetchone()
    assert version["origin"] == "linked"
    assert version["blob_ref"] is None
    assert _count(db, "content_blobs", "kb-a") == 0
    assert not (tmp_path / "blobs").exists()


def test_linked_snapshot_stores_a_compressed_copy(
    db: sqlite3.Connection,
    tenant: str,
    make_kb: Callable[[str], str],
    database_path: Path,
    tmp_path: Path,
) -> None:
    make_kb("kb-a")
    folder = tmp_path / "docs"
    data = b"snapshot payload " * 100
    _write(folder / "notes.md", data)

    report = _run(database_path, "kb-a", folder, storage_mode="linked", keep_snapshot=True)

    assert report.created == 1
    digest = _digest(data)
    ref = f"blobs/kb-a/{digest[:2]}/{digest}.gz"
    version = db.execute("SELECT * FROM content_versions WHERE kb_id = 'kb-a'").fetchone()
    assert version["origin"] == "snapshot"
    assert version["blob_ref"] == ref
    assert gzip.decompress((tmp_path / ref).read_bytes()) == data
    blob = db.execute("SELECT * FROM content_blobs WHERE kb_id = 'kb-a'").fetchone()
    assert blob["blob_ref"] == ref
    assert blob["size_bytes"] == len(data)


def test_managed_and_snapshot_encodings_coexist_in_one_kb(
    db: sqlite3.Connection,
    tenant: str,
    make_kb: Callable[[str], str],
    database_path: Path,
    tmp_path: Path,
) -> None:
    make_kb("kb-a")
    data = b"the same bytes, two storage modes"
    linked = tmp_path / "linked"
    managed = tmp_path / "managed"
    _write(linked / "notes.md", data)
    _write(managed / "notes.md", data)

    _run(database_path, "kb-a", linked, storage_mode="linked", keep_snapshot=True)
    report = _run(database_path, "kb-a", managed, storage_mode="managed")

    assert report.created == 1 and report.deduplicated == 0
    digest = _digest(data)
    assert _count(db, "content_blobs", "kb-a") == 1
    snapshot = db.execute("SELECT * FROM content_versions WHERE origin = 'snapshot'").fetchone()
    raw = db.execute("SELECT * FROM content_versions WHERE origin = 'managed'").fetchone()
    assert snapshot["blob_ref"] == f"blobs/kb-a/{digest[:2]}/{digest}.gz"
    assert raw["blob_ref"] == f"blobs/kb-a/{digest[:2]}/{digest}"
    assert (tmp_path / raw["blob_ref"]).read_bytes() == data
    assert gzip.decompress((tmp_path / snapshot["blob_ref"]).read_bytes()) == data


# ---------------------------------------------------------------------------
# Hostile input, links, and failures
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "   ",
        "relative/docs",
        "bad\x00path",
    ],
    ids=["empty", "blank", "relative", "null-byte"],
)
def test_invalid_paths_are_rejected(raw: str, tmp_path: Path) -> None:
    with pytest.raises(ImportPathError):
        filesystem.validate_root(raw)


def test_a_missing_root_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ImportPathError, match="No file or folder"):
        filesystem.validate_root(str(tmp_path / "does-not-exist"))


def test_a_link_inside_the_folder_is_skipped_not_followed(
    db: sqlite3.Connection,
    tenant: str,
    make_kb: Callable[[str], str],
    database_path: Path,
    tmp_path: Path,
) -> None:
    make_kb("kb-a")
    folder = tmp_path / "docs"
    _write(folder / "inside.txt", "inside")
    outside = _write(tmp_path / "outside.txt", "outside secret")
    try:
        os.symlink(outside, folder / "link.txt")
    except (OSError, NotImplementedError):
        pytest.skip("symbolic links are not supported in this environment")
    outside_dir = tmp_path / "outside-dir"
    _write(outside_dir / "secret.md", "secret")
    linked_dir_created = False
    try:
        os.symlink(outside_dir, folder / "linked-dir", target_is_directory=True)
        linked_dir_created = True
    except (OSError, NotImplementedError):
        pass

    report = _run(database_path, "kb-a", folder)

    assert report.scanned == 1 and report.created == 1
    assert report.skipped == (2 if linked_dir_created else 1)
    titles = [row["title"] for row in db.execute("SELECT title FROM documents")]
    assert titles == ["inside.txt"]


def test_a_link_as_the_root_is_rejected(tmp_path: Path) -> None:
    target = tmp_path / "target"
    _write(target / "a.txt", "x")
    link = tmp_path / "link"
    try:
        os.symlink(target, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symbolic links are not supported in this environment")

    with pytest.raises(ImportPathError, match="symbolic link or junction"):
        filesystem.validate_root(str(link))


def test_an_unreadable_file_is_reported_and_the_rest_still_imports(
    db: sqlite3.Connection,
    tenant: str,
    make_kb: Callable[[str], str],
    database_path: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    make_kb("kb-a")
    folder = tmp_path / "docs"
    _write(folder / "good.txt", "good")
    _write(folder / "bad.txt", "bad")
    real_hash = filesystem.hash_file_stable

    def _hash(path: str, **kwargs: object):
        if path.endswith("bad.txt"):
            raise filesystem.FileUnreadable("denied")
        return real_hash(path, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(filesystem, "hash_file_stable", _hash)
    report = _run(database_path, "kb-a", folder)

    assert report.scanned == 2 and report.created == 1 and report.failed == 1
    assert [(item.path, item.reason) for item in report.errors] == [
        (str(folder / "bad.txt"), "unreadable")
    ]
    assert [row["title"] for row in db.execute("SELECT title FROM documents")] == ["good.txt"]


@pytest.mark.parametrize("kb_id", ["../escape", "kb/inside", "kb with space", ""])
def test_blob_store_refuses_unsafe_knowledge_base_ids(kb_id: str) -> None:
    store = BlobStore(Path("unused"))
    with pytest.raises(BlobStoreError):
        store.ref(kb_id, "0" * 64)


def test_blob_store_refuses_a_non_digest_hash() -> None:
    store = BlobStore(Path("unused"))
    with pytest.raises(BlobStoreError):
        store.ref("kb-a", "../../etc/passwd")
