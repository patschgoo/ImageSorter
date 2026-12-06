"""Where photos and videos were taken, and the names of those places.

- Place names come from a list of about 160,000 towns that ships with the app
  (GeoNames, CC BY 4.0), so nothing is looked up online.
- A file with GPS gets the nearest town (a big city wins over a small village
  next to it).
- A camera file without GPS borrows the place of a photo with GPS taken close
  in time (usually the phone): within BORROW_MINUTES, the nearest one in time.
  Files from messaging apps and screenshots don't borrow: their time is when
  they were sent or saved, not where they were taken.
"""

from __future__ import annotations

import csv
import gzip
import math
import sqlite3
import threading
from bisect import bisect_left
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from imagesorter.db import get_setting, set_setting, transaction

DATA = Path(__file__).parent / "data"
BORROW_MINUTES = 120
BORROW_FROM = ("camera",)                       # source_app values that may borrow (None too)
REAL_TIME = ("exif", "exif_offset", "quicktime", "xmp")  # times that say when it was taken
CELL = 1.0                                       # degrees per grid cell for the nearest-town lookup


@dataclass(frozen=True)
class Place:
    id: int
    name: str
    other: tuple[str, ...]
    region: str
    cc: str
    lat: float
    lon: float
    pop: int


class Gazetteer:
    """Nearest town for a point, from the bundled GeoNames list."""

    def __init__(self, places: list[Place], countries: dict[str, tuple[str, tuple[str, ...]]]) -> None:
        self.places = places
        self.countries = countries
        self.by_id = {p.id: p for p in places}
        self.grid: dict[tuple[int, int], list[Place]] = defaultdict(list)
        for p in places:
            self.grid[(math.floor(p.lat / CELL), math.floor(p.lon / CELL))].append(p)

    @classmethod
    def load(cls, folder: Path = DATA) -> Gazetteer:
        places = []
        with gzip.open(folder / "places.tsv.gz", "rt", encoding="utf-8", newline="") as f:
            for row in csv.reader(f, delimiter="\t", quoting=csv.QUOTE_NONE, escapechar="\\"):
                if not row or row[0].startswith("#"):
                    continue
                gid, name, other, region, cc, lat, lon, pop = row
                places.append(Place(int(gid), name, tuple(o for o in other.split("|") if o), region, cc,
                                    float(lat), float(lon), int(pop)))
        countries = {}
        for line in (folder / "countries.tsv").read_text(encoding="utf-8").splitlines():
            if line.startswith("#") or not line.strip():
                continue
            cc, name, other = (line.split("\t") + ["", ""])[:3]
            countries[cc] = (name, tuple(o for o in other.split("|") if o))
        return cls(places, countries)

    def country_name(self, cc: str) -> str:
        return self.countries.get(cc, (cc, ()))[0]

    def nearest(self, lat: float, lon: float, max_km: float = 60.0) -> Place | None:
        """The town for this point: the nearest, or a much bigger one about as near."""
        ci, cj = math.floor(lat / CELL), math.floor(lon / CELL)
        found: list[tuple[float, Place]] = []
        for ring in (1, 2):
            found = []
            for i in range(ci - ring, ci + ring + 1):
                for j in range(cj - ring, cj + ring + 1):
                    for p in self.grid.get((i, ((j + 180) % 360) - 180), ()):
                        found.append((distance_km(lat, lon, p.lat, p.lon), p))
            if found:
                break
        if not found:
            return None
        found.sort(key=lambda x: x[0])
        d0 = found[0][0]
        if d0 > max_km:
            return None
        near = [(d, p) for d, p in found if d <= d0 * 1.5 + 2.0]
        return max(near, key=lambda x: (x[1].pop, -x[0]))[1]


def distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371.0 * math.asin(min(1.0, math.sqrt(a)))


_gaz: Gazetteer | None = None
_gaz_lock = threading.Lock()


def gazetteer() -> Gazetteer:
    global _gaz
    with _gaz_lock:
        if _gaz is None:
            _gaz = Gazetteer.load()
        return _gaz


def _minutes(local: str | None) -> float | None:
    """Minutes since 1970 of a wall-clock time like 2023-05-14T18:03:11 (no time zone needed)."""
    if not local:
        return None
    try:
        t = datetime.fromisoformat(local[:19])
    except ValueError:
        return None
    return (t - datetime(1970, 1, 1)).total_seconds() / 60.0  # noqa: DTZ001 (wall-clock time on purpose)


def _fingerprint(conn: sqlite3.Connection) -> str:
    r = conn.execute(
        "SELECT COUNT(*), COUNT(gps_lat), ROUND(COALESCE(SUM(gps_lat), 0), 4), ROUND(COALESCE(SUM(gps_lon), 0), 4),"
        " COUNT(taken_local), COALESCE(MAX(taken_local), '') FROM media"
    ).fetchone()
    return "v1:" + ":".join(str(v) for v in r)


