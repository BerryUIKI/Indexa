#!/usr/bin/env python3
"""S2 spike: Windows native file identity experiment.

Creates temporary files, exercises rename/move/copy/hard-link/cross-volume
cases, and reports whether the native file ID is stable and discriminating.

Run:
    python -I spikes/s2-file-identity/win_file_id.py
    python -I spikes/s2-file-identity/win_file_id.py --out results.json
"""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import os
import shutil
import sys
import tempfile
from ctypes import wintypes
from pathlib import Path

FILE_ID_INFO_CLASS = 18
FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS = 0x400000
FILE_ATTRIBUTE_RECALL_ON_OPEN = 0x40000
MOVEFILE_REPLACE_EXISTING = 0x1
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)


class FILE_ID_128(ctypes.Structure):
    _fields_ = [("Identifier", ctypes.c_ubyte * 16)]


class FILE_ID_INFO(ctypes.Structure):
    _fields_ = [
        ("VolumeSerialNumber", ctypes.c_ulonglong),
        ("FileId", FILE_ID_128),
    ]


kernel32.CreateFileW.argtypes = [
    wintypes.LPCWSTR,
    wintypes.DWORD,
    wintypes.DWORD,
    wintypes.LPVOID,
    wintypes.DWORD,
    wintypes.DWORD,
    wintypes.HANDLE,
]
kernel32.CreateFileW.restype = wintypes.HANDLE
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CloseHandle.restype = wintypes.BOOL
kernel32.GetFileInformationByHandleEx.argtypes = [
    wintypes.HANDLE,
    ctypes.c_int,
    wintypes.LPVOID,
    wintypes.DWORD,
]
kernel32.GetFileInformationByHandleEx.restype = wintypes.BOOL
kernel32.GetVolumeNameForVolumeMountPointW.argtypes = [
    wintypes.LPCWSTR,
    wintypes.LPWSTR,
    wintypes.DWORD,
]
kernel32.GetVolumeNameForVolumeMountPointW.restype = wintypes.BOOL
kernel32.MoveFileExW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD]
kernel32.MoveFileExW.restype = wintypes.BOOL
kernel32.CreateHardLinkW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPVOID]
kernel32.CreateHardLinkW.restype = wintypes.BOOL


def open_metadata_handle(path: str) -> int:
    """Open with zero access so cloud placeholders are not hydrated."""
    handle = kernel32.CreateFileW(
        str(path),
        0,
        0x1 | 0x2 | 0x4,  # share read/write/delete
        None,
        3,  # OPEN_EXISTING
        0x02000000,  # FILE_FLAG_BACKUP_SEMANTICS
        None,
    )
    if not handle or handle == INVALID_HANDLE_VALUE:
        raise OSError(ctypes.get_last_error(), f"CreateFileW failed for {path}")
    return handle


def file_identity(path: str | Path) -> dict:
    handle = open_metadata_handle(str(path))
    try:
        info = FILE_ID_INFO()
        ok = kernel32.GetFileInformationByHandleEx(
            handle, FILE_ID_INFO_CLASS, ctypes.byref(info), ctypes.sizeof(info)
        )
        if not ok:
            return {"ok": False, "error": ctypes.get_last_error()}
        return {
            "ok": True,
            "volume_serial": int(info.VolumeSerialNumber),
            "file_id": bytes(info.FileId.Identifier).hex(),
        }
    finally:
        kernel32.CloseHandle(handle)


