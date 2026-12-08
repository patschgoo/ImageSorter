"""Best shots: how good each photo is, worked out from the photo itself.

The "quality" step looks at every photo once (at about 1024 pixels) and keeps a few numbers:

- **Sharp**: how much fine detail the sharpest parts have (the variance of the Laplacian in the
  best tiles of a 6 x 6 grid), so a portrait with a soft background still counts as sharp.
- **Light**: how bright it is, and how much is burnt out white or lost in black.
- **Faces** (only when People is on, with its face model): for each face, whether it is in focus,
  whether it looks at the camera (the nose between the eyes), whether the eyes look open (a dark
  iris and pupil under the eyebrows rather than only a lid line) and whether the face is cut off by
  the edge.

From these a score of 0 to 100 is made (score()). Eyes open is the least sure of these, so it
counts most when photos of one burst are compared, where the same faces are in the same light.

The best shot of a burst is the one with the highest score; the user can pick another one by hand
or say a photo is not a best shot (table best_hand), which always wins.
"""

from __future__ import annotations

import logging
import math
import os
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from typing import ClassVar

import numpy as np
from PIL import Image

from imagesorter import tools
from imagesorter.db import data_dir_of, get_setting, now, setting_bool, transaction
from imagesorter.imaging import open_photo
from imagesorter.jobs import Stage, WorkItem

log = logging.getLogger(__name__)

PX = 1024               # photos are looked at this big (longest side)
GRID = 6                # sharpness is measured per tile of a GRID x GRID grid
SHARP_TILES = 3         # ... and the best tiles count (the subject, not the background)
MIN_FACE_PX = 40        # smaller faces are not judged
MAX_FACES = 12
EYE_W, EYE_H = 24, 16   # eye patch in the 112 x 112 straightened face


# -- measuring ----------------------------------------------------------------------------------

def _laplacian(g: np.ndarray) -> np.ndarray:
    return 4 * g[1:-1, 1:-1] - g[:-2, 1:-1] - g[2:, 1:-1] - g[1:-1, :-2] - g[1:-1, 2:]


