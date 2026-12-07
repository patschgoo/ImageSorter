"""GPS logs: where you were, from a tracker or from Google's location history, for photos without GPS.

A camera without GPS (most system cameras, older compacts, action cams) saves when a photo was
taken but not where. If your phone kept a log of where you were, a photo taken while you were
somewhere gets that place (places.py, how='log'): the log point nearest in time, at most
LOG_MINUTES away.

Read here (also inside a .zip, such as a Google Takeout):
- GPX files from GPS trackers, sports watches and tracking apps (track, route and way points
  with a time).
- Google location history: Records.json (Takeout, until 2024), the monthly files of "Semantic
  Location History" (Takeout), and the Timeline export from the phone (Android: Settings,
  Location, Timeline, "Export Timeline data"; iPhone: Google Maps, Your Timeline, Export).

Times in a log are UTC. A photo from a camera has the camera's clock: the local time, with no
time zone. So each point also gets its local time, from the time zone of the nearest town
(data/zones.tsv.gz); a photo that knows its UTC time is compared in UTC.

The points stay in the index (gps_points), nothing goes online. Removing a log takes away its
points and the places that came from it.
"""

from __future__ import annotations

import io
import json
import re
import sqlite3
import time
import zipfile
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from imagesorter.db import transaction

MAX_BYTES = 400 * 1024 * 1024          # a bigger Records.json: export a shorter time instead
VISIT_STEP_S = 10 * 60                 # a stay somewhere becomes a point every 10 minutes
LOG_MINUTES = 15                       # places.py: a photo takes the place of a point this near in time


class LogError(Exception):
    pass


# -- reading ---------------------------------------------------------------------------------------
def _utc(value) -> float | None:
    """Seconds since 1970 of an ISO time ("2024-05-01T10:00:00Z", "...+02:00") or milliseconds."""
    if value is None:
        return None
    if isinstance(value, (int, float)) or (isinstance(value, str) and value.isdigit()):
        return int(value) / 1000.0
    try:
        t = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    return t.timestamp()


_LATLNG = re.compile(r"(-?\d+(?:\.\d+)?)\s*°?\s*,\s*(-?\d+(?:\.\d+)?)")


def _latlng(value) -> tuple[float, float] | None:
    """ "48.1374515°, 11.5754527°" or "geo:48.137452,11.575453" or {"latitudeE7": ...}."""
    if isinstance(value, dict):
        if "latitudeE7" in value and "longitudeE7" in value:
            return value["latitudeE7"] / 1e7, value["longitudeE7"] / 1e7
        if "latE7" in value and "lngE7" in value:
            return value["latE7"] / 1e7, value["lngE7"] / 1e7
        for key in ("latLng", "LatLng", "placeLocation", "point"):
            if key in value:
                return _latlng(value[key])
        return None
    if isinstance(value, str):
        m = _LATLNG.search(value)
        if m:
            return float(m.group(1)), float(m.group(2))
    return None


def _ok(lat: float, lon: float) -> bool:
    return -90 <= lat <= 90 and -180 <= lon <= 180 and not (lat == 0 and lon == 0)


def _stay(out: list, start, end, where) -> None:
    t0, t1, ll = _utc(start), _utc(end), _latlng(where)
    if t0 is None or ll is None:
        return
    t1 = t1 if t1 is not None and t1 >= t0 else t0
    t = t0
    while t < t1:
        out.append((t, *ll))
        t += VISIT_STEP_S
    out.append((t1, *ll))


