"""Native file identity (ADR-004, S2).

Inside one volume a file keeps its native id across rename and move. Windows
reads it with ``GetFileInformationByHandleEx(FileIdInfo)`` on a handle opened
with zero desired access, so a cloud placeholder is not hydrated merely to be
identified. POSIX uses the device and inode from ``lstat``. When the platform
cannot provide one, identity falls back to path and content hash (ADR-004).
"""

from __future__ import annotations

import ctypes
import functools
import os

_OPEN_EXISTING = 3
_SHARE_ALL = 0x1 | 0x2 | 0x4
_FLAG_BACKUP_SEMANTICS = 0x02000000  # lets the same call open a directory handle too
_FILE_ID_INFO_CLASS = 18
_INVALID_HANDLE = ctypes.c_void_p(-1).value


class _FileId128(ctypes.Structure):
    _fields_ = [("identifier", ctypes.c_ubyte * 16)]


class _FileIdInfo(ctypes.Structure):
    _fields_ = [("volume_serial", ctypes.c_ulonglong), ("file_id", _FileId128)]


def identify(path: str) -> tuple[str, str] | None:
    """Return ``(volume_id, file_id)`` for a file, or ``None`` if unavailable."""
    if os.name == "nt":
        return _identify_windows(path)
    try:
        info = os.lstat(path)
    except OSError:
        return None
    return f"dev:{info.st_dev:x}", f"ino:{info.st_ino:x}"


@functools.lru_cache(maxsize=1)
def _kernel32() -> ctypes.WinDLL:  # type: ignore[name-defined]
    """Return the Win32 functions with argument types set once (Windows only)."""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
    kernel32.CreateFileW.argtypes = [  # type: ignore[attr-defined]
        ctypes.c_wchar_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_void_p,
    ]
    kernel32.CreateFileW.restype = ctypes.c_void_p  # type: ignore[attr-defined]
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]  # type: ignore[attr-defined]
    kernel32.CloseHandle.restype = ctypes.c_int  # type: ignore[attr-defined]
    kernel32.GetFileInformationByHandleEx.argtypes = [  # type: ignore[attr-defined]
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.c_void_p,
        ctypes.c_uint32,
    ]
    kernel32.GetFileInformationByHandleEx.restype = ctypes.c_int  # type: ignore[attr-defined]
    return kernel32


def _identify_windows(path: str) -> tuple[str, str] | None:
    kernel32 = _kernel32()
    handle = kernel32.CreateFileW(
        path, 0, _SHARE_ALL, None, _OPEN_EXISTING, _FLAG_BACKUP_SEMANTICS, None
    )
    if not handle or handle == _INVALID_HANDLE:
        return None
    try:
        info = _FileIdInfo()
        ok = kernel32.GetFileInformationByHandleEx(
            handle, _FILE_ID_INFO_CLASS, ctypes.byref(info), ctypes.sizeof(info)
        )
        if not ok:
            return None
        return f"win:{info.volume_serial:016x}", bytes(info.file_id.identifier).hex()
    finally:
        kernel32.CloseHandle(handle)
