"""Stage 'faces': find faces in photos and videos, for People.

Off until the user turns it on (Settings or the People screen), which also
downloads the two small face models (38 MB). Photos are looked at in good
resolution, so faces in group photos are found too; videos at a few moments.
A small square picture of each face is kept for the People screen.
After the step, faces are grouped into people (imagesorter.people).
"""

from __future__ import annotations

import logging
import os
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from imagesorter import people, tools
from imagesorter.ai import faces as ai_faces
from imagesorter.ai import models as ai_models
from imagesorter.db import data_dir_of, get_setting, now, setting_bool, transaction
from imagesorter.imaging import open_photo, save_webp, video_frame
from imagesorter.jobs import Stage, StepOff, WorkItem, check_stop

log = logging.getLogger(__name__)

PHOTO_PX = 1600         # faces are found and read at this size
VIDEO_PX = 1280
VIDEO_MOMENTS = 6       # moments looked at per video (more for long ones, see _moments)
MAX_FACES = 40          # per picture
SAME_FACE = 0.6         # the same face in two moments of one video is kept once


class FacesOff(StepOff):
    pass


def enabled(conn: sqlite3.Connection) -> bool:
    return setting_bool(conn, "faces", False)


def model_folder(conn: sqlite3.Connection) -> Path:
    return ai_models.model_dir(data_dir_of(conn), ai_faces.FACES)


def check(conn: sqlite3.Connection) -> None:
    if not enabled(conn):
        raise FacesOff("Finding people is off (Settings).")
    if not ai_models.is_ready(data_dir_of(conn), ai_faces.FACES):
        raise FacesOff("Finding people needs its models; they are not downloaded yet (People).")
    why = ai_models.broken_note(ai_faces.FACES)
    if why:
        raise FacesOff(why)


def face_path(data_dir: Path, face_id: int) -> Path:
    return data_dir / "faces" / f"{face_id // 1000:04d}" / f"{face_id}.webp"


def _moments(duration: float | None) -> list[float]:
    if not duration or duration <= 0:
        return [1.0]
    n = int(min(24, max(VIDEO_MOMENTS, duration // 20)))
    return [round(duration * (i + 0.5) / n, 1) for i in range(n)]


def find(model: ai_faces.FaceModel, img) -> list[tuple[ai_faces.Face, np.ndarray]]:
    small = [f for f in model.detect(img) if f.size >= ai_faces.MIN_FACE_PX][:MAX_FACES]
    vecs = model.vectors(img, small)
    return list(zip(small, vecs, strict=True))


def run(conn: sqlite3.Connection, items: list[WorkItem]) -> dict[str, str | None]:
    check(conn)
    data_dir = data_dir_of(conn)
    model = ai_faces.get_model(model_folder(conn))
    ffmpeg = tools.find_ffmpeg(get_setting(conn, "ffmpeg"))
    exiftool = tools.find_exiftool(get_setting(conn, "exiftool"))
    durations = {
        r[0]: r[1] for r in conn.execute(
            f"SELECT content_id, duration_s FROM media WHERE content_id IN ({','.join('?' * len(items))})",
            [i.content_id for i in items],
        )
    }

    def one(item: WorkItem):
        try:
            found = []   # (t, img size, face, vec, crop)
            if item.kind == "video":
                kept: list[np.ndarray] = []
                for t in _moments(durations.get(item.content_id)):
                    img = video_frame(item.path, ffmpeg, durations.get(item.content_id), VIDEO_PX, at=t)
                    for f, v in find(model, img):
                        if any(float(v @ k) >= SAME_FACE for k in kept):
                            continue
                        kept.append(v)
                        found.append((t, img.size, f, v, ai_faces.crop(img, f.box)))
            else:
                img = open_photo(item.path, PHOTO_PX, exiftool)
                if max(img.size) > PHOTO_PX:
                    img.thumbnail((PHOTO_PX, PHOTO_PX))
                found = [(-1.0, img.size, f, v, ai_faces.crop(img, f.box)) for f, v in find(model, img)]
            return item.content_id, found, None
        except Exception as e:  # noqa: BLE001 - recorded per file
            return item.content_id, None, f"{type(e).__name__}: {e}"

    workers = max(1, min(4, (os.cpu_count() or 4) // 3))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(one, item) for item in items]
        results = []
        try:
            for f in futures:
                check_stop()
                results.append(f.result())
        except BaseException:          # paused or closing: do not work through the rest first
            pool.shutdown(wait=False, cancel_futures=True)
            raise

    crops = []
    with transaction(conn):
        t0 = now()
        for cid, found, error in results:
            if error is not None:
                continue
            # Looked at again (a newer version of this step): keep who the faces were.
            old = conn.execute("SELECT * FROM faces WHERE content_id=?", (cid,)).fetchall()
            conn.execute("DELETE FROM faces WHERE content_id=?", (cid,))
            for t, (W, H), f, v, img in found:
                x, y, w, h = f.box[0] / W, f.box[1] / H, f.box[2] / W, f.box[3] / H
                person, locked = _carry_over(old, t, (x, y, w, h))
                fid = conn.execute(
                    "INSERT INTO faces(content_id, t, x, y, w, h, score, vec, person_id, locked, created_at)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (cid, t, x, y, w, h, f.score, v.astype(np.float16).tobytes(), person, locked, t0),
                ).lastrowid
                crops.append((fid, img))
        people.mark_dirty(conn)
    for fid, img in crops:
        try:
            save_webp(img, face_path(data_dir, fid), 160, quality=82)
        except OSError as e:
            log.warning("could not save face picture %s: %s", fid, e)
    return {cid: error for cid, _, error in results}


def _carry_over(old, t: float, box) -> tuple[int | None, int]:
    best, best_iou = None, 0.5
    for r in old:
        if abs(r["t"] - t) > 0.05 or not r["person_id"]:
            continue
        ix = max(0.0, min(box[0] + box[2], r["x"] + r["w"]) - max(box[0], r["x"]))
        iy = max(0.0, min(box[1] + box[3], r["y"] + r["h"]) - max(box[1], r["y"]))
        inter = ix * iy
        iou = inter / (box[2] * box[3] + r["w"] * r["h"] - inter + 1e-12)
        if iou >= best_iou:
            best, best_iou = r, iou
    return (best["person_id"], best["locked"]) if best else (None, 0)


def after(conn: sqlite3.Connection) -> None:
    if enabled(conn):
        from imagesorter import backup

        backup.apply_pending(conn)     # faces of a restored backup that were not found before
        people.group(conn)


STAGE = Stage(
    name="faces",
    version=1,
    run=run,
    requires=("metadata",),
    batch_size=32,
    lane="cpu",
    title="Finding faces",
    check=check,
    after=after,
    after_title="Grouping faces into people",
)
