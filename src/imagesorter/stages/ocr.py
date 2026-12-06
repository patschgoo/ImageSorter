"""Stage 'text': words in photos (screenshots, receipts, documents, signs).

Uses the OCR that is built into Windows 10 and 11: no download, and it reads
the languages installed in Windows (for example German and English).
The text goes into a full-text index that smart search also looks at.
"""

from __future__ import annotations

import asyncio
import os
import sqlite3
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from PIL import Image

from imagesorter import tools
from imagesorter.db import get_setting, transaction
from imagesorter.imaging import open_photo
from imagesorter.jobs import Stage, StepOff, WorkItem
from imagesorter.paths import IS_WINDOWS

OCR_PX = 2000   # long side; enough for phone photos and screenshots


class OcrUnavailable(StepOff):
    pass


_local = threading.local()


def _windows_engine():
    engine = getattr(_local, "engine", None)
    if engine is None:
        from winrt.windows.media.ocr import OcrEngine

        engine = OcrEngine.try_create_from_user_profile_languages()
        if engine is None:
            raise OcrUnavailable("Windows has no text-recognition language installed (Settings > Time & language).")
        _local.engine = engine
    return engine


def _max_dimension() -> int:
    """Largest picture side Windows OCR accepts (a static property of OcrEngine)."""
    from winrt.windows.media.ocr import OcrEngine

    try:
        return int(OcrEngine.max_image_dimension) or OCR_PX
    except Exception:  # noqa: BLE001 - older projections: use our own limit
        return OCR_PX


def _wait(op):
    """Block until a WinRT async operation finishes (worker threads only)."""
    if hasattr(op, "get"):
        return op.get()

    async def wait():
        return await op

    return asyncio.run(wait())


def windows_ocr(img: Image.Image) -> str:
    from winrt.windows.graphics.imaging import BitmapAlphaMode, BitmapPixelFormat, SoftwareBitmap
    from winrt.windows.storage.streams import DataWriter

    engine = _windows_engine()
    limit = min(_max_dimension(), OCR_PX)
    if max(img.size) > limit:
        img = img.copy()
        img.thumbnail((limit, limit), Image.Resampling.BILINEAR)
    writer = DataWriter()
    writer.write_bytes(img.convert("RGBA").tobytes("raw", "BGRA"))
    bitmap = SoftwareBitmap.create_copy_from_buffer(
        writer.detach_buffer(), BitmapPixelFormat.BGRA8, img.width, img.height, BitmapAlphaMode.PREMULTIPLIED,
    )
    result = _wait(engine.recognize_async(bitmap))
    return "\n".join(line.text for line in result.lines).strip()


def language() -> str | None:
    """The OCR language Windows will use, e.g. 'Deutsch (Deutschland)'."""
    try:
        return _windows_engine().recognizer_language.display_name
    except Exception:  # noqa: BLE001 - only for display
        return None


# Tests replace this with a fake; on Windows it is the built-in OCR.
recognize: Callable[[Image.Image], str] | None = windows_ocr if IS_WINDOWS else None


def check(conn: sqlite3.Connection) -> None:
    if recognize is None:
        raise OcrUnavailable("Reading text in pictures needs Windows 10 or 11.")
    if recognize is windows_ocr:
        try:
            _windows_engine()
        except ImportError as e:
            raise OcrUnavailable(f"Windows text recognition is not available: {e}") from e


def run(conn: sqlite3.Connection, items: list[WorkItem]) -> dict[str, str | None]:
    exiftool = tools.find_exiftool(get_setting(conn, "exiftool"))
    ocr = recognize
    assert ocr is not None

    def one(item: WorkItem):
        try:
            return item.content_id, ocr(open_photo(item.path, OCR_PX, exiftool)), None
        except Exception as e:  # noqa: BLE001 - recorded per file
            return item.content_id, None, f"{type(e).__name__}: {e}"

    workers = max(1, min(4, (os.cpu_count() or 4) // 2))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        found = list(pool.map(one, items))
    with transaction(conn):
        for cid, text, error in found:
            if error is None:
                conn.execute("DELETE FROM media_text WHERE content_id=?", (cid,))
                if text:
                    conn.execute("INSERT INTO media_text(content_id, text) VALUES (?, ?)", (cid, text[:20000]))
    return {cid: error for cid, _, error in found}


STAGE = Stage(
    name="text",
    version=1,
    run=run,
    kinds=("photo",),
    batch_size=32,
    lane="cpu",
    title="Reading text in pictures",
    check=check,
)