def update(conn: sqlite3.Connection, force: bool = False, gaz: Gazetteer | None = None) -> dict:
    """Work out the place of every item again (only when dates or GPS changed, unless forced)."""
    fp = _fingerprint(conn)
    if not force and get_setting(conn, "places_fingerprint") == fp:
        return {"changed": False}
    gaz = gaz or gazetteer()
    rows = conn.execute(
        "SELECT content_id, gps_lat, gps_lon, taken_local, time_source, source_app FROM media"
    ).fetchall()
    donors = sorted(
        (m, r["gps_lat"], r["gps_lon"])
        for r in rows
        if r["gps_lat"] is not None and r["time_source"] in REAL_TIME and (m := _minutes(r["taken_local"])) is not None
    )
    times = [d[0] for d in donors]
    found: list[tuple] = []
    town_cache: dict[tuple[float, float], Place | None] = {}

    def town(lat: float, lon: float) -> Place | None:
        key = (round(lat, 3), round(lon, 3))   # about 100 m
        if key not in town_cache:
            town_cache[key] = gaz.nearest(lat, lon)
        return town_cache[key]

    for r in rows:
        lat, lon, how, gap = r["gps_lat"], r["gps_lon"], "gps", None
        if lat is None or (lat == 0 and lon == 0):
            lat = None
            if (r["source_app"] in BORROW_FROM or r["source_app"] is None) and r["time_source"] in REAL_TIME and times:
                m = _minutes(r["taken_local"])
                if m is not None:
                    i = bisect_left(times, m)
                    near = [donors[k] for k in (i - 1, i) if 0 <= k < len(donors)]
                    best = min(near, key=lambda d: abs(d[0] - m))
                    if abs(best[0] - m) <= BORROW_MINUTES:
                        lat, lon, how, gap = best[1], best[2], "nearby", round(abs(best[0] - m), 1)
        if lat is None:
            continue
        p = town(lat, lon)
        found.append((
            r["content_id"], lat, lon, how, gap,
            p.id if p else None, p.name if p else None, p.region if p else None,
            gaz.country_name(p.cc) if p else None, p.cc if p else None,
        ))
    with transaction(conn):
        conn.execute("DELETE FROM media_place")
        conn.executemany(
            "INSERT INTO media_place(content_id, lat, lon, how, gap_min, place_id, city, region, country, cc)"
            " VALUES (?,?,?,?,?,?,?,?,?,?)",
            found,
        )
        set_setting(conn, "places_fingerprint", fp)
    return {"changed": True, "placed": len(found), "borrowed": sum(1 for f in found if f[3] == "nearby")}


# -- reading --------------------------------------------------------------------

PRESENT_PLACE = "EXISTS (SELECT 1 FROM files f WHERE f.content_id=mp.content_id AND f.status='present')"


def summary(conn: sqlite3.Connection) -> list[dict]:
    """Countries with their towns and how many items each has, most first."""
    rows = conn.execute(
        f"SELECT mp.cc, mp.country, mp.place_id, mp.city, mp.region, COUNT(*) AS n,"
        f" AVG(mp.lat) AS lat, AVG(mp.lon) AS lon, SUM(mp.how='nearby') AS borrowed"
        f" FROM media_place mp WHERE mp.cc IS NOT NULL AND {PRESENT_PLACE}"
        f" GROUP BY mp.cc, mp.place_id ORDER BY n DESC"
    ).fetchall()
    countries: dict[str, dict] = {}
    for r in rows:
        c = countries.setdefault(r["cc"], {"cc": r["cc"], "name": r["country"], "count": 0, "towns": []})
        c["count"] += r["n"]
        c["towns"].append({"id": r["place_id"], "name": r["city"], "region": r["region"], "count": r["n"],
                           "lat": round(r["lat"], 4), "lon": round(r["lon"], 4), "borrowed": r["borrowed"]})
    return sorted(countries.values(), key=lambda c: -c["count"])


def points(conn: sqlite3.Connection, filters_sql: str = "1", args: tuple = ()) -> list[list]:
    """[lat, lon, id] for every placed item (for the map), newest first."""
    rows = conn.execute(
        f"SELECT mp.lat, mp.lon, mp.content_id, mp.how FROM media_place mp JOIN media m USING (content_id)"
        f" WHERE {PRESENT_PLACE} AND {filters_sql} ORDER BY m.taken_sort DESC",
        args,
    ).fetchall()
    return [[round(r[0], 5), round(r[1], 5), r[2].split(":", 1)[1], 1 if r[3] == "nearby" else 0] for r in rows]


def place_of(conn: sqlite3.Connection, content_id: str) -> dict | None:
    r = conn.execute("SELECT * FROM media_place WHERE content_id=?", (content_id,)).fetchone()
    if r is None:
        return None
    return {"lat": r["lat"], "lon": r["lon"], "how": r["how"], "gap_min": r["gap_min"], "id": r["place_id"],
            "city": r["city"], "region": r["region"], "country": r["country"], "cc": r["cc"]}


def names_in_library(conn: sqlite3.Connection, gaz: Gazetteer | None = None) -> dict[str, tuple[str, str]]:
    """Every name a place in the library goes by, lower case -> ('place', id) or ('country', cc)."""
    gaz = gaz or gazetteer()
    out: dict[str, tuple[str, str]] = {}
    for r in conn.execute("SELECT DISTINCT place_id, cc FROM media_place WHERE cc IS NOT NULL"):
        name, other = gaz.countries.get(r["cc"], (r["cc"], ()))
        for n in (name, *other):
            out.setdefault(n.lower(), ("country", r["cc"]))
        p = gaz.by_id.get(r["place_id"])
        if p:
            for n in (p.name, *p.other):
                if len(n) >= 3 and not n.isupper():
                    out[n.lower()] = ("place", str(p.id))
    return out
