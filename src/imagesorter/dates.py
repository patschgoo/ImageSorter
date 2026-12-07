"""Dates worked out from the files taken just before and after.

A camera numbers its files: IMG_0411, IMG_0412, IMG_0413. When IMG_0412 has lost its
date (an editor stripped it, a messenger re-saved it) but IMG_0411 and IMG_0413 still
have theirs, IMG_0412 was taken between the two. This step gives such files that
date, with time_source 'nearby', when it is safe to:

- the file's own data gives no date (only the file's modified time, or nothing);
- a file with a sure date comes before it and one after it, in the same folder,
  numbered in the same series (same name start, or Canon's shared IMG_/MVI_ counter),
  at most MAX_STEPS numbers away, and from the same camera when both name one;
- the two sure dates are in order and at most MAX_GAP apart.

The date is placed between the two in proportion to the file numbers, unless the
file's own modified time already lies between them (then that, more exact, time is
kept). The file's own values are kept in date_guess, so the guess is undone when its
neighbours change or go away. The metadata step drops the guess when it reads the
file again.
"""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime, timedelta

from imagesorter.db import transaction

WEAK = (None, "mtime", "nearby")
# Sources good enough to date a neighbour by: a real capture time, not a day alone.
ANCHOR = ("exif", "exif_offset", "quicktime", "quicktime_utc", "xmp", "filename", "filename_utc",
          "filename_date+mtime", "other_tag")
MAX_GAP = timedelta(days=3)
MAX_STEPS = 50
TIME_COLUMNS = ("taken_local", "tz_offset_min", "taken_utc", "taken_sort", "time_source")

_NUMBERED = re.compile(r"^(\D*)(\d+)")       # the first number: "IMG_0412 (1)" is still 412
SHARED_COUNTERS = {"MVI": "IMG"}   # Canon: photos and videos count on together


def series(name: str) -> tuple[str, int] | None:
    """('IMG', 412) for 'IMG_0412.JPG'; None for a name without a number."""
    stem = name.rsplit(".", 1)[0]
    m = _NUMBERED.match(stem)
    if not m or re.search(r"\d{8}", stem):    # a date in the name, not a counter (P1010001 is one)
        return None
    prefix = re.sub(r"[\W_]+", "", m.group(1)).upper()
    return SHARED_COUNTERS.get(prefix, prefix), int(m.group(2))


def _parse(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.rstrip("Z"))
    except ValueError:
        return None


def _iso(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")


def guesses(rows: list[dict]) -> dict[str, dict]:
    """Work out the guesses. rows: one per file: content_id, folder, name, and the item's
    own time values, make and model. Returns {content_id: new time values + before/after}."""
    by_folder: dict[tuple, list[tuple[str, int, dict]]] = {}
    for r in rows:
        s = series(r["name"])
        if s:
            by_folder.setdefault((r["folder"], s[0]), []).append((r["name"], s[1], r))
    out: dict[str, dict] = {}
    for files in by_folder.values():
        files.sort(key=lambda f: (f[1], f[0]))
        dated = [i for i, f in enumerate(files) if f[2]["time_source"] in ANCHOR and _parse(f[2]["taken_local"])]
        if len(dated) < 2:
            continue
        for i, (name, num, r) in enumerate(files):
            if r["time_source"] not in WEAK or r["content_id"] in out:
                continue
            before = next((k for k in reversed(dated) if k < i), None)
            after = next((k for k in dated if k > i), None)
            if before is None or after is None:
                continue
            b, a = files[before], files[after]
            if num - b[1] > MAX_STEPS or a[1] - num > MAX_STEPS or a[1] == b[1]:
                continue
            if not all(_same_camera(r, x[2]) for x in (b, a)):
                continue
            tb, ta = _parse(b[2]["taken_local"]), _parse(a[2]["taken_local"])
            if not (tb <= ta and ta - tb <= MAX_GAP):
                continue
            own = _parse(r["taken_local"]) if r["time_source"] == "mtime" else None
            if own is not None and tb <= own <= ta:
                t = own.replace(microsecond=0)
            else:
                t = (tb + (ta - tb) * ((num - b[1]) / (a[1] - b[1]))).replace(microsecond=0)
            off = b[2]["tz_offset_min"] if b[2]["tz_offset_min"] == a[2]["tz_offset_min"] else None
            out[r["content_id"]] = {
                "taken_local": _iso(t), "tz_offset_min": off,
                "taken_utc": _iso(t - timedelta(minutes=off)) + "Z" if off is not None else None,
                "taken_sort": _iso(t), "time_source": "nearby",
                "before": b[0], "after": a[0],
            }
    return out


def _same_camera(r: dict, other: dict) -> bool:
    """A different camera in the same folder counts on its own; unknown is fine."""
    for key in ("make", "model"):
        x, y = (r.get(key) or "").strip().lower(), (other.get(key) or "").strip().lower()
        if x and y and x != y:
            return False
    return True


def update(conn: sqlite3.Connection) -> dict:
    """Work out (again) the dates of files without one of their own. Only changed rows are written."""
    kept = {r["content_id"]: json.loads(r["own"]) for r in conn.execute("SELECT content_id, own FROM date_guess")}
    rows = []
    media: dict[str, dict] = {}
    for r in conn.execute(
        "SELECT f.content_id, f.volume_id, f.rel_path, m.taken_local, m.tz_offset_min, m.taken_utc, m.taken_sort,"
        " m.time_source, m.make, m.model FROM files f JOIN media m USING (content_id)"
        " WHERE f.status='present' ORDER BY f.file_id"
    ):
        cid = r["content_id"]
        if cid not in media:
            current = {c: r[c] for c in TIME_COLUMNS}
            media[cid] = {"current": current, "own": kept.get(cid, current)}
        own = media[cid]["own"]
        folder, _, name = r["rel_path"].rpartition("/")
        rows.append({"content_id": cid, "folder": (r["volume_id"], folder.lower()), "name": name,
                     "make": r["make"], "model": r["model"], **own})
    found = guesses(rows)
    changed = 0
    with transaction(conn):
        # Gone from the library. (Items whose files are only missing keep theirs until they are back.)
        conn.execute("DELETE FROM date_guess WHERE content_id NOT IN (SELECT content_id FROM media)")
        for cid, m in media.items():
            g = found.get(cid)
            want = {c: g[c] for c in TIME_COLUMNS} if g else m["own"]
            if want != m["current"]:
                conn.execute(f"UPDATE media SET {', '.join(c + '=?' for c in TIME_COLUMNS)} WHERE content_id=?",
                             [want[c] for c in TIME_COLUMNS] + [cid])
                changed += 1
            if g:
                conn.execute("INSERT OR REPLACE INTO date_guess(content_id, own, before, after) VALUES (?,?,?,?)",
                             (cid, json.dumps(m["own"]), g["before"], g["after"]))
            elif cid in kept:
                conn.execute("DELETE FROM date_guess WHERE content_id=?", (cid,))
    return {"guessed": len(found), "changed": changed}


def guess_of(conn: sqlite3.Connection, content_id: str) -> dict | None:
    r = conn.execute("SELECT before, after FROM date_guess WHERE content_id=?", (content_id,)).fetchone()
    return {"before": r["before"], "after": r["after"]} if r else None
