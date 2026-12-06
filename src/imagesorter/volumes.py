r"""Recognise drives by identity, not by drive letter.

Windows: a local drive is identified by its volume GUID (\\?\Volume{...}\),
which stays the same when a USB drive comes back as F: instead of E:.
Network shares are identified by their UNC path (mapped drives are resolved
to it). If neither works, the drive letter plus the volume serial is used.

Other systems (for development and a later NAS build) use the mount point.
"""

from __future__ import annotations

import os
import sqlite3
from dataclasses import dataclass
from typing import Protocol

from imagesorter.db import now
from imagesorter.paths import IS_WINDOWS, to_rel


@dataclass(frozen=True)
class VolumeInfo:
    guid: str            # stable identity, see module docstring
    mount: str           # where it is reachable right now, e.g. "E:\\"
    serial: str | None = None
    label: str | None = None
    fs: str | None = None


class VolumeResolver(Protocol):
    def volume_of(self, path: str) -> tuple[VolumeInfo, str]:
        """Volume holding an absolute path, and the path relative to its mount."""

    def locate(self, guid: str, serial: str | None = None) -> str | None:
        """Where a known volume is mounted now, or None if it is not connected."""


def _rel_to_mount(path: str, mount: str) -> str:
    rel = os.path.relpath(path, mount)
    return "" if rel == "." else to_rel(rel)


class PosixVolumeResolver:
    """Mount-point based identity for Linux and macOS."""

    def volume_of(self, path: str) -> tuple[VolumeInfo, str]:
        path = os.path.realpath(path)
        mount = path
        while not os.path.ismount(mount):
            parent = os.path.dirname(mount)
            if parent == mount:
                break
            mount = parent
        label = os.path.basename(mount.rstrip("/")) or "/"
        return VolumeInfo(guid="posix:" + mount, mount=mount, label=label), _rel_to_mount(path, mount)

    def locate(self, guid: str, serial: str | None = None) -> str | None:
        if not guid.startswith("posix:"):
            return None
        mount = guid[len("posix:"):]
        if os.path.isdir(mount) and (mount == "/" or os.path.ismount(mount)):
            return mount
        return None


class WindowsVolumeResolver:
    """Volume GUIDs via the Win32 API (ctypes, no extra packages)."""

    DRIVE_REMOTE = 4

    def __init__(self) -> None:
        import ctypes
        from ctypes import wintypes

        self._ct = ctypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        mpr = ctypes.WinDLL("mpr", use_last_error=True)
        DWORD, LPCWSTR, LPWSTR, BOOL = wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.BOOL

        self._GetVolumePathNameW = k32.GetVolumePathNameW
        self._GetVolumePathNameW.argtypes = [LPCWSTR, LPWSTR, DWORD]
        self._GetVolumePathNameW.restype = BOOL

        self._GetVolumeNameForVolumeMountPointW = k32.GetVolumeNameForVolumeMountPointW
        self._GetVolumeNameForVolumeMountPointW.argtypes = [LPCWSTR, LPWSTR, DWORD]
        self._GetVolumeNameForVolumeMountPointW.restype = BOOL

        self._GetVolumeInformationW = k32.GetVolumeInformationW
        self._GetVolumeInformationW.argtypes = [
            LPCWSTR, LPWSTR, DWORD, ctypes.POINTER(DWORD), ctypes.POINTER(DWORD),
            ctypes.POINTER(DWORD), LPWSTR, DWORD,
        ]
        self._GetVolumeInformationW.restype = BOOL

        self._GetVolumePathNamesForVolumeNameW = k32.GetVolumePathNamesForVolumeNameW
        self._GetVolumePathNamesForVolumeNameW.argtypes = [LPCWSTR, LPWSTR, DWORD, ctypes.POINTER(DWORD)]
        self._GetVolumePathNamesForVolumeNameW.restype = BOOL

        self._GetDriveTypeW = k32.GetDriveTypeW
        self._GetDriveTypeW.argtypes = [LPCWSTR]
        self._GetDriveTypeW.restype = wintypes.UINT

        self._WNetGetConnectionW = mpr.WNetGetConnectionW
        self._WNetGetConnectionW.argtypes = [LPCWSTR, LPWSTR, ctypes.POINTER(DWORD)]
        self._WNetGetConnectionW.restype = DWORD
        self._DWORD = DWORD

    # -- Win32 wrappers ---------------------------------------------------
    def _mount_of(self, path: str) -> str:
        buf = self._ct.create_unicode_buffer(32768)
        if not self._GetVolumePathNameW(path, buf, len(buf)):
            raise self._ct.WinError(self._ct.get_last_error())
        mount = buf.value
        return mount if mount.endswith("\\") else mount + "\\"

    def _volume_name(self, mount: str) -> str | None:
        buf = self._ct.create_unicode_buffer(64)
        if self._GetVolumeNameForVolumeMountPointW(mount, buf, len(buf)):
            return buf.value
        return None

    def _info(self, root: str) -> tuple[str | None, str | None, str | None]:
        ct = self._ct
        label = ct.create_unicode_buffer(261)
        fs = ct.create_unicode_buffer(261)
        serial, maxlen, flags = self._DWORD(), self._DWORD(), self._DWORD()
        ok = self._GetVolumeInformationW(
            root, label, len(label), ct.byref(serial), ct.byref(maxlen), ct.byref(flags), fs, len(fs)
        )
        if not ok:
            return None, None, None
        return f"{serial.value:08X}", label.value or None, fs.value or None

    def _unc_of_mapped(self, mount: str) -> str | None:
        buf = self._ct.create_unicode_buffer(1024)
        size = self._DWORD(len(buf))
        if self._WNetGetConnectionW(mount[:2], buf, self._ct.byref(size)) == 0 and buf.value:
            return buf.value.rstrip("\\") + "\\"
        return None

    # -- resolver API ------------------------------------------------------
    def volume_of(self, path: str) -> tuple[VolumeInfo, str]:
        path = os.path.abspath(path)
        mount = self._mount_of(path)
        rel = _rel_to_mount(path, mount)
        serial, label, fs = self._info(mount)

        if mount.startswith("\\\\"):
            return VolumeInfo("unc:" + mount.casefold(), mount, serial, label or mount.rstrip("\\").split("\\")[-1], fs), rel

        if self._GetDriveTypeW(mount) == self.DRIVE_REMOTE:
            unc = self._unc_of_mapped(mount)
            if unc:
                return VolumeInfo("unc:" + unc.casefold(), unc, serial, label or unc.rstrip("\\").split("\\")[-1], fs), rel

        vol = self._volume_name(mount)
        if vol:
            return VolumeInfo("win:" + vol, mount, serial, label, fs), rel
        return VolumeInfo("drive:" + mount.upper(), mount, serial, label, fs), rel

    def locate(self, guid: str, serial: str | None = None) -> str | None:
        if guid.startswith("win:"):
            vol = guid[len("win:"):]
            buf = self._ct.create_unicode_buffer(4096)
            needed = self._DWORD()
            if not self._GetVolumePathNamesForVolumeNameW(vol, buf, len(buf), self._ct.byref(needed)):
                return None
            raw = self._ct.wstring_at(self._ct.addressof(buf), needed.value)
            mounts = [m for m in raw.split("\0") if m]
            mounts.sort(key=lambda m: (len(m) != 3, m))  # prefer a drive letter
            for m in mounts:
                if self._volume_name(m) == vol:  # the letter still belongs to this drive
                    return m
            # Connected but without a drive letter: the GUID path still works.
            return vol if os.path.isdir(vol) else None
        if guid.startswith("unc:"):
            root = guid[len("unc:"):]
            return root if os.path.isdir(root) else None
        if guid.startswith("drive:"):
            mount = guid[len("drive:"):]
            if not os.path.isdir(mount):
                return None
            if serial and self._info(mount)[0] != serial:
                return None  # a different drive got this letter
            return mount
        return None


