"""Stage 'frames' (optional, off at first): keep a few full-size frames of every video on this PC.

Claude's get_picture normally takes a frame from the video file itself. When the file is on a
USB drive that is not connected, all it had was the small preview. With this on, frames spread
over each video are kept next to the index (kept_frames/ab/abcdef…/0012500.webp, the name is the
time in milliseconds), so Claude, and the viewer, can still see the video while the drive is
unplugged. About 0.2 MB per minute of video (frames of 10–50 KB), at most about 1 MB per video.
"""

from __future__ import annotations

import math
import os
import shutil
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from imagesorter import tools
from imagesorter.db import data_dir_of, get_setting, set_setting, setting_bool, transaction
from imagesorter.jobs import Stage, StepOff, WorkItem

FRAME_PX = 1024        # the longest side: as big as the biggest picture Claude can be sent
EVERY_S = 15           # one frame per this many seconds of video …
MAX_FRAMES = 24        # … but no more than this per video
QUALITY = 80
SETTING = "claude_frames"


class FramesOff(StepOff):
    pass


def enabled(conn: sqlite3.Connection) -> bool:
    return setting_bool(conn, SETTING, False)


def set_enabled(conn: sqlite3.Connection, on: bool) -> None:
    with transaction(conn):
        set_setting(conn, SETTING, "yes" if on else "no")


def folder(data_dir: Path, content_id: str) -> Path:
    hexid = content_id.split(":", 1)[-1]
    return Path(data_dir) / "kept_frames" / hexid[:2] / hexid


def times_for(duration: float | None) -> list[float]:
    """Where in a video frames are kept: evenly spread, the middle of each stretch."""
    dur = float(duration or 0)
    if dur <= 0:
        return [0.0]
    n = max(1, min(MAX_FRAMES, math.ceil(dur / EVERY_S)))
    return [round((i + 0.5) * dur / n, 1) for i in range(n)]


def kept(data_dir: Path, content_id: str) -> list[tuple[float, Path]]:
    """The frames kept for a video, as (seconds, file), in time order."""
    d = folder(data_dir, content_id)
    try:
        names = os.listdir(d)
    except OSError:
        return []
    out = []
    for name in names:
        stem, _, ext = name.partition(".")
        if ext == "webp" and stem.isdigit():
            out.append((int(stem) / 1000, d / name))
    return sorted(out)


def nearest(data_dir: Path, content_id: str, at: float | None) -> tuple[float, Path] | None:
    frames = kept(data_dir, content_id)
    if not frames:
        return None
    if at is None:
        return frames[len(frames) // 2]
    return min(frames, key=lambda f: abs(f[0] - at))


def usage(data_dir: Path) -> dict:
    """How many videos have kept frames, and the space they take."""
    root = Path(data_dir) / "kept_frames"
    videos = size = 0
    if root.is_dir():
        for top in os.scandir(root):
            if not top.is_dir():
                continue
            for video in os.scandir(top.path):
                if video.is_dir():
                    videos += 1
                    size += sum(f.stat().st_size for f in os.scandir(video.path) if f.is_file())
    return {"videos": videos, "bytes": size}


def forget(conn: sqlite3.Connection, data_dir: Path) -> None:
    """Delete every kept frame; they are made again only if the switch is (still) on."""
    shutil.rmtree(Path(data_dir) / "kept_frames", ignore_errors=True)
    with transaction(conn):
        conn.execute("UPDATE stage_state SET status='pending', attempts=0, error=NULL, lease_until=NULL"
                     " WHERE stage='frames'")


def keep(item: WorkItem, data_dir: Path, duration: float | None, ffmpeg: str) -> None:
    from imagesorter.stages.understand import grab

    dest = folder(data_dir, item.content_id)
    have = {p.name for _, p in kept(data_dir, item.content_id)}
    wanted = times_for(duration)
    made = 0
    for t in wanted:
        name = f"{int(round(t * 1000)):07d}.webp"
        if name in have:
            made += 1
            continue
        try:
            img = grab(ffmpeg, item.path, t, width=FRAME_PX)
        except RuntimeError:
            continue       # no picture right there (the very end of some phone videos)
        img.thumbnail((FRAME_PX, FRAME_PX))
        dest.mkdir(parents=True, exist_ok=True)     # only now: a video no frame comes from leaves nothing
        tmp = dest / (name + ".part")
        img.save(tmp, "WEBP", quality=QUALITY, method=4)
        os.replace(tmp, dest / name)
        made += 1
    if not made:
        raise RuntimeError("no frame could be read from this video")


def check(conn: sqlite3.Connection) -> None:
    if not enabled(conn):
        raise FramesOff("Keeping video frames is off (Settings, Ask Claude).")
    if not tools.find_ffmpeg(get_setting(conn, "ffmpeg")):
        raise FramesOff("FFmpeg was not found.")


def run(conn: sqlite3.Connection, items: list[WorkItem]) -> dict[str, str | None]:
    data_dir = data_dir_of(conn)
    ffmpeg = tools.find_ffmpeg(get_setting(conn, "ffmpeg"))
    if not ffmpeg:
        return {i.content_id: "FFmpeg was not found" for i in items}
    durations = {
        r["content_id"]: r["duration_s"]
        for r in conn.execute(
            f"SELECT content_id, duration_s FROM media WHERE content_id IN ({','.join('?' * len(items))})",
            [i.content_id for i in items],
        )
    }

    def one(item: WorkItem) -> str | None:
        try:
            keep(item, data_dir, durations.get(item.content_id), ffmpeg)
            return None
        except Exception as e:  # noqa: BLE001 - recorded per file, never stops the batch
            return f"{type(e).__name__}: {e}"

    workers = max(1, min(4, (os.cpu_count() or 4) // 2))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return dict(zip([i.content_id for i in items], pool.map(one, items), strict=True))


STAGE = Stage(
    name="frames",
    version=1,
    run=run,
    requires=("metadata",),
    kinds=("video",),
    batch_size=8,
    lane="cpu",
    title="Keeping video frames",
    check=check,
)