def _google(data, out: list) -> str | None:
    """Every Google format: returns its kind, or None if this is no location history."""
    if isinstance(data, dict) and isinstance(data.get("locations"), list):          # Records.json
        for loc in data["locations"]:
            if isinstance(loc, dict) and (ll := _latlng(loc)):
                t = _utc(loc.get("timestamp") or loc.get("timestampMs"))
                if t is not None:
                    out.append((t, *ll))
        return "google"
    if isinstance(data, dict) and isinstance(data.get("timelineObjects"), list):    # Semantic Location History
        for obj in data["timelineObjects"]:
            if not isinstance(obj, dict):
                continue
            if isinstance(v := obj.get("placeVisit"), dict):
                d = v.get("duration") or {}
                _stay(out, d.get("startTimestamp") or d.get("startTimestampMs"),
                      d.get("endTimestamp") or d.get("endTimestampMs"), v.get("location") or {})
            if isinstance(a := obj.get("activitySegment"), dict):
                d = a.get("duration") or {}
                _stay(out, d.get("startTimestamp") or d.get("startTimestampMs"), None, a.get("startLocation") or {})
                _stay(out, d.get("endTimestamp") or d.get("endTimestampMs"), None, a.get("endLocation") or {})
                for p in ((a.get("simplifiedRawPath") or {}).get("points") or []):
                    if isinstance(p, dict) and (ll := _latlng(p)):
                        t = _utc(p.get("timestamp") or p.get("timestampMs"))
                        if t is not None:
                            out.append((t, *ll))
        return "google"
    segments = None
    if isinstance(data, dict) and isinstance(data.get("semanticSegments"), list):    # Timeline, Android
        segments = data["semanticSegments"]
        for sig in data.get("rawSignals") or []:
            pos = sig.get("position") if isinstance(sig, dict) else None
            if isinstance(pos, dict) and (ll := _latlng(pos.get("LatLng") or pos.get("latLng"))):
                t = _utc(pos.get("timestamp"))
                if t is not None:
                    out.append((t, *ll))
    elif isinstance(data, list) and data and isinstance(data[0], dict) and "startTime" in data[0]:   # Timeline, iPhone
        segments = data
    if segments is None:
        return None
    for seg in segments:
        if not isinstance(seg, dict):
            continue
        start, end = seg.get("startTime"), seg.get("endTime")
        if isinstance(v := seg.get("visit"), dict):
            _stay(out, start, end, (v.get("topCandidate") or {}).get("placeLocation"))
        if isinstance(a := seg.get("activity"), dict):
            _stay(out, start, None, a.get("start"))
            _stay(out, end, None, a.get("end"))
        t0 = _utc(start)
        for p in seg.get("timelinePath") or []:
            if not isinstance(p, dict) or not (ll := _latlng(p.get("point"))):
                continue
            t = _utc(p.get("time"))
            if t is None and t0 is not None and str(p.get("durationMinutesOffsetFromStartTime", "")).isdigit():
                t = t0 + int(p["durationMinutesOffsetFromStartTime"]) * 60
            if t is not None:
                out.append((t, *ll))
    return "google"


def _gpx(raw: bytes, out: list) -> None:
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as e:
        raise LogError(f"This GPX file cannot be read: {e}") from e
    for el in root.iter():
        tag = el.tag.rsplit("}", 1)[-1]
        if tag not in ("trkpt", "rtept", "wpt"):
            continue
        when = next((c.text for c in el if c.tag.rsplit("}", 1)[-1] == "time"), None)
        try:
            lat, lon = float(el.get("lat")), float(el.get("lon"))
        except (TypeError, ValueError):
            continue
        t = _utc(when)
        if t is not None:
            out.append((t, lat, lon))


def read(name: str, raw: bytes) -> tuple[str, list[tuple[float, float, float]]]:
    """(kind, [(utc seconds, lat, lon)]) of a GPX, JSON or ZIP file; sorted, without repeats."""
    if len(raw) > MAX_BYTES:
        raise LogError("This file is too big (over 400 MB). Export a shorter time, or the monthly files.")
    out: list[tuple[float, float, float]] = []
    kinds = set()

    def one(fname: str, data: bytes) -> None:
        low = fname.lower()
        head = data[:200].lstrip()
        if low.endswith(".gpx") or head.startswith(b"<?xml") or head.startswith(b"<gpx"):
            _gpx(data, out)
            kinds.add("gpx")
        elif low.endswith(".json") or head[:1] in (b"{", b"["):
            try:
                parsed = json.loads(data.decode("utf-8-sig"))
            except (ValueError, UnicodeDecodeError) as e:
                if low.endswith(".json"):
                    raise LogError(f"{fname} is no JSON file that can be read: {e}") from e
                return
            kind = _google(parsed, out)
            if kind:
                kinds.add(kind)

    if raw[:4] == b"PK\x03\x04":
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                for info in z.infolist():
                    low = info.filename.lower()
                    if info.is_dir() or not (low.endswith(".gpx") or low.endswith(".json")):
                        continue
                    if info.file_size > MAX_BYTES:
                        raise LogError(f"{info.filename} is too big (over 400 MB).")
                    try:
                        one(info.filename, z.read(info))
                    except LogError:
                        continue                    # other JSON files in a Takeout
        except zipfile.BadZipFile as e:
            raise LogError(f"This zip file cannot be read: {e}") from e
    else:
        one(name, raw)
    if not kinds:
        raise LogError("No GPS log found in this file. ImageSorter reads GPX files and Google location history "
                       "(Records.json, Semantic Location History, Timeline.json).")
    seen = set()
    points = []
    for t, lat, lon in sorted(out):
        if not _ok(lat, lon) or round(t) in seen:
            continue
        seen.add(round(t))
        points.append((t, lat, lon))
    if not points:
        raise LogError("The file has no points with a time in it.")
    return ("gpx" if kinds == {"gpx"} else "google" if kinds == {"google"} else "mixed"), points


