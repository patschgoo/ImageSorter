"""Clean up: copies, near-duplicates and series of photos, with the best one suggested.

- **Copies**: the same file (byte for byte) in more than one place. ImageSorter indexes it
  once; this lists where its copies are.
- **Look the same**: different files of the same picture (sent through WhatsApp, saved
  again, made smaller). Found with a 64-bit difference hash of the preview (dHash): two
  photos whose hashes differ in at most SIMILAR_BITS bits.
- **Series**: photos the same camera took a few seconds apart that look alike (bursts, the
  same scene shot five times).

The best one of a group is suggested: for copies and look-alikes the biggest picture, in a
series the sharpest and best lit one. Nothing is ever deleted or moved here: the user opens
the folder and decides.

The fingerprints come from the "hashes" step, which reads the previews (not the originals),
so it is fast and also works for drives that are unplugged later.
"""

from __future__ import annotations

import math
import sqlite3
import threading
import time
from collections import defaultdict

import numpy as np
from PIL import Image, ImageFilter

from imagesorter.db import data_dir_of
from imagesorter.jobs import Stage, WorkItem
from imagesorter.library import PRESENT

SIMILAR_BITS = 5       # dHash distance for "the same picture" (recompressed, resized)
SERIES_BITS = 16       # dHash distance for "the same scene" within a series
SERIES_GAP_S = 15      # at most this many seconds between two photos of a series
MAX_GROUP = 60         # bigger groups are flat pictures (black, sky), not duplicates
MIN_SHARP = 2.0        # pictures with less detail than this give meaningless hashes
BANDS = ((0, 11), (11, 22), (22, 33), (33, 44), (44, 54), (54, 64))   # 6 bands: distance <= 5 shares one


# -- fingerprints -----------------------------------------------------------------------------

def dhash(img: Image.Image) -> int:
    """64-bit difference hash: is each pixel brighter than its right neighbour, on a 9x8 picture."""
    small = np.asarray(img.convert("L").resize((9, 8), Image.Resampling.LANCZOS), dtype=np.int16)
    bits = (small[:, 1:] > small[:, :-1]).flatten()
    value = 0
    for b in bits:
        value = (value << 1) | int(b)
    return value


def to_signed(v: int) -> int:
    return v - (1 << 64) if v >= 1 << 63 else v


def to_unsigned(v: int) -> int:
    return v + (1 << 64) if v < 0 else v


def sharpness(img: Image.Image) -> tuple[float, float]:
    """(sharpness, brightness): the spread of the edges of a 256-pixel copy, and its mean grey (0-255)."""
    grey = img.convert("L")
    grey.thumbnail((256, 256))
    edges = np.asarray(grey.filter(ImageFilter.FIND_EDGES), dtype=np.float32)[1:-1, 1:-1]
    return float(edges.var()) if edges.size else 0.0, float(np.asarray(grey, dtype=np.float32).mean())


def fingerprint(path) -> tuple[int, float, float]:
    with Image.open(path) as img:
        img.load()
        sharp, bright = sharpness(img)
        return dhash(img), sharp, bright


def run(conn: sqlite3.Connection, items: list[WorkItem]) -> dict[str, str | None]:
    from imagesorter.stages.thumbs import thumb_path

    data_dir = data_dir_of(conn)
    out: dict[str, str | None] = {}
    rows = []
    for item in items:
        try:
            h, sharp, bright = fingerprint(thumb_path(data_dir, item.content_id))
            rows.append((item.content_id, to_signed(h), sharp, bright))
            out[item.content_id] = None
        except Exception as e:  # noqa: BLE001 - recorded per file
            out[item.content_id] = f"{type(e).__name__}: {e}"
    conn.executemany("INSERT OR REPLACE INTO media_hash(content_id, dhash, sharp, bright) VALUES (?,?,?,?)", rows)
    return out


STAGE = Stage(
    name="hashes",
    version=1,
    run=run,
    requires=("thumbs",),
    kinds=("photo",),
    batch_size=200,
    lane="cpu",
    title="Looking for duplicates",
    after=lambda conn: _kinds_then_places(conn),
    after_title="Telling photos from screenshots",
)


def _kinds_then_places(conn: sqlite3.Connection) -> None:
    from imagesorter import edits, kinds     # a look-alike of a known photo or screenshot gets its kind

    edits.update(conn)                        # edits first: Clean up and kinds use them
    kinds.then_places(conn)


# -- grouping ---------------------------------------------------------------------------------

def _popcount(x: np.ndarray) -> np.ndarray:
    x = x.astype(np.uint64)
    count = np.zeros(x.shape, dtype=np.uint8)
    for _ in range(64):
        count += (x & np.uint64(1)).astype(np.uint8)
        x >>= np.uint64(1)
    return count


def _band(h: np.ndarray, lo: int, hi: int) -> np.ndarray:
    return (h >> np.uint64(64 - hi)) & np.uint64((1 << (hi - lo)) - 1)


