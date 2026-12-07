"""Pins: places you want to go, set on the globe (ui/globe.js) with a name and a note.

A pin is a point of your own, not a photo's place; it is shown next to the photo points on the
globe and listed on the Travel page, and it is part of the backup file (backup.py).
"""

from __future__ import annotations

import sqlite3
import time

from imagesorter import places
from imagesorter.db import transaction

NAME_MAX = 80
NOTE_MAX = 2000
MAX_PINS = 2000


class PinError(ValueError):
    pass


def _coords(lat, lon) -> tuple[float, float]:
    try:
        lat, lon = float(lat), float(lon)
    except (TypeError, ValueError) as e:
        raise PinError("A pin needs a point on the globe.") from e
    if not (-90.0 <= lat <= 90.0) or not (lat == lat and lon == lon) or abs(lon) > 540:
        raise PinError("A pin needs a point on the globe.")
    return round(lat, 5), round(((lon + 180.0) % 360.0) - 180.0, 5)


def _name(name) -> str:
    return " ".join(str(name or "").split())[:NAME_MAX]


def _note(note) -> str:
    return str(note or "").replace("\r\n", "\n").strip()[:NOTE_MAX]


def near(lat: float, lon: float, gaz: places.Gazetteer | None = None) -> dict:
    """What is at this point, for naming a pin: the town, its region and country (or nothing: open sea)."""
    gaz = gaz or places.gazetteer()
    spot = gaz.spot(lat, lon)
    town = spot.town
    country = gaz.country_name(spot.cc) if spot.cc else None
    return {"name": town.name if town else (spot.area or None), "city": town.name if town else None,
            "area": spot.area, "region": spot.region, "country": country, "cc": spot.cc}


def _row(r: sqlite3.Row) -> dict:
    return {"id": r["pin_id"], "lat": r["lat"], "lon": r["lon"], "name": r["name"], "note": r["note"],
            "city": r["city"], "country": r["country"], "cc": r["cc"],
            "created": r["created_at"], "changed": r["changed_at"]}


def pins(conn: sqlite3.Connection) -> list[dict]:
    """Every pin, newest first."""
    return [_row(r) for r in conn.execute("SELECT * FROM pins ORDER BY created_at DESC, pin_id DESC")]


def get(conn: sqlite3.Connection, pin_id: int) -> dict:
    r = conn.execute("SELECT * FROM pins WHERE pin_id=?", (pin_id,)).fetchone()
    if r is None:
        raise PinError("This pin is gone.")
    return _row(r)


def add(conn: sqlite3.Connection, lat, lon, name=None, note=None, gaz: places.Gazetteer | None = None) -> dict:
    """A new pin. Without a name it is called after the town there ("Palma"), or "Pin" at sea."""
    lat, lon = _coords(lat, lon)
    if conn.execute("SELECT COUNT(*) FROM pins").fetchone()[0] >= MAX_PINS:
        raise PinError("That is a lot of pins. Remove some first.")
    at = near(lat, lon, gaz)
    now = time.time()
    with transaction(conn):
        pin_id = conn.execute(
            "INSERT INTO pins(lat, lon, name, note, city, country, cc, created_at, changed_at)"
            " VALUES (?,?,?,?,?,?,?,?,?)",
            (lat, lon, _name(name) or at["name"] or at["country"] or "Pin", _note(note),
             at["city"], at["country"], at["cc"], now, now)).lastrowid
    return get(conn, pin_id)


def change(conn: sqlite3.Connection, pin_id: int, *, name=None, note=None, lat=None, lon=None,
           gaz: places.Gazetteer | None = None) -> dict:
    """Rename a pin, change its note, or move it. Only what is given changes."""
    old = get(conn, pin_id)
    new_name = old["name"] if name is None else _name(name)
    if not new_name:
        raise PinError("Give the pin a name.")
    new_note = old["note"] if note is None else _note(note)
    city, country, cc, plat, plon = old["city"], old["country"], old["cc"], old["lat"], old["lon"]
    if lat is not None or lon is not None:
        plat, plon = _coords(lat if lat is not None else plat, lon if lon is not None else plon)
        at = near(plat, plon, gaz)
        city, country, cc = at["city"], at["country"], at["cc"]
    with transaction(conn):
        conn.execute("UPDATE pins SET name=?, note=?, lat=?, lon=?, city=?, country=?, cc=?, changed_at=? WHERE pin_id=?",
                     (new_name, new_note, plat, plon, city, country, cc, time.time(), pin_id))
    return get(conn, pin_id)


def remove(conn: sqlite3.Connection, pin_id: int) -> None:
    with transaction(conn):
        conn.execute("DELETE FROM pins WHERE pin_id=?", (pin_id,))


# -- backup ------------------------------------------------------------------------------------

def export(conn: sqlite3.Connection) -> list[dict]:
    return [{"lat": r["lat"], "lon": r["lon"], "name": r["name"], "note": r["note"], "created": r["created_at"]}
            for r in conn.execute("SELECT * FROM pins ORDER BY created_at, pin_id")]


def restore(conn: sqlite3.Connection, items: list, gaz: places.Gazetteer | None = None) -> int:
    """Add the pins of a backup that are not here yet (same point and name). Inside the caller's transaction."""
    done = 0
    for p in items:
        if not isinstance(p, dict):
            continue
        try:
            lat, lon = _coords(p.get("lat"), p.get("lon"))
        except PinError:
            continue
        name = _name(p.get("name")) or "Pin"
        if conn.execute("SELECT 1 FROM pins WHERE name=? AND ABS(lat-?) < 0.0001 AND ABS(lon-?) < 0.0001",
                        (name, lat, lon)).fetchone():
            continue
        at = near(lat, lon, gaz)
        created = p.get("created") if isinstance(p.get("created"), (int, float)) else time.time()
        conn.execute(
            "INSERT INTO pins(lat, lon, name, note, city, country, cc, created_at, changed_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (lat, lon, name, _note(p.get("note")), at["city"], at["country"], at["cc"], created, time.time()))
        done += 1
    return done
