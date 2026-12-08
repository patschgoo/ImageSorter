"""A backup file of your own work: what the index cannot find again by itself.

That is the names of people (and which faces you put with whom, or said were not them),
places you set by hand, favourites, albums and a few settings. Everything else (dates,
previews, search, faces, places from GPS) ImageSorter works out again from the files.

The file is JSON and refers to photos and videos by their content id, so it fits any index
of the same files, also on another PC or after a new start. Restoring adds to what is
there. Faces are matched by photo, time in the video and position; faces that are not
found yet (a new index that has not looked at faces yet) are kept and put in place as soon
as the faces step finds them (apply_pending, from the faces step).

Once a week a copy is written next to the index (backups/, the newest 5 are kept).
"""

from __future__ import annotations

import json
import logging
import sqlite3
import time
from datetime import datetime
from pathlib import Path

from imagesorter import __version__, people
from imagesorter import pins as pins_mod
from imagesorter.db import get_setting, set_setting, transaction

log = logging.getLogger(__name__)

FORMAT = 1
SETTINGS = ("honor_nomedia", "skip_cloud_only", "search_gpu", "check_hourly", "update_weekly",
            "understand_photos", "understand_lang", "claude_blur", "claude_picture_px")
HINT_FACES = 300           # faces kept per person besides the ones you placed yourself
PENDING = "restore_pending"
AUTO_DIR = "backups"
AUTO_KEEP = 5
WEEK = 7 * 24 * 3600
IOU_MIN = 0.5


class BackupError(ValueError):
    pass


def _hex(cid: str) -> str:
    return cid.split(":", 1)[1]


def _cid(hexid) -> str | None:
    hexid = str(hexid or "").lower()
    return "c1:" + hexid if len(hexid) == 32 and all(c in "0123456789abcdef" for c in hexid) else None


def export(conn: sqlite3.Connection) -> dict:
    out_people = []
    for p in conn.execute("SELECT person_id, name, hidden FROM persons"
                          " WHERE (name IS NOT NULL AND name <> '') OR hidden=1 ORDER BY person_id"):
        faces = conn.execute(
            "SELECT content_id, t, x, y, w, h, locked FROM faces WHERE person_id=?"
            " ORDER BY locked DESC, score * w * h DESC", (p["person_id"],)).fetchall()
        keep = [f for f in faces if f["locked"]] + [f for f in faces if not f["locked"]][:HINT_FACES]
        nots = conn.execute(
            "SELECT f.content_id, f.t, f.x, f.y, f.w, f.h FROM face_rejects r JOIN faces f USING (face_id)"
            " WHERE r.person_id=?", (p["person_id"],)).fetchall()
        out_people.append({
            "name": p["name"] or "", "hidden": bool(p["hidden"]),
            "faces": [[_hex(f["content_id"]), round(f["t"], 2), round(f["x"], 4), round(f["y"], 4),
                       round(f["w"], 4), round(f["h"], 4), int(f["locked"])] for f in keep],
            "not": [[_hex(f["content_id"]), round(f["t"], 2), round(f["x"], 4), round(f["y"], 4),
                     round(f["w"], 4), round(f["h"], 4)] for f in nots],
        })
    places = [{"c": _hex(r["content_id"]), "level": r["level"], "place_id": r["place_id"], "area": r["area"],
               "region": r["region"], "cc": r["cc"]} for r in conn.execute("SELECT * FROM place_manual")]
    favorites = [_hex(r[0]) for r in conn.execute("SELECT content_id FROM favorites ORDER BY added_at")]
    kinds = [{"c": _hex(r[0]), "kind": r[1] or "none"} for r in conn.execute(
        "SELECT content_id, origin FROM origin_hand ORDER BY set_at")]
    albums = []
    for a in conn.execute("SELECT album_id, name FROM albums ORDER BY album_id"):
        items = [_hex(r[0]) for r in conn.execute(
            "SELECT content_id FROM album_items WHERE album_id=? ORDER BY added_at", (a["album_id"],))]
        albums.append({"name": a["name"], "items": items})
    settings = {k: v for k in SETTINGS if (v := get_setting(conn, k)) is not None}
    best = [{"c": _hex(r[0]), "pick": r[1]} for r in conn.execute("SELECT content_id, pick FROM best_hand ORDER BY set_at")]
    events = [{"c": _hex(r[0]), "name": r[1], "hidden": bool(r[2])} for r in conn.execute(
        "SELECT anchor, name, hidden FROM event_hand WHERE name IS NOT NULL OR hidden=1 ORDER BY set_at")]
    return {"imagesorter_backup": FORMAT, "app_version": __version__,
            "made_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "people": out_people, "places": places, "favorites": favorites, "albums": albums, "kinds": kinds,
            "pins": pins_mod.export(conn), "best": best, "events": events, "settings": settings}


