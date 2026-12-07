"""Camera clocks that were off, found by pictures of the same moment from the phone.

A camera's clock is often wrong: never set, set to home time on a trip abroad, or an hour off
after the change to summer time. Its photos then sort in the wrong place and borrow the
wrong place from the phone. A phone sets its own clock and saves its time zone, so when the
camera and the phone photographed the same moment (the same view, the same people), the
difference between their two times is how far the camera's clock was off.

This step uses the smart search's picture vectors to find such pairs: a camera photo and a
phone photo that look nearly the same (MATCH) and were taken within WINDOW of each other by
the two clocks. For each camera, its photos are cut into sessions (a gap of SESSION_GAP starts
a new one). Where at least MIN_PAIRS pairs of a session agree on the difference (within
AGREE minutes) and it is at least MIN_SHIFT, every photo and video of that camera in that
session gets its time moved by it, and the time zone of the phone photos.

The file's own values are kept in time_fix (kind 'clock'), so the correction goes away again
when it no longer holds. Needs smart search; without picture vectors nothing changes.
"""

from __future__ import annotations

import json
import sqlite3
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from datetime import datetime, timedelta

import numpy as np

from imagesorter.db import get_setting, set_setting, transaction

MATCH = 0.90                 # cosine similarity of two pictures of the same moment
WINDOW = 14 * 60             # minutes: as far as a wrong time zone (or summer time) can be off
AGREE = 10                   # minutes: pairs that agree on the difference
MIN_PAIRS = 3
MIN_SHIFT = 5                # minutes: less is not worth moving
SESSION_GAP = 2 * 24 * 60
CAMERA_TIME = ("exif", "xmp", "quicktime", "filename")   # local times with no zone: a camera's own clock
PHONE_TIME = ("exif", "exif_offset", "quicktime", "xmp")
TIME_COLUMNS = ("taken_local", "tz_offset_min", "taken_utc", "taken_sort", "time_source")


def _minutes(value: str | None) -> float | None:
    if not value:
        return None
    try:
        t = datetime.fromisoformat(value[:19])
    except ValueError:
        return None
    return (t - datetime(1970, 1, 1)).total_seconds() / 60.0  # noqa: DTZ001 (wall-clock time on purpose)


def _iso(minutes: float) -> str:
    return (datetime(1970, 1, 1) + timedelta(minutes=minutes)).isoformat(timespec="seconds")  # noqa: DTZ001


def _fingerprint(conn: sqlite3.Connection, model: str | None) -> str:
    r = conn.execute(
        "SELECT COUNT(*), SUM(tz_offset_min IS NULL), COUNT(DISTINCT make || '/' || model),"
        " (SELECT COUNT(*) FROM vectors WHERE model=? AND t=-1),"
        " (SELECT COUNT(*) FROM time_fix WHERE kind='clock') FROM media", (model or "",)).fetchone()
    return f"v1:{model}:" + ":".join(str(v) for v in r)


def _vectors(conn: sqlite3.Connection, model: str, cids: list[str]) -> dict[str, np.ndarray]:
    out = {}
    for start in range(0, len(cids), 500):
        part = cids[start:start + 500]
        for cid, blob in conn.execute(
            f"SELECT content_id, vec FROM vectors WHERE model=? AND t=-1 AND content_id IN ({','.join('?' * len(part))})",
            [model, *part],
        ):
            out[cid] = np.frombuffer(blob, dtype=np.float16).astype(np.float32)
    return out


def shifts(items: dict[str, dict], vectors: dict[str, np.ndarray]) -> dict[str, dict]:
    """{content_id: {shift, offset, pairs}} for the items of cameras whose clock was off.
    items: content_id -> the item's own time values, make, model and kind."""
    phones = []
    by_device: dict[tuple[str, str], list[tuple[float, str]]] = defaultdict(list)
    for cid, it in items.items():
        t = _minutes(it["taken_local"])
        if t is None:
            continue
        device = ((it["make"] or "").strip().lower(), (it["model"] or "").strip().lower())
        if it["tz_offset_min"] is not None and it["time_source"] in PHONE_TIME:
            if cid in vectors:
                phones.append((t, cid, device))
        elif it["time_source"] in CAMERA_TIME and any(device):
            by_device[device].append((t, cid))
    phones.sort()
    phone_t = [p[0] for p in phones]
    out: dict[str, dict] = {}
    for device, files in by_device.items():
        files.sort()
        sessions, current = [], [files[0]]
        for prev, f in zip(files, files[1:]):
            if f[0] - prev[0] > SESSION_GAP:
                sessions.append(current)
                current = []
            current.append(f)
        sessions.append(current)
        for session in sessions:
            pairs = []
            for t, cid in session:
                v = vectors.get(cid)
                if v is None:
                    continue
                lo, hi = bisect_left(phone_t, t - WINDOW), bisect_right(phone_t, t + WINDOW)
                near = [p for p in phones[lo:hi] if p[2] != device]
                if not near:
                    continue
                sims = np.stack([vectors[p[1]] for p in near]) @ v
                k = int(np.argmax(sims))
                if sims[k] >= MATCH:
                    pairs.append((t - near[k][0], near[k][1]))
            if len(pairs) < MIN_PAIRS:
                continue
            diffs = sorted(d for d, _ in pairs)
            best = max(((d, [x for x in diffs if abs(x - d) <= AGREE]) for d in diffs), key=lambda x: len(x[1]))[1]
            if len(best) < MIN_PAIRS or len(best) * 2 < len(pairs):
                continue
            shift = -round(float(np.median(best)))
            if abs(shift) < MIN_SHIFT:
                continue
            agreeing = [p for d, p in pairs if abs(d + shift) <= AGREE]
            zones = Counter(items[p]["tz_offset_min"] for p in agreeing)
            zone, n = zones.most_common(1)[0]
            for _, cid in session:
                out[cid] = {"shift": shift, "offset": zone if n == len(agreeing) else None, "pairs": len(agreeing)}
    return out