# -- keeping -----------------------------------------------------------------------------------------
def _local(points: list[tuple[float, float, float]], gaz) -> list[tuple[float, str, float, float]]:
    """Each point with the wall-clock time where it was (points far from any town are left out)."""
    zone_cache: dict[tuple[int, int], ZoneInfo | None] = {}
    out = []
    for t, lat, lon in points:
        key = (round(lat * 5), round(lon * 5))          # about 20 km
        if key not in zone_cache:
            name = gaz.zone_of(lat, lon)
            try:
                zone_cache[key] = ZoneInfo(name) if name else None
            except (ZoneInfoNotFoundError, ValueError):
                zone_cache[key] = None
        zone = zone_cache[key]
        if zone is None:
            continue
        local = datetime.fromtimestamp(t, zone).strftime("%Y-%m-%dT%H:%M:%S")
        out.append((t, local, lat, lon))
    return out


def add(conn: sqlite3.Connection, name: str, raw: bytes, gaz=None) -> dict:
    from imagesorter import places

    kind, points = read(name, raw)
    rows = _local(points, gaz or places.gazetteer())
    if not rows:
        raise LogError("None of the points is near a town ImageSorter knows, so their local time is not known.")
    name = " ".join((name or "").split())[:120] or "GPS log"
    with transaction(conn):
        cur = conn.execute(
            "INSERT INTO gps_logs(name, kind, points, first_local, last_local, imported_at) VALUES (?,?,?,?,?,?)",
            (name, kind, len(rows), rows[0][1], rows[-1][1], time.time()))
        log_id = cur.lastrowid
        conn.executemany("INSERT INTO gps_points(log_id, utc, local, lat, lon) VALUES (?,?,?,?,?)",
                         [(log_id, *r) for r in rows])
    return {"id": log_id, "name": name, "kind": kind, "points": len(rows), "first": rows[0][1], "last": rows[-1][1]}


def logs(conn: sqlite3.Connection) -> list[dict]:
    placed = dict(conn.execute(
        "SELECT CAST(json_extract(detail, '$.log') AS INTEGER), COUNT(*) FROM media_place WHERE how='log' GROUP BY 1"))
    return [{"id": r["log_id"], "name": r["name"], "kind": r["kind"], "points": r["points"],
             "first": r["first_local"], "last": r["last_local"], "added": r["imported_at"],
             "placed": placed.get(r["log_id"], 0)}
            for r in conn.execute("SELECT * FROM gps_logs ORDER BY first_local")]


def remove(conn: sqlite3.Connection, log_id: int) -> bool:
    with transaction(conn):
        conn.execute("DELETE FROM gps_points WHERE log_id=?", (log_id,))
        return conn.execute("DELETE FROM gps_logs WHERE log_id=?", (log_id,)).rowcount > 0


def nearest(conn: sqlite3.Connection, utc_minutes: float | None, local: str | None) -> sqlite3.Row | None:
    """The log point nearest in time to a photo (in UTC when the photo knows it), within LOG_MINUTES."""
    if utc_minutes is not None:
        t = utc_minutes * 60
        lo, hi = t - LOG_MINUTES * 60, t + LOG_MINUTES * 60
        return conn.execute(
            "SELECT p.*, l.name AS log_name, ABS(p.utc - ?) / 60.0 AS gap FROM gps_points p JOIN gps_logs l USING (log_id)"
            " WHERE p.utc BETWEEN ? AND ? ORDER BY ABS(p.utc - ?) LIMIT 1", (t, lo, hi, t)).fetchone()
    if local:
        return conn.execute(
            "SELECT p.*, l.name AS log_name, ABS(julianday(p.local) - julianday(?)) * 1440 AS gap"
            " FROM gps_points p JOIN gps_logs l USING (log_id)"
            " WHERE p.local BETWEEN strftime('%Y-%m-%dT%H:%M:%S', ?, ?) AND strftime('%Y-%m-%dT%H:%M:%S', ?, ?)"
            " ORDER BY ABS(julianday(p.local) - julianday(?)) LIMIT 1",
            (local, local, f"-{LOG_MINUTES} minutes", local, f"+{LOG_MINUTES} minutes", local)).fetchone()
    return None