def summary(data: dict) -> dict:
    return {"people": sum(1 for p in data.get("people", []) if p.get("name")),
            "places": len(data.get("places", [])), "favorites": len(data.get("favorites", [])),
            "albums": len(data.get("albums", [])), "kinds": len(data.get("kinds", [])),
            "pins": len(data.get("pins", []))}


def parse(raw: bytes | str) -> dict:
    try:
        data = json.loads(raw)
    except (ValueError, UnicodeDecodeError) as e:
        raise BackupError("This is not an ImageSorter backup file.") from e
    if not isinstance(data, dict) or data.get("imagesorter_backup") != FORMAT:
        raise BackupError("This is not an ImageSorter backup file (or one from a newer version).")
    for key in ("people", "places", "favorites", "albums", "kinds", "pins", "best", "events"):
        if not isinstance(data.get(key, []), list):
            raise BackupError("The backup file is damaged.")
    return data


def restore(conn: sqlite3.Connection, data: dict) -> dict:
    """Add the backup to this index. Returns what was restored and how many faces wait for the faces step."""
    from imagesorter import places as places_mod

    done = {"favorites": 0, "albums": 0, "places": 0, "kinds": 0, "pins": 0, "settings": 0, "best": 0, "events": 0}
    now = time.time()
    with transaction(conn):
        for b in data.get("best", []):     # best shots picked by hand (quality.py)
            cid = _cid(b.get("c")) if isinstance(b, dict) else None
            if cid and b.get("pick") in (1, -1):
                conn.execute("INSERT OR REPLACE INTO best_hand(content_id, pick, set_at) VALUES (?,?,?)", (cid, b["pick"], now))
                done["best"] += 1
        for e in data.get("events", []):   # events renamed or hidden (events.py)
            cid = _cid(e.get("c")) if isinstance(e, dict) else None
            if cid:
                name = " ".join(str(e.get("name") or "").split())[:80] or None
                conn.execute("INSERT OR REPLACE INTO event_hand(anchor, name, hidden, album_id, set_at) VALUES (?,?,?,NULL,?)",
                             (cid, name, int(bool(e.get("hidden"))), now))
                done["events"] += 1
        for h in data.get("favorites", []):
            cid = _cid(h)
            if cid:
                conn.execute("INSERT OR IGNORE INTO favorites(content_id, added_at) VALUES (?, ?)", (cid, now))
                done["favorites"] += 1
        for a in data.get("albums", []):
            name = " ".join(str(a.get("name") or "").split())[:80] if isinstance(a, dict) else ""
            if not name:
                continue
            row = conn.execute("SELECT album_id FROM albums WHERE name=? COLLATE NOCASE", (name,)).fetchone()
            aid = row[0] if row else conn.execute(
                "INSERT INTO albums(name, created_at) VALUES (?, ?)", (name, now)).lastrowid
            for h in a.get("items", []) if isinstance(a.get("items"), list) else []:
                cid = _cid(h)
                if cid:
                    conn.execute("INSERT OR IGNORE INTO album_items(album_id, content_id, added_at) VALUES (?,?,?)",
                                 (aid, cid, now))
            done["albums"] += 1
        for p in data.get("places", []):
            cid = _cid(p.get("c")) if isinstance(p, dict) else None
            if not cid or p.get("level") not in ("town", "area", "region", "country", "none"):
                continue
            conn.execute(
                "INSERT OR REPLACE INTO place_manual(content_id, level, place_id, area, region, cc, set_at)"
                " VALUES (?,?,?,?,?,?,?)",
                (cid, p["level"], p.get("place_id"), p.get("area"), p.get("region"), p.get("cc"), now))
            done["places"] += 1
        for k in data.get("kinds", []):
            cid = _cid(k.get("c")) if isinstance(k, dict) else None
            if not cid or k.get("kind") not in ("camera", "screenshot", "screen_recording", "download", "none"):
                continue
            conn.execute("INSERT OR REPLACE INTO origin_hand(content_id, origin, set_at) VALUES (?,?,?)",
                         (cid, None if k["kind"] == "none" else k["kind"], now))
            done["kinds"] += 1
        done["pins"] = pins_mod.restore(conn, data.get("pins", []))
        settings = data.get("settings") if isinstance(data.get("settings"), dict) else {}
        for k in SETTINGS:
            if isinstance(settings.get(k), str):
                set_setting(conn, k, settings[k])
                done["settings"] += 1
        pending = [p for p in data.get("people", []) if isinstance(p, dict)]
        left = _apply_people(conn, pending)
        set_setting(conn, PENDING, json.dumps(left) if left else "")
        people.mark_dirty(conn)
    if done["places"]:
        places_mod.update(conn, force=True)
    people.group(conn)
    done["people"] = sum(1 for p in pending if p.get("name"))
    done["faces_waiting"] = sum(len(p.get("faces", [])) + len(p.get("not", [])) for p in left)
    return done


