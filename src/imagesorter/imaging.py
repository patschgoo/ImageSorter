"""Open photos (including HEIC and RAW) and grab video frames as Pillow images."""

from __future__ import annotations

import io
import os
import re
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


def video_frame(
    path: str, ffmpeg: str | None, duration: float | None, width: int, at: float | None = None,
) -> Image.Image:
    """The frame at `at` seconds; by default 20% in (at most 5 s), so it is not a black first frame."""
    if not ffmpeg:
        raise PreviewError("FFmpeg not found")
    if at is None:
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


def video_frames(
    path: str, ffmpeg: str | None, size: int, duration: float | None,
    gap: float = 2.0, max_frames: int = 240,
) -> list[tuple[float, bytes]]:
    """Frames for search, squashed to size x size RGB: (second, pixels).

    Keyframes first (only those get decoded, so it is fast); if a video has too
    few of them, it is decoded at one frame every `gap` seconds instead. Long
    videos get a wider gap so there are at most `max_frames`.
    """
    if not ffmpeg:
        raise PreviewError("FFmpeg not found")
    if duration and duration / gap > max_frames:
        gap = duration / max_frames
    frames, found = _frames(path, ffmpeg, size, keyframes=True, gap=gap)
    duration = duration or found
    expected = min(max_frames, int((duration or 0) / (gap * 4)))
    if duration and duration > 4 and len(frames) < expected:
        if duration / gap > max_frames:
            gap = duration / max_frames
        frames = _frames(path, ffmpeg, size, keyframes=False, gap=gap)[0] or frames
    if not frames:
        raise PreviewError("FFmpeg could not read any frames")
    kept: list[tuple[float, bytes]] = []
    for t, px in frames:
        if not kept or t >= kept[-1][0] + gap * 0.9:
            kept.append((t, px))
    return kept[:max_frames]


def _frames(
    path: str, ffmpeg: str, size: int, keyframes: bool, gap: float,
) -> tuple[list[tuple[float, bytes]], float | None]:
    """Decoded frames and the video length FFmpeg reports."""
    vf = f"scale={size}:{size}:flags=bilinear,showinfo"
    if not keyframes:
        vf = f"fps=1/{gap:.3f}:round=down," + vf
    cmd = [ffmpeg, "-hide_banner", "-nostdin", "-v", "info"]
    if keyframes:
        cmd += ["-skip_frame", "nokey"]
    cmd += ["-i", path, "-an", "-sn", "-dn", "-vf", vf, "-fps_mode", "passthrough",
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    proc = subprocess.run(cmd, capture_output=True, timeout=1800, creationflags=CREATE_NO_WINDOW)
    n = size * size * 3
    data = proc.stdout
    times = [float(m) for m in re.findall(rb"pts_time:\s*([-0-9.]+)", proc.stderr)]
    count = min(len(data) // n, len(times))
    m = re.search(rb"Duration: (\d+):(\d\d):(\d\d(?:\.\d+)?)", proc.stderr)
    length = int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3]) if m else None
    return [(max(0.0, times[i]), data[i * n:(i + 1) * n]) for i in range(count)], length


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
