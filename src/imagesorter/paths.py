"""Where ImageSorter keeps its own data, and path helpers for Windows."""

from __future__ import annotations

import os
import sys
from pathlib import Path

IS_WINDOWS = sys.platform == "win32"


def default_data_dir() -> Path:
    """Folder for the index database and frame cache.

    IMAGESORTER_HOME wins. Otherwise %LOCALAPPDATA%\\ImageSorter on Windows
    (keep it on an SSD) and ~/.local/share/imagesorter elsewhere.
    """
    env = os.environ.get("IMAGESORTER_HOME")
    if env:
        return Path(env).expanduser()
    if IS_WINDOWS:
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "ImageSorter"
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "imagesorter"


def long_path(path: str | os.PathLike[str]) -> str:
    r"""Return a path Windows can open even past 260 characters.

    Adds the \\?\ prefix (\\?\UNC\ for network shares) on Windows.
    Other systems get the path back unchanged.
    """
    p = os.fspath(path)
    if not IS_WINDOWS or p.startswith("\\\\?\\"):
        return p
    p = os.path.abspath(p)
    if p.startswith("\\\\"):
        return "\\\\?\\UNC\\" + p[2:]
    return "\\\\?\\" + p


def to_rel(path: str) -> str:
    """Store relative paths with forward slashes on every system."""
    return path.replace("\\", "/").strip("/")


def rel_key(rel: str) -> str:
    """Key used to match a file on later scans.

    Windows file names are case-insensitive, so the key is case-folded there.
    """
    rel = to_rel(rel)
    return rel.casefold() if IS_WINDOWS else rel


def join_rel(mount: str, rel: str) -> str:
    """Turn a volume mount point and a stored relative path into a real path."""
    if not rel:
        return mount
    return os.path.join(mount, *rel.split("/"))
