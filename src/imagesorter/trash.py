"""Move files to the Recycle Bin. ImageSorter never deletes a photo without asking.

Windows: the shell's own delete with "allow undo", so a file can be restored from the
Recycle Bin like any file deleted in Explorer, on drives that have one (internal and
external hard disks and SSDs). Windows also asks before it would delete a file for good
anyway (too big for the bin, or the bin turned off for that drive); saying No keeps it.

USB sticks and memory cards have no Recycle Bin (Windows would delete for good), so there
ImageSorter moves the file into a folder named "bin" at the top of that drive, keeping its
folders inside, with a marker file so it is not indexed again. From Clean up → Bin on drives
it can be put back, or deleted for good after a warning. If the drive already has a "bin"
folder of its own, "ImageSorter bin" is used instead.

Network shares are left alone: their own recycle bin, if any, is the NAS's business.

Linux (from source): the desktop's trash through `gio trash`, where it exists.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
from pathlib import Path

from imagesorter.paths import IS_WINDOWS, join_rel, long_path
from imagesorter.scanner import BIN_MARKER

log = logging.getLogger(__name__)

DRIVE_REMOVABLE, DRIVE_FIXED, DRIVE_REMOTE, DRIVE_CDROM = 2, 3, 4, 5


class TrashError(Exception):
    pass


def available() -> bool:
    """Whether this PC can move files to a Recycle Bin at all."""
    return IS_WINDOWS or shutil.which("gio") is not None


BIN_NAMES = ("bin", "ImageSorter bin")
BIN_README = (
    "ImageSorter moved these photos and videos here instead of deleting them,\r\n"
    "because this drive (a USB stick or memory card) has no Recycle Bin.\r\n\r\n"
    "In ImageSorter: Clean up -> Bin on drives puts them back or deletes them for good.\r\n"
    "You can also move them back yourself, or delete this folder when you no longer need them.\r\n"
)


def method(path: str) -> str:
    """How `path` would be put away: "recycle" (the Recycle Bin) or "drive_bin" (the bin folder on a
    USB stick or memory card). Raises TrashError where neither is possible."""
    if IS_WINDOWS:
        if path.startswith("\\\\") and not path.startswith("\\\\?\\"):
            raise TrashError("Files on a network share are left alone: delete them in Explorer if you want.")
        kind = _drive_type(path)
        if kind == DRIVE_REMOTE:
            raise TrashError("Files on a network drive are left alone: delete them in Explorer if you want.")
        if kind == DRIVE_REMOVABLE:
            return "drive_bin"
        if kind != DRIVE_FIXED:
            raise TrashError("This drive has no Recycle Bin.")
        return "recycle"
    if not available():
        raise TrashError("This system has no Recycle Bin that ImageSorter can use.")
    return "recycle"


def why_not(path: str) -> str | None:
    """None if `path` can be put away (Recycle Bin or a drive's bin folder), otherwise the reason."""
    try:
        method(path)
    except TrashError as e:
        return str(e)
    return None


def to_bin(path: str) -> None:
    """Move one file to the Recycle Bin, or raise TrashError (the file is then still there)."""
    if method(path) != "recycle":
        raise TrashError("This drive has no Recycle Bin.")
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


# -- the bin folder on USB sticks and memory cards ---------------------------------------

def bin_folder(mount: str) -> str:
    """The bin folder's name at the top of the drive mounted at `mount`, made if needed."""
    for name in BIN_NAMES:
        folder = join_rel(mount, name)
        lp = long_path(folder)
        if not os.path.exists(lp):
            os.makedirs(lp)
        elif not os.path.isdir(lp):
            continue
        elif not os.path.isfile(os.path.join(lp, BIN_MARKER)) and os.listdir(lp):
            continue                     # someone else's "bin": use the next name
        if not os.path.isfile(os.path.join(lp, BIN_MARKER)):
            with open(os.path.join(lp, BIN_MARKER), "w", encoding="utf-8") as fh:
                fh.write("ImageSorter's bin: not indexed. See README.txt.\n")
            with open(os.path.join(lp, "README.txt"), "w", encoding="utf-8", newline="") as fh:
                fh.write(BIN_README)
        return name
    raise TrashError("There is no room for a bin folder on this drive.")


def _free_name(mount: str, rel: str) -> str:
    stem, dot, ext = rel.rpartition(".")
    if not dot or "/" in ext:
        stem, ext = rel, ""
    n = 2
    candidate = rel
    while os.path.exists(long_path(join_rel(mount, candidate))):
        candidate = f"{stem} ({n}).{ext}" if ext else f"{stem} ({n})"
        n += 1
    return candidate


def to_drive_bin(mount: str, rel: str) -> str:
    """Move mount/rel into the drive's bin folder, keeping its folders; returns its new rel path."""
    src = join_rel(mount, rel)
    if not os.path.exists(long_path(src)):
        raise TrashError("The file is no longer there.")
    name = bin_folder(mount)
    target = _free_name(mount, f"{name}/{rel}")
    dst = join_rel(mount, target)
    try:
        os.makedirs(os.path.dirname(long_path(dst)), exist_ok=True)
        os.replace(long_path(src), long_path(dst))
    except OSError as e:
        raise TrashError(f"Could not move it into the bin folder: {e.strerror or e}") from e
    log.info("moved to the drive's bin folder: %s -> %s", src, dst)
    return target


def restore_from_drive_bin(mount: str, bin_rel: str, rel: str) -> str:
    """Put a file back where it was; returns the rel path it got (a new name if one is taken)."""
    src = join_rel(mount, bin_rel)
    if not os.path.exists(long_path(src)):
        raise TrashError("It is no longer in the bin folder.")
    target = _free_name(mount, rel)
    dst = join_rel(mount, target)
    try:
        os.makedirs(os.path.dirname(long_path(dst)), exist_ok=True)
        os.replace(long_path(src), long_path(dst))
    except OSError as e:
        raise TrashError(f"Could not put it back: {e.strerror or e}") from e
    log.info("put back from the drive's bin folder: %s", dst)
    return target


def delete_for_good(mount: str, bin_rel: str) -> None:
    """Delete a file in a drive's bin folder. Only ever called for paths inside the bin folder."""
    if bin_rel.replace("\\", "/").split("/", 1)[0] not in BIN_NAMES or ".." in bin_rel.replace("\\", "/").split("/"):
        raise TrashError("Not in the bin folder.")
    path = long_path(join_rel(mount, bin_rel))
    try:
        os.remove(path)
    except FileNotFoundError:
        pass
    except OSError as e:
        raise TrashError(f"Could not delete it: {e.strerror or e}") from e
    log.info("deleted for good from the drive's bin folder: %s", join_rel(mount, bin_rel))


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