def close_pairs(hashes: np.ndarray, bits: int = SIMILAR_BITS) -> list[tuple[int, int]]:
    """Index pairs whose hashes differ in at most `bits` bits (bits <= 5: one of six bands is equal)."""
    assert bits < len(BANDS)
    h = hashes.astype(np.uint64)
    pairs: set[tuple[int, int]] = set()
    for lo, hi in BANDS:
        buckets: dict[int, list[int]] = defaultdict(list)
        for i, key in enumerate(_band(h, lo, hi).tolist()):
            buckets[key].append(i)
        for members in buckets.values():
            if len(members) < 2:
                continue
            idx = np.array(members)
            sub = h[idx]
            for k in range(len(idx) - 1):
                dist = _popcount(sub[k + 1:] ^ sub[k])
                for j in np.nonzero(dist <= bits)[0]:
                    pairs.add((int(idx[k]), int(idx[k + 1 + j])))
    return sorted(pairs)


def _components(n: int, pairs) -> list[list[int]]:
    parent = list(range(n))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for a, b in pairs:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)
    groups: dict[int, list[int]] = defaultdict(list)
    for i in range(n):
        groups[find(i)].append(i)
    return [g for g in groups.values() if len(g) > 1]


def _score(sharp: float | None, bright: float | None) -> float:
    """Higher is better: sharp, and neither too dark nor burnt out."""
    return math.log1p(sharp or 0.0) - abs((bright if bright is not None else 128.0) - 128.0) / 64.0


def best_of(rows, ids):
    """The id of the best photo of a burst: one picked by hand, else the best score of the
    "quality" step (quality.burst_key) when every photo has one, else the sharpest and best lit."""
    from imagesorter import quality

    for r, i in zip(rows, ids, strict=True):
        if r["pick"] == 1:
            return i
    keep = [(r, i) for r, i in zip(rows, ids, strict=True) if r["pick"] != -1] or list(zip(rows, ids, strict=True))
    if all(r["q_score"] is not None for r, _ in keep):
        return max(keep, key=lambda ri: quality.burst_key(quality.QRow(ri[0])))[1]
    return max(keep, key=lambda ri: _score(ri[0]["sharp"], ri[0]["bright"]))[1]


def _hex(cid: str) -> str:
    return cid.split(":", 1)[1]


def copies(conn: sqlite3.Connection) -> list[dict]:
    """Media with more than one file present: where each copy is."""
    rows = conn.execute(
        f"""SELECT m.content_id, m.size, COUNT(*) AS n FROM media m JOIN files f USING (content_id)
            WHERE f.status='present' AND {PRESENT} GROUP BY m.content_id HAVING n > 1
            ORDER BY m.size * (n - 1) DESC"""
    ).fetchall()
    return [{"items": [_hex(r["content_id"])], "best": _hex(r["content_id"]), "copies": r["n"],
             "spare_bytes": (r["size"] or 0) * (r["n"] - 1)} for r in rows]


def find_groups(conn: sqlite3.Connection) -> dict:
    """{"similar": [...], "series": [...]}; each group: {"items": [hex, ...], "best": hex}."""
    rows = conn.execute(
        f"""SELECT m.content_id, m.taken_sort, m.make, m.model, m.width, m.height, m.size, m.time_source,
                   h.dhash, h.sharp, h.bright, q.score AS q_score, q.sharp AS q_sharp, q.bright AS q_bright,
                   q.clip_hi, q.clip_lo, q.contrast, q.faces, q.face_sharp, q.eyes, q.frontal, q.cut, bh.pick
            FROM media m JOIN media_hash h USING (content_id)
            LEFT JOIN media_quality q USING (content_id) LEFT JOIN best_hand bh USING (content_id)
            WHERE m.kind='photo' AND {PRESENT} ORDER BY m.taken_sort, m.content_id"""
    ).fetchall()
    # An original stacked behind its edit is not offered here (the "Edited" tab is for that), and
    # two items of one stack (an original and its edit, two edits of one photo) are never paired.
    from imagesorter import edits

    stack: dict[str, int] = {}
    behind: set[str] = set()
    for k, st in enumerate(edits.stacks(conn)):
        for c in st["edits"] + st["middle"] + st["originals"]:
            stack[c] = k
        behind.update(st["middle"] + st["originals"])
    usable = [r for r in rows if (r["sharp"] or 0) >= MIN_SHARP and r["content_id"] not in behind]
    n = len(usable)
    hashes = np.array([to_unsigned(r["dhash"]) for r in usable], dtype=np.uint64) if n else np.zeros(0, np.uint64)

    # Series: neighbours in time from the same camera, a few seconds apart, that look alike.
    series_pairs = []
    for i in range(n - 1):
        a, b = usable[i], usable[i + 1]
        if not (a["make"] or a["model"]) or (a["make"], a["model"]) != (b["make"], b["model"]):
            continue
        if a["time_source"] in (None, "mtime") or b["time_source"] in (None, "mtime"):
            continue
        gap = _seconds_between(a["taken_sort"], b["taken_sort"])
        if gap is None or gap > SERIES_GAP_S:
            continue
        if _same_stack(stack, a["content_id"], b["content_id"]):
            continue
        if bin(int(hashes[i]) ^ int(hashes[i + 1])).count("1") <= SERIES_BITS:
            series_pairs.append((i, i + 1))
    series = [g for g in _components(n, series_pairs) if len(g) <= MAX_GROUP]
    in_series = {i: k for k, g in enumerate(series) for i in g}

    # Look the same: close hashes, except two photos of the same series.
    similar_pairs = [(a, b) for a, b in close_pairs(hashes) if in_series.get(a, -1) != in_series.get(b, -2)
                     and not _same_stack(stack, usable[a]["content_id"], usable[b]["content_id"])]
    similar = [g for g in _components(n, similar_pairs) if len(g) <= MAX_GROUP]

    def biggest(g: list[int]) -> int:
        return max(g, key=lambda i: ((usable[i]["width"] or 0) * (usable[i]["height"] or 0), usable[i]["size"] or 0))

    def best_shot(g: list[int]) -> int:
        return best_of([usable[i] for i in g], g)

    def out(g: list[int], best: int) -> dict:
        return {"items": [_hex(usable[i]["content_id"]) for i in g], "best": _hex(usable[best]["content_id"]),
                "taken": usable[g[0]]["taken_sort"]}

    similar_out = sorted([*(out(g, biggest(g)) for g in similar), *_video_twins(conn, behind)],
                         key=lambda x: x["taken"] or "", reverse=True)
    series_out = sorted((out(g, best_shot(g)) for g in series), key=lambda x: x["taken"] or "", reverse=True)
    return {"similar": similar_out, "series": series_out, "hashed": len(rows)}


