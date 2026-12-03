"""Hardware fingerprint (ADR-011 §2.4).

Latency and throughput are only comparable on the same machine, so every report
records what it ran on. The fingerprint is best-effort: a field the platform
cannot answer is recorded as ``None`` and printed as "unknown" rather than
guessed.
"""

from __future__ import annotations

import ctypes
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path


def fingerprint() -> dict[str, object]:
    return {
        "cpu": _cpu_model(),
        "cores": os.cpu_count(),
        "ram_gb": _ram_gb(),
        "disk_type": _disk_type(),
        "os": f"{platform.system()} {platform.release()}",
        "os_build": platform.version(),
        "machine": platform.machine(),
        "python": platform.python_version(),
    }


def _cpu_model() -> str | None:
    if sys.platform == "win32":
        return _windows_cpu_model()
    if sys.platform.startswith("linux"):
        return _linux_cpu_model()
    if sys.platform == "darwin":
        return _sysctl("machdep.cpu.brand_string")
    return platform.processor() or None


def _windows_cpu_model() -> str | None:
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"HARDWARE\DESCRIPTION\System\CentralProcessor\0",
        ) as key:
            value, _ = winreg.QueryValueEx(key, "ProcessorNameString")
            return str(value).strip()
    except OSError:
        return platform.processor() or None


def _linux_cpu_model() -> str | None:
    try:
        for line in Path("/proc/cpuinfo").read_text(encoding="utf-8").splitlines():
            if line.lower().startswith("model name"):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or None


def _sysctl(name: str) -> str | None:
    try:
        result = subprocess.run(
            ["sysctl", "-n", name], capture_output=True, text=True, timeout=5, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return None
    value = result.stdout.strip()
    return value or None


def _ram_gb() -> float | None:
    total = _total_memory_bytes()
    if total is None:
        return None
    return round(total / (1024**3), 1)


def _total_memory_bytes() -> int | None:
    if sys.platform == "win32":
        return _windows_total_memory()
    if sys.platform.startswith("linux"):
        try:
            for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
                if line.startswith("MemTotal:"):
                    return int(line.split()[1]) * 1024
        except (OSError, ValueError, IndexError):
            return None
        return None
    if sys.platform == "darwin":
        try:
            result = subprocess.run(
                ["sysctl", "-n", "hw.memsize"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            return int(result.stdout.strip())
        except (OSError, ValueError, subprocess.SubprocessError):
            return None
    return None


class _MemoryStatusEx(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def _windows_total_memory() -> int | None:
    try:
        status = _MemoryStatusEx()
        status.dwLength = ctypes.sizeof(_MemoryStatusEx)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):  # type: ignore[attr-defined]
            return int(status.ullTotalPhys)
    except (AttributeError, OSError):
        pass
    return None


def _disk_type() -> str | None:
    if sys.platform == "win32":
        return _windows_disk_type()
    if sys.platform.startswith("linux"):
        return _linux_disk_type()
    if sys.platform == "darwin":
        return _darwin_disk_type()
    return None


def _windows_disk_type() -> str | None:
    """Ask PowerShell for the media type of the first physical disk.

    Best-effort: a machine without PowerShell, or a policy that blocks it, simply
    records ``None``. It never fails a scoring run.
    """
    powershell = shutil.which("powershell") or shutil.which("pwsh")
    if powershell is None:
        return None
    try:
        result = subprocess.run(
            [
                powershell,
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                "(Get-PhysicalDisk | Select-Object -First 1).MediaType",
            ],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    value = result.stdout.strip().lower()
    return value if value in {"ssd", "hdd", "scm", "unspecified"} else None


def _linux_disk_type() -> str | None:
    try:
        device = re.sub(r"\d+$", "", Path("/proc/mounts").read_text(encoding="utf-8").split()[0])
    except (OSError, IndexError):
        return None
    stem = Path("/sys/block") / Path(device).name / "queue" / "rotational"
    try:
        return "hdd" if stem.read_text(encoding="utf-8").strip() == "1" else "ssd"
    except OSError:
        return None


def _darwin_disk_type() -> str | None:
    try:
        result = subprocess.run(
            ["diskutil", "info", "/"], capture_output=True, text=True, timeout=10, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return None
    for line in result.stdout.splitlines():
        if "Solid State:" in line:
            return "ssd" if "Yes" in line else "hdd"
    return None