def sharpness(grey: np.ndarray) -> float:
    """Detail in the sharpest tiles: mean Laplacian variance of the best SHARP_TILES of GRID x GRID."""
    lap = _laplacian(grey)
    h, w = lap.shape
    if h < GRID * 4 or w < GRID * 4:
        return float(lap.var()) if lap.size else 0.0
    vs = sorted((float(lap[i * h // GRID:(i + 1) * h // GRID, j * w // GRID:(j + 1) * w // GRID].var())
                 for i in range(GRID) for j in range(GRID)), reverse=True)
    return float(np.mean(vs[:SHARP_TILES]))


def light(grey: np.ndarray) -> tuple[float, float, float, float]:
    """(mean brightness 0-255, share burnt out, share lost in black, contrast as the spread)."""
    return (float(grey.mean()), float((grey >= 250).mean()), float((grey <= 5).mean()), float(grey.std()))


def _eyes_open(face: np.ndarray) -> float:
    """0 (closed) to 1 (open) for a straightened 112 x 112 grey face (SFace layout).

    An open eye has a dark iris and pupil several pixels high; a closed one shows skin with a
    thin dark lid line. Measured as how many rows of each eye patch hold clearly dark pixels,
    compared with the cheeks of the same face (so skin tone and light cancel out).
    """
    from imagesorter.ai.faces import TEMPLATE

    cheeks = np.concatenate([face[74:86, 30:42].ravel(), face[74:86, 70:82].ravel()])
    skin = float(np.median(cheeks))
    if skin < 25:
        return 0.5                      # too dark to tell
    rows = []
    for ex, ey in TEMPLATE[:2]:
        x0, y0 = int(ex - EYE_W / 2 + 0.5), int(ey - EYE_H / 2 + 0.5)
        patch = face[max(0, y0):y0 + EYE_H, max(0, x0):x0 + EYE_W]
        if patch.size == 0:
            continue
        dark = patch < skin * 0.62
        rows.append(int((dark.sum(axis=1) >= 3).sum()))
    if not rows:
        return 0.5
    return float(min(1.0, max(0.0, (max(rows) - 2.0) / 4.0)))


def faces_of(model, img: Image.Image) -> list[dict]:
    """Each face big enough to judge: sharp, eyes (0-1), frontal (0-1), cut (touches the edge)."""
    from imagesorter.ai import faces as ai_faces

    out = []
    W, H = img.size
    for f in model.detect(img)[:MAX_FACES]:
        if f.size < MIN_FACE_PX:
            continue
        aligned = np.asarray(ai_faces.align(img, f.points).convert("L"), dtype=np.float32)
        re, le, nose = f.points[0], f.points[1], f.points[2]
        d = float(np.hypot(*(le - re))) or 1.0
        yaw = abs(float(nose[0] - (re[0] + le[0]) / 2)) / d
        x, y, w, h = f.box
        m = 0.01 * max(W, H)
        out.append({
            "sharp": float(_laplacian(aligned[20:100, 16:96]).var()),
            "eyes": _eyes_open(aligned),
            "frontal": float(max(0.0, min(1.0, 1.0 - yaw * 2.5))),
            "cut": int(x <= m or y <= m or x + w >= W - m or y + h >= H - m),
            "size": float(f.size / max(W, H)),
        })
    return out


def measure(img: Image.Image, model=None) -> dict:
    img = img.convert("RGB")
    if max(img.size) > PX:
        img = img.copy()
        img.thumbnail((PX, PX), Image.Resampling.BILINEAR)
    grey = np.asarray(img.convert("L"), dtype=np.float32)
    bright, hi, lo, contrast = light(grey)
    # Detail is measured on the picture stretched to its own range (at most 6x), so a dark or misty
    # photo is not called blurred for being dark: that is what Light is for.
    lo_p, hi_p = np.percentile(grey, (1, 99))
    stretched = (grey - lo_p) * (255.0 / max(float(hi_p - lo_p), 40.0))
    out = {"sharp": sharpness(stretched), "bright": bright, "clip_hi": hi, "clip_lo": lo, "contrast": contrast,
           "faces": None}
    if model is not None:
        out["faces"] = faces_of(model, img)
    return out


# -- scoring ------------------------------------------------------------------------------------

def _clamp(v: float) -> float:
    return max(0.0, min(1.0, v))


def sharp_part(sharp: float | None) -> float:
    """0-1 from the Laplacian variance: about 20 is blurred, 400 and more is crisp (at PX pixels)."""
    return _clamp((math.log10(max(sharp or 0.0, 1.0)) - 1.3) / 1.3)


def face_sharp_part(sharp: float | None) -> float:
    return _clamp((math.log10(max(sharp or 0.0, 1.0)) - 1.0) / 1.2)


def light_part(bright: float | None, hi: float | None, lo: float | None, contrast: float | None) -> float:
    if bright is None:
        return 0.5
    v = 1.0 - _clamp((abs(bright - 118.0) - 35.0) / 90.0)
    v -= _clamp(((hi or 0.0) - 0.05) * 2.5)
    v -= _clamp(((lo or 0.0) - 0.08) * 3)
    v -= _clamp((22.0 - (contrast or 0.0)) / 30.0)     # flat and grey: fog, a covered lens
    return _clamp(v)


class QRow:
    """A row that has the quality columns under q_sharp, q_bright and q_score (joined with media_hash)."""

    ALIAS: ClassVar[dict[str, str]] = {"sharp": "q_sharp", "bright": "q_bright", "score": "q_score"}

    def __init__(self, row) -> None:
        self.row = row

    def __getitem__(self, key: str):
        return self.row[self.ALIAS.get(key, key)]


def parts(r) -> dict:
    """The parts of the score (each 0-1, faces ones None without faces) for a media_quality row."""
    faces = (r["faces"] or 0) > 0
    return {
        "sharp": face_sharp_part(r["face_sharp"]) if faces and r["face_sharp"] is not None else sharp_part(r["sharp"]),
        "light": light_part(r["bright"], r["clip_hi"], r["clip_lo"], r["contrast"]),
        "eyes": r["eyes"] if faces else None,
        "frontal": r["frontal"] if faces else None,
        "framing": (0.0 if r["cut"] else 1.0) if faces else None,
    }


def score(r) -> int:
    p = parts(r)
    if p["eyes"] is None:
        v = 0.6 * p["sharp"] + 0.4 * p["light"]
    else:
        v = 0.40 * p["sharp"] + 0.25 * p["light"] + 0.15 * p["eyes"] + 0.12 * p["frontal"] + 0.08 * p["framing"]
    return round(100 * v)


def weak_point(r) -> str | None:
    """What holds a photo back most, in a few English words, or None when nothing clearly does."""
    p = parts(r)
    if p["eyes"] is not None and p["eyes"] < 0.35:
        return "Eyes closed"
    if p["sharp"] < 0.35:
        return "Blurred"
    if (r["bright"] or 0) < 60 and p["light"] < 0.6:
        return "Too dark"
    if p["light"] < 0.5:
        return "Too bright" if (r["bright"] or 0) > 150 or (r["clip_hi"] or 0) > 0.1 else "Poor light"
    if p["frontal"] is not None and p["frontal"] < 0.3:
        return "Turned away"
    if p["framing"] == 0.0:
        return "Face cut off"
    return None


def burst_key(r) -> float:
    """For comparing photos of one burst: eyes and faces count more (same people, same light)."""
    p = parts(r)
    # Sharpness without the top cut off: in a burst, the sharper of two crisp photos still wins.
    faces = p["eyes"] is not None and r["face_sharp"] is not None
    raw = math.log10(max((r["face_sharp"] if faces else r["sharp"]) or 0.0, 1.0))
    p["sharp"] = min(2.0, max(0.0, (raw - (1.0 if faces else 1.3)) / (1.2 if faces else 1.3)))
    if p["eyes"] is None:
        return 0.65 * p["sharp"] + 0.35 * p["light"]
    return 0.35 * p["sharp"] + 0.15 * p["light"] + 0.30 * p["eyes"] + 0.12 * p["frontal"] + 0.08 * p["framing"]


# -- the step -----------------------------------------------------------------------------------

def _face_model(conn: sqlite3.Connection):
    """The face model when People is on and its model is there, else None (faces are left out)."""
    from imagesorter.ai import faces as ai_faces
    from imagesorter.ai import models as ai_models

    if not setting_bool(conn, "faces", False):
        return None
    data_dir = data_dir_of(conn)
    if not ai_models.is_ready(data_dir, ai_faces.FACES):
        return None
    return ai_faces.get_model(ai_models.model_dir(data_dir, ai_faces.FACES))


def _row(cid: str, m: dict) -> tuple:
    fs = m["faces"]
    if fs:
        big = sorted(fs, key=lambda f: -f["size"])
        main = [f for f in big if f["size"] >= big[0]["size"] * 0.4] or big[:1]
        face_sharp = float(np.median([f["sharp"] for f in main]))
        eyes = float(min(f["eyes"] for f in main))
        frontal = float(np.mean([f["frontal"] for f in main]))
        cut = int(any(f["cut"] for f in main))
    else:
        face_sharp = eyes = frontal = None
        cut = 0
    r = {"sharp": m["sharp"], "bright": m["bright"], "clip_hi": m["clip_hi"], "clip_lo": m["clip_lo"],
         "contrast": m["contrast"], "faces": len(fs or []), "face_sharp": face_sharp, "eyes": eyes,
         "frontal": frontal, "cut": cut}
    return (cid, m["sharp"], m["bright"], m["clip_hi"], m["clip_lo"], m["contrast"], len(fs or []), face_sharp,
            eyes, frontal, cut, 1 if fs is not None else 0, score(r))


def run(conn: sqlite3.Connection, items: list[WorkItem]) -> dict[str, str | None]:
    model = _face_model(conn)
    exiftool = tools.find_exiftool(get_setting(conn, "exiftool"))

    def one(item: WorkItem):
        try:
            return item.content_id, measure(open_photo(item.path, PX, exiftool), model), None
        except Exception as e:  # noqa: BLE001 - recorded per file
            return item.content_id, None, f"{type(e).__name__}: {e}"

    with ThreadPoolExecutor(max_workers=max(1, min(4, (os.cpu_count() or 4) // 3))) as pool:
        results = list(pool.map(one, items))
    with transaction(conn):
        conn.executemany(
            "INSERT OR REPLACE INTO media_quality(content_id, sharp, bright, clip_hi, clip_lo, contrast, faces,"
            " face_sharp, eyes, frontal, cut, faces_checked, score) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            [_row(cid, m) for cid, m, err in results if err is None])
    return {cid: err for cid, _, err in results}


def after(conn: sqlite3.Connection) -> None:
    """People turned on later: look at the photos again that were scored without faces."""
    if _face_model_ready(conn):
        with transaction(conn):
            conn.execute(
                "UPDATE stage_state SET status='pending', attempts=0, error=NULL, lease_until=NULL, updated_at=?"
                " WHERE stage='quality' AND status='done'"
                " AND content_id IN (SELECT content_id FROM media_quality WHERE faces_checked=0)", (now(),))


def _face_model_ready(conn: sqlite3.Connection) -> bool:
    from imagesorter.ai import faces as ai_faces
    from imagesorter.ai import models as ai_models

    return setting_bool(conn, "faces", False) and ai_models.is_ready(data_dir_of(conn), ai_faces.FACES)


STAGE = Stage(
    name="quality",
    version=1,
    run=run,
    requires=("metadata",),
    kinds=("photo",),
    batch_size=32,
    lane="cpu",
    title="Finding the best shots",
    after=after,
    after_title="",
)


# -- reading ------------------------------------------------------------------------------------

COLUMNS = "q.sharp, q.bright, q.clip_hi, q.clip_lo, q.contrast, q.faces, q.face_sharp, q.eyes, q.frontal, q.cut, q.score"


def hand(conn: sqlite3.Connection) -> dict[str, int]:
    """Best shots set by hand: content_id -> 1 (the best of its burst) or -1 (not a best shot)."""
    return {r[0]: r[1] for r in conn.execute("SELECT content_id, pick FROM best_hand")}


def set_hand(conn: sqlite3.Connection, cid: str, pick: int, others: list[str] | None = None) -> None:
    """pick 1: the best of its burst (the burst's other photos lose a hand-set 1), -1: not a best
    shot, 0: back to the score."""
    with transaction(conn):
        if others:
            conn.executemany("DELETE FROM best_hand WHERE content_id=? AND pick=1", [(c,) for c in others if c != cid])
        if pick in (1, -1):
            conn.execute("INSERT OR REPLACE INTO best_hand(content_id, pick, set_at) VALUES (?,?,?)", (cid, pick, now()))
        else:
            conn.execute("DELETE FROM best_hand WHERE content_id=?", (cid,))


def info(conn: sqlite3.Connection, cid: str) -> dict | None:
    """Score and its parts for the photo view's Info, or None when the photo is not scored yet."""
    r = conn.execute(f"SELECT {COLUMNS} FROM media_quality q WHERE q.content_id=?", (cid,)).fetchone()
    if r is None:
        return None
    p = parts(r)
    h = conn.execute("SELECT pick FROM best_hand WHERE content_id=?", (cid,)).fetchone()
    return {"score": r["score"], "faces": r["faces"],
            "parts": {k: (None if v is None else round(v, 2)) for k, v in p.items()},
            "hand": h[0] if h else 0}