def default_resolver() -> VolumeResolver:
    return WindowsVolumeResolver() if IS_WINDOWS else PosixVolumeResolver()


def register_volume(conn: sqlite3.Connection, info: VolumeInfo) -> int:
    """Find or create the volume row for a connected drive; returns volume_id."""
    t = now()
    row = conn.execute("SELECT volume_id FROM volumes WHERE guid=?", (info.guid,)).fetchone()
    if row is None and info.serial and info.fs:
        # Same drive seen from a reinstalled or different PC: GUID changed, serial did not.
        rows = conn.execute(
            "SELECT volume_id FROM volumes WHERE serial=? AND fs=? AND is_online=0",
            (info.serial, info.fs),
        ).fetchall()
        if len(rows) == 1:
            row = rows[0]
    if row is None:
        cur = conn.execute(
            "INSERT INTO volumes(guid, serial, label, fs, last_mount, is_online, last_seen_at)"
            " VALUES (?,?,?,?,?,1,?)",
            (info.guid, info.serial, info.label, info.fs, info.mount, t),
        )
        return int(cur.lastrowid)
    conn.execute(
        "UPDATE volumes SET guid=?, serial=COALESCE(?, serial), label=COALESCE(?, label),"
        " fs=COALESCE(?, fs), last_mount=?, is_online=1, last_seen_at=? WHERE volume_id=?",
        (info.guid, info.serial, info.label, info.fs, info.mount, t, row["volume_id"]),
    )
    return int(row["volume_id"])


def refresh_volumes(conn: sqlite3.Connection, resolver: VolumeResolver) -> dict[int, str | None]:
    """Check which known drives are connected and where. Returns volume_id -> mount or None."""
    result: dict[int, str | None] = {}
    t = now()
    for row in conn.execute("SELECT volume_id, guid, serial FROM volumes").fetchall():
        mount = resolver.locate(row["guid"], row["serial"])
        result[row["volume_id"]] = mount
        if mount:
            conn.execute(
                "UPDATE volumes SET is_online=1, last_mount=?, last_seen_at=? WHERE volume_id=?",
                (mount, t, row["volume_id"]),
            )
        else:
            conn.execute("UPDATE volumes SET is_online=0 WHERE volume_id=?", (row["volume_id"],))
    return result


def describe(row: sqlite3.Row) -> str:
    """Human-friendly name for a volume row, e.g. "BACKUP (E:\\, NTFS)"."""
    name = row["label"] or "drive"
    bits = [b for b in (row["last_mount"], row["fs"]) if b]
    return f"{name} ({', '.join(bits)})" if bits else name