def content_hash(path: str | Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def volume_guid(root: str) -> str | None:
    buffer = ctypes.create_unicode_buffer(1024)
    if not kernel32.GetVolumeNameForVolumeMountPointW(root, buffer, len(buffer)):
        return None
    return buffer.value.rstrip("\\")


def same_id(left: dict, right: dict) -> bool:
    return (
        left.get("ok")
        and right.get("ok")
        and left["volume_serial"] == right["volume_serial"]
        and left["file_id"] == right["file_id"]
    )


def same_volume(left: dict, right: dict) -> bool:
    return bool(
        left.get("ok")
        and right.get("ok")
        and left["volume_serial"] == right["volume_serial"]
    )


def record(results: list[dict], name: str, passed: bool, observed: str, expected: str) -> None:
    results.append(
        {
            "test": name,
            "passed": bool(passed),
            "expected": expected,
            "observed": observed,
        }
    )
    print(f"[{'PASS' if passed else 'FAIL'}] {name}: {observed}")


def find_placeholder(root: Path, limit: int = 2000) -> tuple[Path | None, int | None]:
    if not root.exists():
        return None, None
    seen = 0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        for name in filenames:
            seen += 1
            if seen > limit:
                return None, None
            candidate = Path(dirpath) / name
            try:
                attrs = candidate.stat(follow_symlinks=False).st_file_attributes
            except OSError:
                continue
            if attrs & (FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS | FILE_ATTRIBUTE_RECALL_ON_OPEN):
                return candidate, attrs
    return None, None


def run() -> dict:
    payload = (b"indexa s2 spike payload\n" * 2048)
    results: list[dict] = []
    c_base = Path(tempfile.mkdtemp(prefix="indexa-s2-c-"))
    d_base: Path | None = None
    try:
        try:
            d_base = Path(tempfile.mkdtemp(prefix="indexa-s2-d-", dir="D:\\"))
        except OSError:
            d_base = None

        original = c_base / "original.txt"
        original.write_bytes(payload)
        base_id = file_identity(original)
        base_hash = content_hash(original)
        record(results, "baseline-id", base_id["ok"], json.dumps(base_id), "readable file ID")

        renamed = c_base / "renamed.txt"
        original.rename(renamed)
        renamed_id = file_identity(renamed)
        record(
            results,
            "rename-same-directory",
            same_id(base_id, renamed_id),
            f"{renamed_id}",
            "same file ID",
        )

        subdir = c_base / "sub"
        subdir.mkdir()
        moved = subdir / "moved.txt"
        shutil.move(str(renamed), str(moved))
        moved_id = file_identity(moved)
        record(
            results,
            "move-within-volume",
            same_id(base_id, moved_id),
            f"{moved_id}",
            "same file ID",
        )

        upper = subdir / "CASE.txt"
        moved.rename(upper)
        case_upper_id = file_identity(upper)
        lower = subdir / "case.txt"
        case_ok = bool(kernel32.MoveFileExW(str(upper), str(lower), MOVEFILE_REPLACE_EXISTING))
        lower_id = file_identity(lower) if case_ok else {"ok": False}
        record(
            results,
            "case-only-rename",
            case_ok and same_id(base_id, lower_id),
            f"move_ok={case_ok} id={lower_id}",
            "same file ID",
        )

        unicode_path = subdir / "unicode-\u6587\u4ef6.txt"
        lower.rename(unicode_path)
        unicode_id = file_identity(unicode_path)
        record(
            results,
            "unicode-rename",
            same_id(base_id, unicode_id),
            f"{unicode_id}",
            "same file ID",
        )

        unicode_path.write_bytes(payload + b"changed")
        edited_id = file_identity(unicode_path)
        edited_hash = content_hash(unicode_path)
        record(
            results,
            "edit-content",
            same_id(base_id, edited_id) and edited_hash != base_hash,
            f"id_stable={same_id(base_id, edited_id)} hash_changed={edited_hash != base_hash}",
            "same file ID, different hash",
        )

        copy_path = c_base / "copy.txt"
        shutil.copy2(unicode_path, copy_path)
        copy_id = file_identity(copy_path)
        record(
            results,
            "copy-same-volume",
            not same_id(edited_id, copy_id) and content_hash(copy_path) == edited_hash,
            f"id={copy_id} hash_equal={content_hash(copy_path) == edited_hash}",
            "different ID, same hash",
        )

        hardlink_path = c_base / "hardlink.txt"
        hardlink_ok = bool(
            kernel32.CreateHardLinkW(str(hardlink_path), str(unicode_path), None)
        )
        hardlink_id = file_identity(hardlink_path) if hardlink_ok else {"ok": False}
        record(
            results,
            "hard-link",
            hardlink_ok and same_id(edited_id, hardlink_id),
            f"created={hardlink_ok} id={hardlink_id}",
            "same file ID",
        )

        volume_guid_root = volume_guid("C:\\")
        guid_ok = False
        guid_id: dict = {"ok": False}
        if volume_guid_root:
            relative = os.path.relpath(unicode_path, "C:\\")
            guid_path = volume_guid_root + "\\" + relative
            try:
                guid_id = file_identity(guid_path)
                guid_ok = same_id(edited_id, guid_id)
            except OSError as error:
                guid_id = {"ok": False, "error": str(error)}
        record(
            results,
            "volume-guid-path",
            guid_ok,
            f"guid={volume_guid_root} id={guid_id}",
            "same file ID through the volume GUID path",
        )

        if d_base is not None:
            cross_copy = d_base / "cross-copy.txt"
            shutil.copy2(unicode_path, cross_copy)
            cross_copy_id = file_identity(cross_copy)
            record(
                results,
                "copy-cross-volume",
                not same_volume(edited_id, cross_copy_id)
                and content_hash(cross_copy) == edited_hash,
                f"id={cross_copy_id} hash_equal={content_hash(cross_copy) == edited_hash}",
                "different volume serial, same hash",
            )

            cross_source = d_base / "cross-move.txt"
            cross_source.write_bytes(payload)
            cross_source_id = file_identity(cross_source)
            cross_source_hash = content_hash(cross_source)
            cross_dest = c_base / "cross-moved.txt"
            shutil.move(str(cross_source), str(cross_dest))
            cross_dest_id = file_identity(cross_dest)
            record(
                results,
                "move-cross-volume",
                not same_volume(cross_source_id, cross_dest_id)
                and content_hash(cross_dest) == cross_source_hash,
                f"before={cross_source_id} after={cross_dest_id}",
                "different volume serial, same hash",
            )
        else:
            record(
                results,
                "cross-volume-tests",
                False,
                "no writable second volume",
                "a second volume for cross-volume tests",
            )

        onedrive_root = Path(os.environ.get("OneDrive", "D:\\OneDrive"))
        placeholder, attrs = find_placeholder(onedrive_root)
        if placeholder is not None:
            try:
                placeholder_id = file_identity(placeholder)
                record(
                    results,
                    "cloud-placeholder-id",
                    placeholder_id["ok"],
                    f"extension={placeholder.suffix} attrs=0x{attrs:x} id={placeholder_id}",
                    "file ID readable without hydrating content",
                )
            except OSError as error:
                record(results, "cloud-placeholder-id", False, str(error), "readable file ID")
        else:
            record(
                results,
                "cloud-placeholder-id",
                True,
                "no placeholder found in the scanned OneDrive tree",
                "informational",
            )

        record(
            results,
            "smb-share",
            True,
            "not tested: no controlled SMB share was written to",
            "informational; follow-up on a test share",
        )

        return {
            "environment": {
                "platform": sys.platform,
                "python": sys.version.split()[0],
                "temp_volume": "C:",
                "second_volume": "D:" if d_base else None,
            },
            "summary": {
                "total": len(results),
                "passed": sum(1 for item in results if item["passed"]),
                "failed": sum(1 for item in results if not item["passed"]),
            },
            "results": results,
        }
    finally:
        shutil.rmtree(c_base, ignore_errors=True)
        if d_base is not None:
            shutil.rmtree(d_base, ignore_errors=True)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    report = run()
    print(json.dumps(report, indent=2))
    if args.out is not None:
        args.out.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f"wrote {args.out}")
    return 0 if report["summary"]["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
