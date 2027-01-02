"""Stage 'visual': vectors for smart search ("dog in the snow").

Photos use their preview (already upright and small, so nothing is decoded
twice). Videos get one vector every few seconds, so a search can jump to the
right moment; frames that look the same as the one before are dropped.
Vectors are stored per model, so switching models keeps the old ones until
the new ones are ready.
"""

from __future__ import annotations

import logging
import os
import sqlite3
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image

from imagesorter import clock, tools
from imagesorter.ai import models as ai_models
from imagesorter.ai.runtime import Embedder, get_embedder, prepare, prepare_raw
from imagesorter.db import data_dir_of, get_setting, setting_bool, transaction
from imagesorter.imaging import open_photo, video_frames
from imagesorter.jobs import Stage, StepOff, WorkItem, check_stop
from imagesorter.stages.thumbs import thumb_path

log = logging.getLogger(__name__)

SAME_SCENE = 0.95   # consecutive video frames more similar than this are dropped
FRAME_GAP = 2.0     # seconds between video frames (longer videos get a wider gap)


class ModelNotReady(StepOff):
    pass


def active_model(conn: sqlite3.Connection) -> ai_models.ModelSpec:
    """The chosen search model; if it does not load, the Standard one when that is downloaded."""
    chosen = ai_models.MODELS.get(get_setting(conn, "search_model") or "", ai_models.STANDARD)
    return ai_models.usable(data_dir_of(conn), chosen, (ai_models.STANDARD,))


def embedder_for(conn: sqlite3.Connection) -> Embedder:
    spec = active_model(conn)
    data_dir = data_dir_of(conn)
    if not ai_models.is_ready(data_dir, spec):
        raise ModelNotReady("Smart search is off: its model is not downloaded yet (Settings).")
    why = ai_models.broken_note(spec)
    if why:
        raise ModelNotReady(why)
    return get_embedder(data_dir, spec, gpu=setting_bool(conn, "search_gpu", True))


def check(conn: sqlite3.Connection) -> None:
    embedder_for(conn)


def to_blob(vec: np.ndarray) -> bytes:
    return vec.astype(np.float16).tobytes()


def from_blob(blob: bytes) -> np.ndarray:
    return np.frombuffer(blob, dtype=np.float16)


def _photo_array(item: WorkItem, data_dir: Path, size: int, exiftool: str | None) -> np.ndarray:
    thumb = thumb_path(data_dir, item.content_id)
    if thumb.is_file():
        with Image.open(thumb) as img:
            return prepare(img, size)
    return prepare(open_photo(item.path, size * 2, exiftool), size)


def _drop_repeats(times: list[float], vecs: np.ndarray) -> list[int]:
    keep = [0]
    for i in range(1, len(times)):
        if float(vecs[i] @ vecs[keep[-1]]) < SAME_SCENE:
            keep.append(i)
    return keep


def _bounded_map(pool: ThreadPoolExecutor, fn, items: list, ahead: int):
    """Like pool.map, in order, but with at most `ahead` items loaded and waiting: pool.map would
    decode every video of the batch at once, and long videos take a lot of memory as pixels."""
    pending: deque = deque()
    it = iter(items)
    for x in it:
        pending.append(pool.submit(fn, x))
        if len(pending) >= ahead:
            break
    while pending:
        done = pending.popleft().result()
        nxt = next(it, None)
        if nxt is not None:
            pending.append(pool.submit(fn, nxt))
        yield done


def run(conn: sqlite3.Connection, items: list[WorkItem]) -> dict[str, str | None]:
    emb = embedder_for(conn)
    spec = emb.spec
    data_dir = data_dir_of(conn)
    ffmpeg = tools.find_ffmpeg(get_setting(conn, "ffmpeg"))
    exiftool = tools.find_exiftool(get_setting(conn, "exiftool"))
    results: dict[str, str | None] = {}
    rows: dict[str, list[tuple[float, bytes]]] = {}

    have = {
        r[0] for r in conn.execute(
            f"SELECT DISTINCT content_id FROM vectors WHERE model=? AND content_id IN ({','.join('?' * len(items))})",
            [spec.id, *(i.content_id for i in items)],
        )
    }
    todo = [i for i in items if i.content_id not in have]
    results.update({i.content_id: None for i in items if i.content_id in have})  # e.g. after switching back
    durations = {
        r[0]: r[1] for r in conn.execute(
            f"SELECT content_id, duration_s FROM media WHERE content_id IN ({','.join('?' * len(todo))})",
            [i.content_id for i in todo],
        )
    } if todo else {}

    def load(item: WorkItem):
        try:
            if item.kind == "video":
                frames = video_frames(item.path, ffmpeg, spec.image_size, durations.get(item.content_id), FRAME_GAP)
                return item, [t for t, _ in frames], [prepare_raw(px, spec.image_size) for _, px in frames]
            return item, [-1.0], [_photo_array(item, data_dir, spec.image_size, exiftool)]
        except Exception as e:  # noqa: BLE001 - recorded per file
            return item, f"{type(e).__name__}: {e}", None

    # Decode on the CPU in parallel while the model runs on the batches already loaded.
    workers = max(2, min(6, (os.cpu_count() or 4) - 2))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        pending_items, pending_times, pending_arrays = [], [], []

        def flush() -> None:
            if not pending_arrays:
                return
            flat = [a for arrs in pending_arrays for a in arrs]
            vecs = emb.embed_arrays(flat)
            k = 0
            for item, times, arrs in zip(pending_items, pending_times, pending_arrays, strict=True):
                v = vecs[k:k + len(arrs)]
                k += len(arrs)
                keep = _drop_repeats(times, v) if item.kind == "video" else [0]
                rows[item.content_id] = [(times[i], to_blob(v[i])) for i in keep]
                results[item.content_id] = None
            pending_items.clear()
            pending_times.clear()
            pending_arrays.clear()

        for item, times, arrays in _bounded_map(pool, load, todo, workers + 1):
            check_stop()
            if arrays is None:
                results[item.content_id] = times
                continue
            pending_items.append(item)
            pending_times.append(times)
            pending_arrays.append(arrays)
            if sum(len(a) for a in pending_arrays) >= emb.batch_size * 2:
                flush()
        flush()

    with transaction(conn):
        for cid, vecs in rows.items():
            conn.execute("DELETE FROM vectors WHERE content_id=? AND model=?", (cid, spec.id))
            conn.executemany(
                "INSERT INTO vectors(content_id, model, t, vec) VALUES (?,?,?,?)",
                [(cid, spec.id, t, blob) for t, blob in vecs],
            )
    return results


def requeue(conn: sqlite3.Connection) -> int:
    """After switching models: look at every item again (ones already done for that model finish at once)."""
    with transaction(conn):
        return conn.execute(
            "UPDATE stage_state SET status='pending', attempts=0, error=NULL, lease_until=NULL WHERE stage='visual'"
        ).rowcount


def _after(conn: sqlite3.Connection) -> None:
    from imagesorter import edits, kinds

    edits.update(conn)      # crops of a photo, trimmed and re-encoded videos: from the vectors
    kinds.update(conn)
    clock.work_out(conn)


STAGE = Stage(
    name="visual",
    version=1,
    run=run,
    requires=("thumbs",),
    batch_size=64,
    lane="gpu",
    title="Making pictures searchable",
    check=check,
    after=lambda conn: _after(conn),    # kinds from the picture; camera clocks are checked with the vectors
    after_title="Checking camera clocks against the phone",
)