def update(conn: sqlite3.Connection, force: bool = False) -> dict:
    """Look for camera clocks that were off, and move (or move back) their times."""
    row = conn.execute("SELECT model, COUNT(*) AS n FROM vectors WHERE t=-1 GROUP BY model ORDER BY n DESC LIMIT 1").fetchone()
    model = row["model"] if row else None
    fp = _fingerprint(conn, model)
    if not force and get_setting(conn, "clock_fingerprint") == fp:
        return {"changed": False}
    kept = {r["content_id"]: json.loads(r["own"]) for r in conn.execute("SELECT content_id, own FROM time_fix WHERE kind='clock'")}
    items: dict[str, dict] = {}
    current: dict[str, dict] = {}
    for r in conn.execute(f"SELECT content_id, kind, make, model, {', '.join(TIME_COLUMNS)} FROM media"):
        cur = {c: r[c] for c in TIME_COLUMNS}
        current[r["content_id"]] = cur
        items[r["content_id"]] = {**cur, **kept.get(r["content_id"], {}), "make": r["make"], "model": r["model"],
                                  "kind": r["kind"]}
    found: dict[str, dict] = {}
    if model:
        wanted = [cid for cid, it in items.items() if it["kind"] == "photo" and it["taken_local"]]
        found = shifts(items, _vectors(conn, model, wanted))
    changed = 0
    with transaction(conn):
        for cid, it in items.items():
            own = {c: it[c] for c in TIME_COLUMNS}
            f = found.get(cid)
            if f:
                t = _minutes(own["taken_local"]) + f["shift"]
                want = {**own, "taken_local": _iso(t), "taken_sort": _iso(t)}
                if own["tz_offset_min"] is None and f["offset"] is not None:
                    want["tz_offset_min"] = f["offset"]
                    want["taken_utc"] = _iso(t - f["offset"]) + "Z"
            else:
                want = own
            if want != current[cid]:
                conn.execute(f"UPDATE media SET {', '.join(c + '=?' for c in TIME_COLUMNS)} WHERE content_id=?",
                             [want[c] for c in TIME_COLUMNS] + [cid])
                changed += 1
            if f:
                conn.execute("INSERT OR REPLACE INTO time_fix(content_id, kind, own, shift_min, detail) VALUES (?,?,?,?,?)",
                             (cid, "clock", json.dumps(own), f["shift"], json.dumps({"pairs": f["pairs"]})))
            elif cid in kept:
                conn.execute("DELETE FROM time_fix WHERE content_id=? AND kind='clock'", (cid,))
        conn.execute("DELETE FROM time_fix WHERE content_id NOT IN (SELECT content_id FROM media)")
        set_setting(conn, "clock_fingerprint", _fingerprint(conn, model))
    return {"changed": True, "corrected": len(found), "written": changed}


def fix_of(conn: sqlite3.Connection, content_id: str) -> dict | None:
    """How the item's time was corrected, for the viewer."""
    r = conn.execute("SELECT kind, shift_min, detail FROM time_fix WHERE content_id=?", (content_id,)).fetchone()
    if r is None:
        return None
    return {"kind": r["kind"], "shift_min": r["shift_min"], **(json.loads(r["detail"]) if r["detail"] else {})}


def work_out(conn: sqlite3.Connection) -> None:
    """Everything worked out from the library as a whole, in order: camera clocks, then dates
    from neighbouring files, then places (and with them the local time of UTC-only videos)."""
    from imagesorter import dates, places   # noqa: PLC0415 (places loads its town list lazily anyway)

    update(conn)
    dates.update(conn)
    places.update(conn)