def _same_stack(stack: dict[str, int], a: str, b: str) -> bool:
    return a in stack and stack.get(a) == stack.get(b)


def _video_twins(conn: sqlite3.Connection, behind: set[str]) -> list[dict]:
    """The same video more than once, re-encoded (edits.py): the biggest one is suggested."""
    rows = conn.execute(
        f"""SELECT t.a, t.b FROM video_twins t
            WHERE EXISTS (SELECT 1 FROM media m WHERE m.content_id=t.a AND {PRESENT})
              AND EXISTS (SELECT 1 FROM media m WHERE m.content_id=t.b AND {PRESENT})""").fetchall()
    ids = sorted({c for r in rows for c in r if c not in behind})
    if not ids:
        return []
    at = {c: i for i, c in enumerate(ids)}
    groups = _components(len(ids), [(at[a], at[b]) for a, b in rows if a in at and b in at])
    info = {r["content_id"]: r for r in conn.execute(
        f"SELECT content_id, width, height, size, taken_sort FROM media WHERE content_id IN ({','.join('?' * len(ids))})", ids)}
    out = []
    for g in groups:
        cids = [ids[i] for i in g]
        best = max(cids, key=lambda c: ((info[c]["width"] or 0) * (info[c]["height"] or 0), info[c]["size"] or 0))
        out.append({"items": [_hex(c) for c in cids], "best": _hex(best),
                    "taken": max((info[c]["taken_sort"] or "") for c in cids) or None})
    return out


def _seconds_between(a: str | None, b: str | None) -> float | None:
    from datetime import datetime

    try:
        ta = datetime.fromisoformat(a[:19])
        tb = datetime.fromisoformat(b[:19])
    except (TypeError, ValueError):
        return None
    return abs((tb - ta).total_seconds())


def _edited(conn: sqlite3.Connection) -> list[dict]:
    """Clean up → Edited: each edited photo or video with its original(s); the edit is suggested."""
    from imagesorter import edits

    out = []
    for st in edits.stacks(conn):
        items = st["edits"] + st["middle"] + st["originals"]
        out.append({"items": [_hex(c) for c in items], "best": _hex(st["edits"][0]) if st["edits"] else _hex(items[0]),
                    "edits": [_hex(c) for c in st["edits"]], "originals": [_hex(c) for c in st["middle"] + st["originals"]]})
    return out


class Finder:
    """Groups are worked out on request and kept until the library changes."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._key = None
        self._groups: dict | None = None
        self._at = 0.0

    def groups(self, conn: sqlite3.Connection) -> dict:
        key = conn.execute(
            "SELECT (SELECT COUNT(*) FROM media_hash), (SELECT COUNT(*) FROM files WHERE status='present'),"
            " (SELECT COALESCE(MAX(updated_at), 0) FROM files),"
            " (SELECT COUNT(*) FROM edit_pairs), (SELECT COUNT(*) FROM video_twins),"
            " (SELECT COUNT(*) FROM media_quality), (SELECT COUNT(*) || ':' || COALESCE(MAX(set_at), 0) FROM best_hand)").fetchone()
        key = tuple(key)
        with self._lock:
            if self._groups is not None and key == self._key and time.time() - self._at < 3600:
                return self._groups
            groups = find_groups(conn)
            groups["copies"] = copies(conn)
            groups["edited"] = _edited(conn)
            self._key, self._groups, self._at = key, groups, time.time()
            return groups