def apply_pending(conn: sqlite3.Connection) -> None:
    """From the faces step: put faces of a restored backup in place once they are found."""
    raw = get_setting(conn, PENDING)
    if not raw:
        return
    try:
        pending = json.loads(raw)
    except ValueError:
        pending = []
    with transaction(conn):
        left = _apply_people(conn, pending)
        if left != pending:
            people.mark_dirty(conn)
        set_setting(conn, PENDING, json.dumps(left) if left else "")


def _iou(a, b) -> float:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    ix = max(0.0, min(ax + aw, bx + bw) - max(ax, bx))
    iy = max(0.0, min(ay + ah, by + bh) - max(ay, by))
    inter = ix * iy
    union = aw * ah + bw * bh - inter
    return inter / union if union > 0 else 0.0


def _match(conn: sqlite3.Connection, entry) -> int | None:
    try:
        cid, t, box = _cid(entry[0]), float(entry[1]), tuple(float(v) for v in entry[2:6])
    except (TypeError, ValueError, IndexError):
        return None
    if not cid:
        return None
    best, best_iou = None, IOU_MIN
    for f in conn.execute("SELECT face_id, x, y, w, h FROM faces WHERE content_id=? AND ABS(t - ?) < 0.6", (cid, t)):
        iou = _iou(box, (f["x"], f["y"], f["w"], f["h"]))
        if iou >= best_iou:
            best, best_iou = f["face_id"], iou
    return best


def _person_for(conn: sqlite3.Connection, p: dict) -> int:
    name = " ".join(str(p.get("name") or "").split())[:80]
    if name:
        row = conn.execute("SELECT person_id FROM persons WHERE name=? COLLATE NOCASE", (name,)).fetchone()
        if row:
            if p.get("hidden"):
                conn.execute("UPDATE persons SET hidden=1 WHERE person_id=?", (row[0],))
            return row[0]
    return conn.execute("INSERT INTO persons(name, hidden, created_at) VALUES (?, ?, ?)",
                        (name or None, 1 if p.get("hidden") else 0, time.time())).lastrowid


def _apply_people(conn: sqlite3.Connection, pending: list[dict]) -> list[dict]:
    """Put the faces that can be found with their person; returns what is still waiting."""
    left = []
    for p in pending:
        faces = p.get("faces") if isinstance(p.get("faces"), list) else []
        nots = p.get("not") if isinstance(p.get("not"), list) else []
        found = [(e, _match(conn, e)) for e in faces]
        found_not = [(e, _match(conn, e)) for e in nots]
        if any(fid for _, fid in found) or any(fid for _, fid in found_not):
            pid = _person_for(conn, p)
            for e, fid in found:
                if fid is not None:
                    locked = 1 if len(e) > 6 and e[6] else 0
                    conn.execute("UPDATE faces SET person_id=?, locked=MAX(locked, ?) WHERE face_id=?"
                                 " AND (locked=0 OR person_id IS NULL OR ?=1)", (pid, locked, fid, locked))
            for _e, fid in found_not:
                if fid is not None:
                    conn.execute("INSERT OR IGNORE INTO face_rejects(face_id, person_id) VALUES (?, ?)", (fid, pid))
        rest = {**p, "faces": [e for e, fid in found if fid is None], "not": [e for e, fid in found_not if fid is None]}
        if rest["faces"] or rest["not"]:
            left.append(rest)
    return left


def has_work(data: dict) -> bool:
    return any(data.get(k) for k in ("people", "places", "favorites", "albums", "kinds", "pins", "best", "events"))


def auto(conn: sqlite3.Connection, data_dir: Path, now: float | None = None) -> Path | None:
    """Once a week: write a backup next to the index, keeping the newest AUTO_KEEP."""
    now = now or time.time()
    try:
        last = float(get_setting(conn, "backup_last") or 0)
    except ValueError:
        last = 0
    if now - last < WEEK:
        return None
    data = export(conn)
    with transaction(conn):
        set_setting(conn, "backup_last", str(now))
    if not has_work(data):
        return None
    folder = Path(data_dir) / AUTO_DIR
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"imagesorter-backup-{datetime.fromtimestamp(now).strftime('%Y-%m-%d')}.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)
    for old in sorted(folder.glob("imagesorter-backup-*.json"))[:-AUTO_KEEP]:
        old.unlink(missing_ok=True)
    log.info("backup written to %s", path)
    return path


def file_name() -> str:
    return f"ImageSorter backup {datetime.now().strftime('%Y-%m-%d')}.json"
