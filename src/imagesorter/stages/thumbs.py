"""Stage 'thumbs': a small WebP preview for every photo and video.

Previews live next to the index (thumbs/ab/abcdef….webp), so the library
stays browsable when a USB drive is unplugged.
"""

from __future__ import annotations

import os
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from imagesorter import tools
from imagesorter.db import data_dir_of, get_setting
from imagesorter.imaging import open_photo, save_webp, video_frame
from imagesorter.jobs import Stage, WorkItem

THUMB_PX = 400


def thumb_path(data_dir: Path, content_id: str) -> Path:
    hexid = content_id.split(":", 1)[-1]
    return data_dir / "thumbs" / hexid[:2] / f"{hexid}.webp"


def make_thumb(item: WorkItem, dest: Path, duration: float | None, ffmpeg: str | None, exiftool: str | None) -> None:
    if item.kind == "video":
        img = video_frame(item.path, ffmpeg, duration, THUMB_PX * 2)
    else:
        img = open_photo(item.path, THUMB_PX * 2, exiftool)
    save_webp(img, dest, THUMB_PX)


def run(conn: sqlite3.Connection, items: list[WorkItem]) -> dict[str, str | None]:
    data_dir = data_dir_of(conn)
    ffmpeg = tools.find_ffmpeg(get_setting(conn, "ffmpeg"))
    exiftool = tools.find_exiftool(get_setting(conn, "exiftool"))
    durations = {
        r["content_id"]: r["duration_s"]
        for r in conn.execute(
            f"SELECT content_id, duration_s FROM media WHERE content_id IN ({','.join('?' * len(items))})",
            [i.content_id for i in items],
        )
    }

    def one(item: WorkItem) -> str | None:
        try:
            make_thumb(item, thumb_path(data_dir, item.content_id), durations.get(item.content_id), ffmpeg, exiftool)
            return None
        except Exception as e:  # noqa: BLE001 - recorded per file, never stops the batch
            return f"{type(e).__name__}: {e}"

    workers = max(2, min(8, (os.cpu_count() or 4) - 2))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return dict(zip([i.content_id for i in items], pool.map(one, items), strict=True))


STAGE = Stage(
    name="thumbs",
    version=1,
    run=run,
    batch_size=64,
    lane="cpu",
    title="Making previews",
)
