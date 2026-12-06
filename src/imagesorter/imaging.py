"""Open photos (including HEIC and RAW) and grab video frames as Pillow images."""

from __future__ import annotations

import io
import os
import subprocess
from pathlib import Path

from PIL import Image, ImageOps

from imagesorter.mediatypes import RAW_EXTS
from imagesorter.paths import long_path
from imagesorter.tools import CREATE_NO_WINDOW

try:  # HEIC/HEIF from iPhones and some Android phones
    from pi_heif import register_heif_opener

    register_heif_opener()
except ImportError:  # pragma: no cover
    pass

Image.MAX_IMAGE_PIXELS = 300_000_000  # panoramas are big but not malicious

# Formats the app window (Edge WebView2) shows directly.
BROWSER_IMAGE_EXTS = {".jpg", ".jpeg", ".jpe", ".jfif", ".png", ".webp", ".gif", ".bmp", ".avif"}


class PreviewError(RuntimeError):
    pass


def open_photo(path: str, size_hint: int, exiftool: str | None = None) -> Image.Image:
    """Open a photo, upright, reduced cheaply towards size_hint where the format allows."""
    ext = os.path.splitext(path)[1].lower()
    if ext in RAW_EXTS:
        img = _raw_preview(path, exiftool)
    else:
        img = Image.open(long_path(path))
        if img.format == "JPEG":
            img.draft("RGB", (size_hint, size_hint))  # decode at 1/2, 1/4 or 1/8 size: much faster
    img = ImageOps.exif_transpose(img)
    if img.mode not in ("RGB", "RGBA"):
        img = img.convert("RGBA" if "A" in img.getbands() else "RGB")
    return img


def _raw_preview(path: str, exiftool: str | None) -> Image.Image:
    if not exiftool:
        raise PreviewError("RAW previews need ExifTool")
    for tag in ("-JpgFromRaw", "-PreviewImage", "-OtherImage", "-ThumbnailImage"):
        proc = subprocess.run(
            [exiftool, "-b", tag, "-charset", "filename=utf8", path],
            capture_output=True, timeout=60, creationflags=CREATE_NO_WINDOW,
        )
        if proc.stdout[:2] == b"\xff\xd8":
            return Image.open(io.BytesIO(proc.stdout))
    raise PreviewError("no preview image inside this RAW file")


def video_frame(path: str, ffmpeg: str | None, duration: float | None, width: int) -> Image.Image:
    """One representative frame: 20% in (at most 5 s), so it is not a black first frame."""
    if not ffmpeg:
        raise PreviewError("FFmpeg not found")
    at = min(duration * 0.2, 5.0) if duration else 1.0
    for seek in (at, 0.0):
        proc = subprocess.run(
            [ffmpeg, "-v", "error", "-ss", f"{seek:.2f}", "-i", path, "-frames:v", "1",
             "-vf", f"scale='min({width},iw)':-2", "-f", "image2pipe", "-vcodec", "png", "-"],
            capture_output=True, timeout=120, creationflags=CREATE_NO_WINDOW,
        )
        if proc.stdout:
            img = Image.open(io.BytesIO(proc.stdout))
            img.load()
            return img.convert("RGB")
        if seek == 0.0:
            err = proc.stderr.decode("utf-8", "replace").strip().splitlines()
            raise PreviewError(err[-1] if err else "FFmpeg could not read a frame")
    raise PreviewError("FFmpeg could not read a frame")  # pragma: no cover


def save_webp(img: Image.Image, dest: Path, max_px: int, quality: int = 78) -> None:
    img = img.copy()
    img.thumbnail((max_px, max_px), Image.Resampling.LANCZOS)
    if img.mode == "RGBA":
        background = Image.new("RGB", img.size, (14, 16, 19))
        background.paste(img, mask=img.getchannel("A"))
        img = background
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".tmp")
    img.save(tmp, "WEBP", quality=quality, method=4)
    os.replace(tmp, dest)
