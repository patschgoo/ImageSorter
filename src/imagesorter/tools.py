"""Find the helper programs ImageSorter needs: ExifTool and FFmpeg.

The Windows app ships both next to ImageSorter.exe. When running from
source, they come from PATH (ExifTool can be installed with winget from the
app) and FFmpeg falls back to the copy in the imageio-ffmpeg package.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

from imagesorter.paths import IS_WINDOWS

CREATE_NO_WINDOW = 0x08000000 if IS_WINDOWS else 0


def app_dir() -> Path | None:
    """Folder of ImageSorter.exe in the packaged app, else None."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return None


def _registry_path_dirs() -> list[str]:
    """PATH as saved in the registry: includes folders added after this app started."""
    if not IS_WINDOWS:
        return []
    import winreg

    dirs: list[str] = []
    for hive, key in (
        (winreg.HKEY_CURRENT_USER, r"Environment"),
        (winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
    ):
        try:
            with winreg.OpenKey(hive, key) as k:
                value, _ = winreg.QueryValueEx(k, "Path")
        except OSError:
            continue
        dirs += [os.path.expandvars(d) for d in str(value).split(";") if d]
    return dirs


def which(name: str) -> str | None:
    found = shutil.which(name)
    if found:
        return found
    extra = _registry_path_dirs()
    return shutil.which(name, path=os.pathsep.join(extra)) if extra else None


def find_exiftool(configured: str | None = None) -> str | None:
    candidates: list[str | None] = [configured]
    here = app_dir()
    if here:
        candidates.append(str(here / "exiftool" / "exiftool.exe"))
    candidates.append(which("exiftool"))
    if IS_WINDOWS:
        for base in (os.environ.get("LOCALAPPDATA"), os.environ.get("PROGRAMFILES"), os.environ.get("PROGRAMFILES(X86)")):
            if base:
                candidates += [
                    os.path.join(base, "Programs", "ExifTool", "ExifTool.exe"),
                    os.path.join(base, "ExifTool", "ExifTool.exe"),
                ]
    for c in candidates:
        if c and os.path.isfile(c):
            return c
    return None


def find_ffmpeg(configured: str | None = None) -> str | None:
    candidates: list[str | None] = [configured]
    here = app_dir()
    if here:
        candidates.append(str(here / "ffmpeg" / "ffmpeg.exe"))
    candidates.append(which("ffmpeg"))
    for c in candidates:
        if c and os.path.isfile(c):
            return c
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except (ImportError, RuntimeError):
        return None


def winget_available() -> bool:
    return IS_WINDOWS and which("winget") is not None


def install_exiftool_with_winget() -> tuple[bool, str]:
    """Install ExifTool with winget. Windows may ask for permission."""
    winget = which("winget")
    if not winget:
        return False, "winget is not available on this PC."
    try:
        proc = subprocess.run(
            [winget, "install", "--id", "OliverBetz.ExifTool", "-e", "--silent",
             "--accept-source-agreements", "--accept-package-agreements"],
            capture_output=True, timeout=600, creationflags=CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, str(e)
    out = (proc.stdout + proc.stderr).decode("utf-8", "replace").strip().splitlines()
    tail = "\n".join(out[-3:])
    return find_exiftool() is not None, tail
