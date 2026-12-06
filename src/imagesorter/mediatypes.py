"""Which files count as photos or videos."""

from __future__ import annotations

import os

RAW_EXTS = {
    ".dng", ".cr2", ".cr3", ".nef", ".nrw", ".arw", ".srf", ".sr2", ".raf", ".orf",
    ".rw2", ".pef", ".srw", ".x3f", ".3fr", ".iiq", ".rwl", ".erf", ".kdc", ".mrw",
}

PHOTO_EXTS = {
    ".jpg", ".jpeg", ".jpe", ".jfif", ".png", ".webp", ".gif", ".bmp", ".tif", ".tiff",
    ".heic", ".heif", ".hif", ".avif", ".jxl",
} | RAW_EXTS

VIDEO_EXTS = {
    ".mp4", ".m4v", ".mov", ".qt", ".mkv", ".webm", ".avi", ".wmv", ".asf", ".mts",
    ".m2ts", ".ts", ".mpg", ".mpeg", ".mpe", ".vob", ".3gp", ".3g2", ".flv", ".insv",
    ".lrv",
}


def kind_of(name: str) -> str | None:
    """'photo', 'video' or None for a file name."""
    ext = os.path.splitext(name)[1].lower()
    if ext in PHOTO_EXTS:
        return "photo"
    if ext in VIDEO_EXTS:
        return "video"
    return None
