"""Move files to the Recycle Bin. ImageSorter never deletes a photo for good.

Windows: the shell's own delete with "allow undo", so a file can be restored from the
Recycle Bin like any file deleted in Explorer. Only drives that have a Recycle Bin are
allowed (internal and external hard disks and SSDs). USB sticks, memory cards and
network shares have none: Windows would delete there for good, so ImageSorter refuses.
Windows also asks before it would delete a file for good anyway (too big for the bin, or
the bin turned off for that drive); saying No keeps the file.

Linux (from source): the desktop's trash through `gio trash`, where it exists.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
from pathlib import Path

from imagesorter.paths import IS_WINDOWS

log = logging.getLogger(__name__)

DRIVE_REMOVABLE, DRIVE_FIXED, DRIVE_REMOTE, DRIVE_CDROM = 2, 3, 4, 5


class TrashError(Exception):
    pass


def available() -> bool:
    """Whether this PC can move files to a Recycle Bin at all."""
    return IS_WINDOWS or shutil.which("gio") is not None


def why_not(path: str) -> str | None:
    """None if `path` can go to the Recycle Bin, otherwise the reason (for people)."""
    if not available():
        return "This system has no Recycle Bin that ImageSorter can use."
    if IS_WINDOWS:
        if path.startswith("\\\\"):
            return "Files on a network share cannot go to the Recycle Bin: Windows would delete them for good."
        kind = _drive_type(path)
        if kind == DRIVE_REMOTE:
            return "Files on a network drive cannot go to the Recycle Bin: Windows would delete them for good."
        if kind == DRIVE_REMOVABLE:
            return "USB sticks and memory cards have no Recycle Bin: Windows would delete the file for good."
        if kind != DRIVE_FIXED:
            return "This drive has no Recycle Bin."
    return None


def to_bin(path: str) -> None:
    """Move one file to the Recycle Bin, or raise TrashError (the file is then still there)."""
    reason = why_not(path)
    if reason:
        raise TrashError(reason)
    if not os.path.exists(path):
        raise TrashError("The file is no longer there.")
    if IS_WINDOWS:
        _windows_recycle(path)
    else:
        r = subprocess.run(["gio", "trash", "--", path], capture_output=True, text=True, check=False)
        if r.returncode != 0:
            raise TrashError((r.stderr or "gio trash failed").strip())
    if os.path.exists(path):
        raise TrashError("The file was kept (moving it to the Recycle Bin was cancelled).")
    log.info("moved to the Recycle Bin: %s", path)


# -- Windows ------------------------------------------------------------------------

def _drive_type(path: str) -> int:
    import ctypes
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.GetVolumePathNameW.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD]
    k32.GetVolumePathNameW.restype = wintypes.BOOL
    k32.GetDriveTypeW.argtypes = [wintypes.LPCWSTR]
    k32.GetDriveTypeW.restype = wintypes.UINT
    buf = ctypes.create_unicode_buffer(32768)
    if not k32.GetVolumePathNameW(os.path.abspath(path), buf, len(buf)):
        return 0
    return int(k32.GetDriveTypeW(buf.value))


def _windows_recycle(path: str) -> None:
    import ctypes
    from ctypes import wintypes

    class SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [
            ("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", wintypes.LPCWSTR),
            ("pTo", wintypes.LPCWSTR), ("fFlags", ctypes.c_ushort), ("fAnyOperationsAborted", wintypes.BOOL),
            ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", wintypes.LPCWSTR),
        ]

    FO_DELETE = 3
    FOF_SILENT, FOF_NOCONFIRMATION, FOF_ALLOWUNDO, FOF_NOERRORUI, FOF_WANTNUKEWARNING = 0x4, 0x10, 0x40, 0x400, 0x4000
    # The shell API does not take \\?\ paths; it needs a list ending in two zero characters.
    plain = str(Path(path))
    if plain.startswith("\\\\?\\"):
        plain = plain[4:]
    op = SHFILEOPSTRUCTW(
        None, FO_DELETE, plain + "\0", None,
        FOF_SILENT | FOF_NOCONFIRMATION | FOF_ALLOWUNDO | FOF_NOERRORUI | FOF_WANTNUKEWARNING,
        False, None, None,
    )
    shell32 = ctypes.WinDLL("shell32")
    shell32.SHFileOperationW.argtypes = [ctypes.POINTER(SHFILEOPSTRUCTW)]
    shell32.SHFileOperationW.restype = ctypes.c_int
    rc = shell32.SHFileOperationW(ctypes.byref(op))
    if op.fAnyOperationsAborted:
        raise TrashError("Cancelled: the file was kept.")
    if rc != 0:
        raise TrashError(f"Windows could not move the file to the Recycle Bin (error {rc:#x}).")
