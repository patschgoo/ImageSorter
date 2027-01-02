"""Where photos and videos were taken, and the names of those places.

Place names come from a list of about 160,000 towns that ships with the app (GeoNames,
CC BY 4.0), plus a short list of islands and holiday areas (data/areas.tsv), so nothing is
looked up online. A file gets its place from the first of these that applies:

1. **Set by hand** (place_manual): always wins, even over GPS; "none" takes a wrong place away.
2. **GPS** in the file: the nearest town (a big city wins over a small village next to it).
   **GPS log** (gpslog.py): a camera file without GPS takes the place of the point in an
   imported log (GPX, Google location history) nearest in time, at most 15 minutes away.
3. **Nearby**: a camera file without GPS takes the place of the photo with a place taken
   closest in time, when that is at most BORROW_MINUTES away.
4. **Stay**: the last photo with a place before it and the first one after it agree. The same
   town, at most STAY_TOWN apart: that town. The same island, region or country, at most
   STAY_COUNTRY apart: that ("somewhere in Spain"). Two different countries (a travel day):
   nothing. A file with only a date uses every place of that day as well.
5. **Folder name**: a town, island, region or country in the name of its folder ("2019
   Mallorca", "Spanien/Valencia"), unless the photos with a place from those hours say
   otherwise. Also makes a stay that only knew the country more exact.
6. **Folder mates**: nearly all the files with a place in its folder (a trip's folder: at most
   a month) are in one town or country, and this file is from those days or has no date.

Files from messengers and screenshots borrow nothing (3, 4): their time is when they were
sent or saved. Videos that store their time only in UTC are compared in UTC, and once placed
get the local time of that place (time_fix, kind 'zone').
"""

from __future__ import annotations

import csv
import gzip
import json
import math
import re
import sqlite3
import threading
import unicodedata
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from imagesorter.db import get_setting, now, set_setting, transaction

DATA = Path(__file__).parent / "data"
BORROW_MINUTES = 120
STAY_TOWN = 3 * 24 * 60                          # minutes between the places before and after
STAY_COUNTRY = 7 * 24 * 60
FOLDER_CHECK = 12 * 60                           # a folder's name must fit the GPS of these hours
FOLDER_KM = 150
MATES_SPAN = 31 * 24 * 60                        # a folder of one trip, not years of photos
MATES_MIN, MATES_SHARE = 3, 0.9
BORROW_FROM = ("camera",)                        # source_app values that may borrow (None too)
NO_PLACE = ("download",)                         # kinds (stages/origin.py) that get no place at all
NO_BORROW = ("screenshot", "screen_recording", "download")   # kinds that borrow no place from around them
EXACT = ("exif", "exif_offset", "quicktime", "xmp")         # times that say when it was taken
ROUGH = ("filename", "filename_date+mtime", "other_tag", "nearby")  # about right: stays only
UTC_ONLY = ("quicktime_utc", "filename_utc")     # the moment is known in UTC only
DAY_ONLY = ("filename_date",)
CITY_POP = 200_000                               # from here on, a city has districts that are towns in the data
CITY_MAX_KM = 16.0                               # no city reaches farther from its middle than this
CITY_TIMES = 3                                   # and is this many times bigger than each of its districts
CELL = 1.0                                       # degrees per grid cell for the nearest-town lookup
FOLDER_TOWN_POP = 15_000
LEVELS = ("town", "area", "region", "country")
TIME_COLUMNS = ("taken_local", "tz_offset_min", "taken_utc", "taken_sort", "time_source")
# Town and country names that are also everyday words or first names: from a folder name only
# when the GPS of those hours says so too.
CONFIRM = set("""
nice mobile bath split reading essen halle bergen hof orange sale march deal ware bury man bar of van
batman kent temple union liberty independence enterprise concord providence columbia mesa
adelaide alexandria augusta aurora austin charlotte dolores elizabeth eugene florence hamilton isabela
jackson lafayette lawrence lincoln marion mariana mercedes olympia regina rosario santiago sofia
trinidad victoria georgia jordan chad island
""".split())
# Words common in folder names that are never meant as places (Media: not Médéa in Algeria).
NOT_PLACES = set("""
media google best holiday spring north south east west central tour papa pets fuji
camera pictures photos images videos download downloads screenshots backup export
""".split())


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


@dataclass(frozen=True)
class Area:
    name: str
    other: tuple[str, ...]
    cc: str
    box: tuple[float, float, float, float] | None    # south, west, north, east


@dataclass(frozen=True)
class Spot:
    """A place at some level: a point (with a town), a town, an area, a region or a country."""
    level: str                                       # point | town | area | region | country
    cc: str | None
    region: str | None = None
    area: str | None = None
    town: Place | None = None
    lat: float | None = None
    lon: float | None = None

    def key(self, level: str):
        if level == "town":
            return self.town.id if self.town and self.level in ("point", "town") else None
        if level == "area":
            return self.area
        if level == "region":
            return (self.cc, self.region) if self.region and self.level not in ("area", "country") else None
        return self.cc


class Gazetteer:
    """Nearest town for a point, from the bundled GeoNames list; names in folder names."""

    def __init__(self, places: list[Place], countries: dict[str, tuple[str, tuple[str, ...]]],
                 areas: list[Area] | None = None, region_names: list | None = None) -> None:
        self.places = places
        self.region_names = region_names or []       # (GeoNames name, other names, cc)
        self.countries = countries
        self.areas = areas or []
        self.by_id = {p.id: p for p in places}
        self.grid: dict[tuple[int, int], list[Place]] = defaultdict(list)
        self.cities: dict[tuple[int, int], list[Place]] = defaultdict(list)      # the big ones only
        self._districts: dict[int, tuple[tuple[int, ...], tuple[int, ...]]] = {}
        for p in places:
            self.grid[(math.floor(p.lat / CELL), math.floor(p.lon / CELL))].append(p)
            if p.pop >= CITY_POP:
                self.cities[(math.floor(p.lat / CELL), math.floor(p.lon / CELL))].append(p)
        self._names: dict[str, list[tuple]] | None = None
        self._zones: dict[int, str] | None = None
        self._lock = threading.Lock()
        self.folder: Path | None = None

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
        areas: list[Area] = []
        region_names: list[tuple[str, tuple[str, ...], str]] = []
        path = folder / "areas.tsv"
        if path.is_file():
            for line in path.read_text(encoding="utf-8").splitlines():
                if line.startswith("#") or not line.strip():
                    continue
                name, other, cc, box = (line.split("\t") + ["", "", ""])[:4]
                names = tuple(o for o in other.split("|") if o)
                if box.strip() == "region":
                    region_names.append((name, names, cc))
                    continue
                b = tuple(float(v) for v in box.split(",")) if box.strip() else None
                areas.append(Area(name, names, cc, b))  # type: ignore[arg-type]
        gaz = cls(places, countries, areas, region_names)
        gaz.folder = folder
        return gaz

    def zone_of(self, lat: float, lon: float) -> str | None:
        """The IANA time zone at a point: the one of the nearest town (data/zones.tsv.gz), or None
        far from any town (at sea)."""
        with self._lock:
            if self._zones is None:
                self._zones = {}
                path = (self.folder or DATA) / "zones.tsv.gz"
                if path.is_file():
                    with gzip.open(path, "rt", encoding="utf-8") as f:
                        lines = [line.rstrip("\n") for line in f if not line.startswith("#")]
                    if len(lines) == len(self.places):        # made together with places.tsv.gz
                        last = "-"
                        for p, z in zip(self.places, lines):
                            last = z or last
                            if last != "-":
                                self._zones[p.id] = last
        p = self.nearest(lat, lon, max_km=500)
        return self._zones.get(p.id) if p else None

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

    # -- big cities and their districts ------------------------------------------------------
    def reach_km(self, p: Place) -> float:
        """About how far a big city goes from its middle (Lisbon 7 km, Munich 12, Tokyo 16); 0 for others."""
        return min(CITY_MAX_KM, 3.0 * math.sqrt(p.pop / 100_000)) if p.pop >= CITY_POP else 0.0

    def city_at(self, lat: float, lon: float, town: Place | None) -> Place | None:
        """The big city this point is in, when its nearest town is only a district or suburb of it
        (Minato City: Tokyo); else the town itself."""
        ci, cj = math.floor(lat / CELL), math.floor(lon / CELL)
        best = town
        for i in range(ci - 1, ci + 2):
            for j in range(cj - 1, cj + 2):
                for p in self.cities.get((i, ((j + 180) % 360) - 180), ()):
                    if town is not None and (p.cc != town.cc or p.pop <= CITY_TIMES * town.pop):
                        continue
                    if (best is town or p.pop > best.pop) and distance_km(lat, lon, p.lat, p.lon) <= self.reach_km(p):
                        best = p
        return best

    def city_around(self, place_id: int | None) -> Place | None:
        """This town as a big city with districts; None for a town, or a district itself."""
        p = self.by_id.get(place_id) if place_id is not None else None
        return p if p and p.pop >= CITY_POP and self.city_at(p.lat, p.lon, p) is p else None

    def districts(self, city: Place) -> tuple[tuple[int, ...], tuple[int, ...]]:
        """Around a big city: the ids of its districts and suburbs, and of towns too big to be one."""
        if city.id not in self._districts:
            ci, cj = math.floor(city.lat / CELL), math.floor(city.lon / CELL)
            small, big = [city.id], []
            for i in range(ci - 1, ci + 2):
                for j in range(cj - 1, cj + 2):
                    for p in self.grid.get((i, ((j + 180) % 360) - 180), ()):
                        if p.id == city.id or p.cc != city.cc:
                            continue
                        if city.pop <= CITY_TIMES * p.pop:
                            big.append(p.id)
                        elif distance_km(city.lat, city.lon, p.lat, p.lon) <= self.reach_km(city):
                            small.append(p.id)
            self._districts[city.id] = (tuple(small), tuple(big))
        return self._districts[city.id]

    def area_at(self, lat: float, lon: float) -> Area | None:
        for a in self.areas:
            if a.box and a.box[0] <= lat <= a.box[2] and a.box[1] <= lon <= a.box[3]:
                return a
        return None

    def spot(self, lat: float, lon: float, level: str = "point") -> Spot:
        p = self.nearest(lat, lon)
        a = self.area_at(lat, lon)
        return Spot(level, p.cc if p else (a.cc if a else None), p.region if p else None,
                    a.name if a else None, p, lat, lon)

    def town_spot(self, p: Place) -> Spot:
        a = self.area_at(p.lat, p.lon)
        return Spot("town", p.cc, p.region, a.name if a else None, p, p.lat, p.lon)

    # -- names, for folder names and for setting a place by hand ---------------------------
    def names(self) -> dict[str, list[tuple]]:
        """Folded name -> candidates: ('country', cc) | ('area', Area) | ('region', cc, name) | ('town', Place)."""
        with self._lock:
            if self._names is None:
                idx: dict[str, list[tuple]] = defaultdict(list)
                for cc, (name, other) in self.countries.items():
                    for n in (name, *other):
                        if len(n) >= 4 or n.isupper():          # "USA", but not "Oma"
                            idx[fold(n)].append(("country", cc))
                for a in self.areas:
                    for n in (a.name, *a.other):
                        idx[fold(n)].append(("area", a))
                regions: dict[str, Counter] = defaultdict(Counter)     # name -> people per country
                for p in self.places:
                    if p.region:
                        regions[fold(p.region)][p.cc] += p.pop + 1
                    if p.pop < FOLDER_TOWN_POP:
                        continue
                    for n in (p.name, *p.other):
                        k = fold(n)
                        if len(k) >= 4 or (len(k) == 3 and p.pop >= 1_000_000):
                            idx[k].append(("town", p))
                region_names = {fold(p.region): p.region for p in self.places if p.region}
                for k, pops in regions.items():
                    (cc, n), *rest = pops.most_common(2)
                    if len(k) >= 4 and (not rest or n >= 5 * rest[0][1]):   # Florida: the US state
                        idx[k].append(("region", cc, region_names[k], n))
                for name, other, cc in self.region_names:                   # Bayern: Bavaria
                    n = regions.get(fold(name), Counter()).get(cc)
                    if n:
                        for alias in other:
                            idx[fold(alias)].append(("region", cc, name, n))
                self._names = {k: list(dict.fromkeys(v)) for k, v in idx.items()}
            return self._names

    def find(self, text: str, limit: int = 8) -> list[dict]:
        """Places whose name starts with the text, biggest first (for "Set place…")."""
        q = fold(text)
        if len(q) < 2:
            return []
        out, seen = [], set()
        for k, cands in self.names().items():
            if not k.startswith(q):
                continue
            for c in cands:
                d = self.describe(c)
                if d["key"] not in seen:
                    seen.add(d["key"])
                    out.append((0 if fold(d["name"]).startswith(q) else 1, -d["rank"], d))
        out.sort(key=lambda x: x[:2])
        return [d for *_, d in out[:limit]]

    def where(self, d: dict) -> tuple[float, float] | None:
        """A point for a place from describe(): the town, the middle of an area, or the biggest town there."""
        if d.get("level") == "town":
            p = self.by_id.get(d.get("id"))
            return (p.lat, p.lon) if p else None
        if d.get("level") == "area":
            box = next((a.box for a in self.areas if a.name == d.get("area") and a.box), None)
            if box:
                return ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
        region = d.get("region") if d.get("level") == "region" else None
        best = max((p for p in self.places if p.cc == d.get("cc") and (region is None or p.region == region)),
                   key=lambda p: p.pop, default=None)
        return (best.lat, best.lon) if best else None

    def describe(self, cand: tuple) -> dict:
        kind = cand[0]
        if kind == "country":
            return {"key": f"country:{cand[1]}", "level": "country", "cc": cand[1], "name": self.country_name(cand[1]),
                    "sub": "Country", "rank": 10**9}
        if kind == "area":
            a = cand[1]
            return {"key": f"area:{a.name}", "level": "area", "cc": a.cc, "area": a.name, "name": a.name,
                    "sub": self.country_name(a.cc), "rank": 10**8}
        if kind == "region":
            return {"key": f"region:{cand[1]}:{cand[2]}", "level": "region", "cc": cand[1], "region": cand[2],
                    "name": cand[2], "sub": "Region, " + self.country_name(cand[1]), "rank": 200_000}
        p = cand[1]
        return {"key": f"town:{p.id}", "level": "town", "id": p.id, "cc": p.cc, "region": p.region, "name": p.name,
                "sub": ", ".join(x for x in (p.region, self.country_name(p.cc)) if x), "rank": p.pop}

    def spot_of(self, d: dict) -> Spot | None:
        """A Spot from describe()'s dict (or the same keys stored for a place set by hand)."""
        level = d.get("level")
        if level == "town":
            p = self.by_id.get(int(d.get("id") or d.get("place_id") or 0))
            return self.town_spot(p) if p else None
        if level in ("area", "region", "country") and d.get("cc"):
            return Spot(level, d["cc"], d.get("region") if level == "region" else None,
                        d.get("area") if level == "area" else None)
        return None


def fold(text: str) -> str:
    """'Côte-d'Azur ' -> "cote d'azur": lower case, no accents, one space between words."""
    t = unicodedata.normalize("NFKD", text.replace("’", "'"))
    t = "".join(ch for ch in t if not unicodedata.combining(ch)).lower()
    t = t.replace("ß", "ss")
    return " ".join(re.findall(r"[^\W\d_]+(?:'[^\W\d_]+)?", t))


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


def _minutes(value: str | None) -> float | None:
    """Minutes since 1970 of a time like 2023-05-14T18:03:11 (wall clock, or UTC with a Z)."""
    if not value:
        return None
    try:
        t = datetime.fromisoformat(value[:19])
    except ValueError:
        return None
    return (t - datetime(1970, 1, 1)).total_seconds() / 60.0  # noqa: DTZ001 (wall-clock time on purpose)


def _iso(minutes: float) -> str:
    return (datetime(1970, 1, 1) + timedelta(minutes=minutes)).isoformat(timespec="seconds")  # noqa: DTZ001


# -- folder names -----------------------------------------------------------------------------------

def folder_spots(gaz: Gazetteer, folder: str) -> tuple[list[Spot], bool, str]:
    """What the folder's name says: the most exact places it names (several when a name is
    ambiguous), whether one needs the GPS of those hours to agree, and the folder's words."""
    found: list[tuple[int, list[tuple], bool]] = []
    countries: set[str] = set()
    segments = [s for s in folder.replace("\\", "/").split("/") if s]
    names = gaz.names()
    for depth, seg in enumerate(segments):
        words = fold(seg).split()
        i = 0
        while i < len(words):
            for n in range(min(4, len(words) - i), 0, -1):
                key = " ".join(words[i:i + n])
                cands = names.get(key) if key not in NOT_PLACES else None
                if cands:
                    kinds = {c[0] for c in cands}
                    if "country" in kinds:
                        cands = [c for c in cands if c[0] == "country"]
                        if key not in CONFIRM:            # "Mallorca Island" is not in Iceland
                            countries |= {c[1] for c in cands}
                    elif "area" in kinds:
                        cands = [c for c in cands if c[0] == "area"]
                    elif "region" in kinds:
                        regs = [c for c in cands if c[0] == "region"]
                        towns = [c for c in cands if c[0] == "town" and c[1].pop >= 100_000]
                        # Valencia: the city in the region of that name; Florida: the US state, not a town
                        same = [c for c in towns if any(c[1].cc == r[1] for r in regs)]
                        cands = same or (regs if not towns or regs[0][3] > 3 * max(c[1].pop for c in towns)
                                         else [c for c in cands if c[0] == "town"])
                    else:
                        cands = [c for c in cands if c[0] == "town"]
                    found.append((depth, cands, key in CONFIRM))
                    i += n
                    break
            else:
                i += 1
    if not found:
        return [], False, ""
    order = {"town": 0, "area": 1, "region": 2, "country": 3}

    def cc_of(c: tuple) -> str:
        return c[1] if c[0] in ("country", "region") else c[1].cc

    best: list[tuple] = []
    confirm = False
    for depth, cands, confirm in sorted(found, key=lambda f: (order[f[1][0][0]], -f[0])):
        if countries:
            cands = [c for c in cands if cc_of(c) in countries]
        if not cands:
            continue
        if cands[0][0] == "town":
            cands = sorted(cands, key=lambda c: -c[1].pop)
            # One town much bigger than the rest of that name is meant; otherwise keep them all for the GPS to pick.
            if len(cands) > 1 and cands[1][1].pop * 5 > cands[0][1].pop and cands[1][1].cc != cands[0][1].cc:
                confirm = True
            else:
                cands = cands[:1]
        best = cands
        break
    spots = []
    for c in best:
        if c[0] == "town":
            spots.append(gaz.town_spot(c[1]))
        elif c[0] == "area":
            spots.append(Spot("area", c[1].cc, area=c[1].name))
        elif c[0] == "region":
            spots.append(Spot("region", c[1], region=c[2]))
        else:
            spots.append(Spot("country", c[1]))
    return spots, confirm or len(spots) > 1, segments[-1] if segments else ""


def _fits(spot: Spot, donor: Spot) -> bool:
    """Could a file be at spot when a photo of the same hours was at donor?"""
    if spot.level == "town":
        return donor.lat is not None and distance_km(spot.lat, spot.lon, donor.lat, donor.lon) <= FOLDER_KM
    if spot.level == "area":
        return donor.area == spot.area or (donor.area is None and donor.cc == spot.cc and donor.lat is None)
    if spot.level == "region":
        return donor.cc == spot.cc and donor.region in (spot.region, None)
    return donor.cc == spot.cc


# -- working it out ---------------------------------------------------------------------------------

@dataclass
class Found:
    spot: Spot
    how: str
    gap: float | None = None
    detail: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Donor:
    t: float
    spot: Spot
    cid: str


def _common(donors: list[Donor], span: float) -> Spot | None:
    """The most exact place all of these share, allowed for the time they span."""
    for level in LEVELS:
        if span > (STAY_TOWN if level == "town" else STAY_COUNTRY):
            continue
        keys = {d.spot.key(level) for d in donors}
        if len(keys) == 1 and None not in keys:
            s = donors[0].spot
            if level == "town":
                return Spot("town", s.cc, s.region, s.area, s.town, s.town.lat, s.town.lon)
            if level == "area":
                return Spot("area", s.cc, area=s.area)
            if level == "region":
                return Spot("region", s.cc, region=s.region)
            return Spot("country", s.cc)
    return None


def _refine(stay: Spot, folder: list[Spot]) -> Spot | None:
    """A folder's place inside what the stay knew (Valencia inside "somewhere in Spain")."""
    rank = {"point": 0, "town": 0, "area": 1, "region": 2, "country": 3}
    for f in folder:
        if rank[f.level] < rank[stay.level] and f.cc == stay.cc and \
                (stay.level != "region" or f.region in (stay.region, None)) and \
                (stay.level != "area" or f.area == stay.area):
            return f
    return None


def _fingerprint(conn: sqlite3.Connection) -> str:
    r = conn.execute(
        "SELECT COUNT(*), COUNT(gps_lat), ROUND(COALESCE(SUM(gps_lat), 0), 4), ROUND(COALESCE(SUM(gps_lon), 0), 4),"
        " COUNT(taken_local), COALESCE(MAX(taken_local), ''), COALESCE(SUM(LENGTH(taken_local)), 0),"
        " (SELECT COUNT(*) || ':' || COALESCE(SUM(file_id), 0) FROM files WHERE status='present'),"
        " (SELECT COUNT(*) || ':' || COALESCE(MAX(set_at), 0) FROM place_manual),"
        " (SELECT COUNT(*) || ':' || COALESCE(SUM(origin='download'), 0) || ':' || COALESCE(SUM(origin='camera'), 0)"
        "  || ':' || COALESCE(SUM(origin IN ('screenshot', 'screen_recording')), 0) FROM media_kind),"
        " (SELECT COUNT(*) || ':' || COALESCE(MAX(log_id), 0) FROM gps_logs) FROM media"
    ).fetchone()
    return "v4:" + ":".join(str(v) for v in r)


def update(conn: sqlite3.Connection, force: bool = False, gaz: Gazetteer | None = None) -> dict:
    """Work out the place of every item again (only when something it depends on changed)."""
    fp = _fingerprint(conn)
    if not force and get_setting(conn, "places_fingerprint") == fp:
        return {"changed": False}
    gaz = gaz or gazetteer()
    rows = conn.execute(
        "SELECT m.content_id, gps_lat, gps_lon, taken_local, tz_offset_min, taken_utc, taken_sort, time_source,"
        " source_app, o.origin FROM media m LEFT JOIN media_kind o USING (content_id)"
    ).fetchall()
    zone_own = {r["content_id"]: json.loads(r["own"])
                for r in conn.execute("SELECT content_id, own FROM time_fix WHERE kind='zone'")}
    manual = {r["content_id"]: dict(r) for r in conn.execute("SELECT * FROM place_manual")}
    folder_of: dict[str, tuple[int, str]] = {}
    name_of: dict[str, str] = {}
    for r in conn.execute("SELECT content_id, volume_id, rel_path FROM files WHERE status='present' ORDER BY file_id"):
        if r["content_id"] not in folder_of:
            folder, _, name = r["rel_path"].rpartition("/")
            folder_of[r["content_id"]] = (r["volume_id"], folder)
            name_of[r["content_id"]] = name

    town_cache: dict[tuple[float, float], Spot] = {}

    def point(lat: float, lon: float) -> Spot:
        key = (round(lat, 3), round(lon, 3))   # about 100 m
        if key not in town_cache:
            town_cache[key] = gaz.spot(lat, lon)
        s = town_cache[key]
        return Spot("point", s.cc, s.region, s.area, s.town, lat, lon)

    found: dict[str, Found] = {}
    items: dict[str, dict] = {}
    for r in rows:
        cid = r["content_id"]
        it = dict(r)
        if cid in zone_own:                      # the time as the file has it, before a zone fix
            it.update(zone_own[cid])
        items[cid] = it
        m = manual.get(cid)
        if m:
            if m["level"] != "none" and (s := gaz.spot_of(m)):
                found[cid] = Found(s, "manual")
            continue
        if r["origin"] in NO_PLACE:              # someone else's GPS, from a website
            continue
        lat, lon = r["gps_lat"], r["gps_lon"]
        if lat is not None and not (lat == 0 and lon == 0):
            found[cid] = Found(point(lat, lon), "gps")

    # 2b: an imported GPS log (gpslog.py): the point nearest in time, in UTC when the photo knows it.
    if conn.execute("SELECT 1 FROM gps_logs LIMIT 1").fetchone():
        from imagesorter import gpslog

        for cid, it in items.items():
            if cid in found or cid in manual or it["origin"] in NO_BORROW \
                    or not (it["source_app"] in BORROW_FROM or it["source_app"] is None):
                continue
            ts = it["time_source"]
            if ts in UTC_ONLY or (ts in EXACT and it["taken_utc"]):
                hit = gpslog.nearest(conn, _minutes(it["taken_utc"]), None)
            elif ts in EXACT and it["taken_local"]:
                hit = gpslog.nearest(conn, None, it["taken_local"][:19])
            else:
                continue
            if hit is not None:
                found[cid] = Found(point(hit["lat"], hit["lon"]), "log", round(hit["gap"], 1),
                                   {"log": hit["log_id"], "name": hit["log_name"]})

    # The photos with a place, on two time lines: the local wall clock, and UTC where known.
    local_d: list[Donor] = []
    utc_d: list[Donor] = []
    for cid, f in found.items():
        it = items[cid]
        if it["time_source"] not in EXACT:
            continue
        if (t := _minutes(it["taken_local"])) is not None:
            local_d.append(Donor(t, f.spot, cid))
        if it["taken_utc"] and (t := _minutes(it["taken_utc"])) is not None:
            utc_d.append(Donor(t, f.spot, cid))
    local_d.sort(key=lambda d: d.t)
    utc_d.sort(key=lambda d: d.t)
    lines = {"local": (local_d, [d.t for d in local_d]), "utc": (utc_d, [d.t for d in utc_d])}

    def when(it: dict) -> tuple[str, float, float, bool] | None:
        """(time line, from, to, exact) for an item, or None when it has no usable time."""
        ts = it["time_source"]
        if ts in UTC_ONLY and it["taken_utc"]:
            t = _minutes(it["taken_utc"])
            return ("utc", t, t, True) if t is not None else None
        t = _minutes(it["taken_local"])
        if t is None:
            return None
        if ts in EXACT:
            return "local", t, t, True
        if ts in ROUGH:
            return "local", t, t, False
        if ts in DAY_ONLY:
            day = math.floor(t / 1440) * 1440
            return "local", day, day + 1440 - 1e-6, False
        return None

    def donor_text(d: Donor) -> dict:
        s = d.spot
        return {"name": name_of.get(d.cid), "when": _iso(d.t)[:16],
                "place": s.town.name if s.town else (s.area or s.region or gaz.country_name(s.cc or ""))}

    # 3, 4: from the photos taken around it
    for cid, it in items.items():
        if cid in found or cid in manual or not (it["source_app"] in BORROW_FROM or it["source_app"] is None):
            continue
        if it["origin"] in NO_BORROW:
            continue
        w = when(it)
        if w is None:
            continue
        line, lo, hi, exact = w
        donors, times = lines[line]
        if not donors:
            continue
        i, j = bisect_left(times, lo), bisect_right(times, hi)
        if exact:
            near = [donors[k] for k in (i - 1, i) if 0 <= k < len(donors)]
            best = min(near, key=lambda d: abs(d.t - lo))
            if abs(best.t - lo) <= BORROW_MINUTES:
                found[cid] = Found(best.spot, "nearby", round(abs(best.t - lo), 1),
                                   {"from": donor_text(best)})
                continue
        if i == 0 or j >= len(donors):
            continue
        before, after = donors[i - 1], donors[j]
        group = [before, *donors[i:j], after]
        s = _common(group, after.t - before.t)
        if s:
            found[cid] = Found(s, "stay", None, {"before": donor_text(before), "after": donor_text(after),
                                                 "between": j - i})

    # 5: the folder's name
    folders: dict[tuple[int, str], tuple[list[Spot], bool, str]] = {}
    for cid, it in items.items():
        if cid in manual or (cid in found and found[cid].how not in ("stay",)) or it["origin"] in NO_PLACE:
            continue
        if cid in found and found[cid].spot.level == "town":
            continue
        key = folder_of.get(cid)
        if key is None:
            continue
        if key not in folders:
            folders[key] = folder_spots(gaz, key[1])
        spots, confirm, words = folders[key]
        if not spots:
            continue
        # The GPS of those hours (both sides) has to fit; without any, a sure name will do.
        w = when(it)
        near: list[Donor] = []
        if w:
            donors, times = lines[w[0]]
            near = donors[bisect_left(times, w[1] - FOLDER_CHECK):bisect_right(times, w[2] + FOLDER_CHECK)]
        fitting = [s for s in spots if all(_fits(s, d.spot) for d in near)] if near else ([] if confirm else spots)
        if not fitting:
            continue
        if cid in found:                         # a stay that knew only the region or country
            better = _refine(found[cid].spot, fitting)
            if better:
                found[cid] = Found(better, "folder", None, {"folder": words, **found[cid].detail})
            continue
        found[cid] = Found(fitting[0], "folder", None, {"folder": words})

    # 6: the other files in the folder
    mates: dict[tuple[int, str], list[str]] = defaultdict(list)
    for cid, f in found.items():
        if f.how in ("gps", "log", "nearby", "manual") and cid in folder_of:
            mates[folder_of[cid]].append(cid)
    trips: dict[tuple[int, str], tuple[Spot, float, float, int]] = {}
    for key, cids in mates.items():
        if len(cids) < MATES_MIN:
            continue
        ts = [t for c in cids if (t := _minutes(items[c]["taken_local"])) is not None]
        if not ts or max(ts) - min(ts) > MATES_SPAN:
            continue
        group = [Donor(0, found[c].spot, c) for c in cids]
        for level in LEVELS:
            counts = Counter(d.spot.key(level) for d in group)
            top, n = counts.most_common(1)[0]
            if top is not None and n >= MATES_SHARE * len(group):
                d = next(d for d in group if d.spot.key(level) == top)
                s = d.spot
                spot = (Spot("town", s.cc, s.region, s.area, s.town, s.town.lat, s.town.lon) if level == "town"
                        else Spot("area", s.cc, area=s.area) if level == "area"
                        else Spot("region", s.cc, region=s.region) if level == "region" else Spot("country", s.cc))
                trips[key] = (spot, min(ts) - 1440, max(ts) + 1440, len(cids))
                break
    for cid, it in items.items():
        if cid in found or cid in manual or (key := folder_of.get(cid)) not in trips or it["origin"] in NO_BORROW:
            continue
        spot, lo, hi, n = trips[key]
        t = _minutes(it["taken_local"]) if it["time_source"] not in (None, "mtime") else None
        if t is None or lo <= t <= hi:
            found[cid] = Found(spot, "mates", None, {"folder": key[1].rpartition("/")[2], "n": n})

    # Write the places, and the local time of UTC-only videos that now have a place.
    rows_out = []
    for cid, f in found.items():
        s = f.spot
        p = s.town if s.level in ("point", "town") else None
        rows_out.append((
            cid, s.lat if s.level in ("point", "town") else None, s.lon if s.level in ("point", "town") else None,
            f.how, "point" if s.level == "point" else s.level, f.gap,
            p.id if p else None, p.name if p else None, s.area,
            s.region if s.level in ("point", "town", "region") else None,
            gaz.country_name(s.cc) if s.cc else None, s.cc,
            json.dumps(f.detail) if f.detail else None,
        ))
    zone = _zones(items, found, zone_own, lines["utc"])
    with transaction(conn):
        conn.execute("DELETE FROM media_place")
        conn.executemany(
            "INSERT INTO media_place(content_id, lat, lon, how, level, gap_min, place_id, city, area, region, country,"
            " cc, detail) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            rows_out,
        )
        for cid, (values, offset, own) in zone.items():
            conn.execute(f"UPDATE media SET {', '.join(c + '=?' for c in TIME_COLUMNS)} WHERE content_id=?",
                         [values[c] for c in TIME_COLUMNS] + [cid])
            if offset is None:
                conn.execute("DELETE FROM time_fix WHERE content_id=? AND kind='zone'", (cid,))
            else:
                conn.execute("INSERT OR REPLACE INTO time_fix(content_id, kind, own, shift_min) VALUES (?,?,?,?)",
                             (cid, "zone", json.dumps(own), offset))
        conn.execute("DELETE FROM time_fix WHERE kind='zone' AND content_id NOT IN (SELECT content_id FROM media)")
        set_setting(conn, "places_fingerprint", _fingerprint(conn))
    by_how = Counter(f.how for f in found.values())
    return {"changed": True, "placed": len(found), "borrowed": len(found) - by_how["gps"] - by_how["manual"],
            "by_how": dict(by_how), "zones": sum(1 for v in zone.values() if v[1] is not None)}


def _zones(items: dict, found: dict, zone_own: dict, utc_line) -> dict:
    """{cid: (time values to write, offset or None, own values)} for UTC-only items whose local
    time should change: the offset of the photos with a place in that country around it."""
    donors, times = utc_line
    out = {}
    offsets = {d.cid: items[d.cid]["tz_offset_min"] for d in donors}
    for cid, it in items.items():
        own = zone_own.get(cid) or {c: it[c] for c in TIME_COLUMNS}
        offset = None
        f = found.get(cid)
        if it["time_source"] in UTC_ONLY and it["taken_utc"] and f and f.spot.cc:
            t = _minutes(it["taken_utc"])
            i = bisect_left(times, t)
            near = sorted((donors[k] for k in range(max(0, i - 20), min(len(donors), i + 20))
                           if abs(donors[k].t - t) <= 1440 and donors[k].spot.cc == f.spot.cc
                           and offsets.get(donors[k].cid) is not None), key=lambda d: abs(d.t - t))
            if near:
                offset = offsets[near[0].cid]
        if offset is None:
            if cid in zone_own:
                out[cid] = (own, None, own)                  # back to the file's own values
            continue
        local = _iso(_minutes(it["taken_utc"]) + offset)
        values = {**own, "taken_local": local, "taken_sort": local, "tz_offset_min": offset}
        current = {c: it[c] for c in TIME_COLUMNS} if cid not in zone_own else None
        if cid in zone_own or values != current:
            out[cid] = (values, offset, own)
    return out


# -- set by hand ------------------------------------------------------------------------------------

def set_manual(conn: sqlite3.Connection, cids: list[str], place: dict | None, gaz: Gazetteer | None = None) -> int:
    """Set the place of these items by hand. place: a dict from Gazetteer.find(), {"level": "none"}
    (no place), or None (work it out again)."""
    gaz = gaz or gazetteer()
    if place is None:
        with transaction(conn):
            conn.executemany("DELETE FROM place_manual WHERE content_id=?", [(c,) for c in cids])
    else:
        level = place.get("level")
        if level != "none" and gaz.spot_of(place) is None:
            raise ValueError("unknown place")
        row = (level, int(place["id"]) if level == "town" else None, place.get("area") if level == "area" else None,
               place.get("region") if level == "region" else None, place.get("cc") if level != "none" else None, now())
        with transaction(conn):
            conn.executemany(
                "INSERT OR REPLACE INTO place_manual(content_id, level, place_id, area, region, cc, set_at)"
                " VALUES (?,?,?,?,?,?,?)", [(c, *row) for c in cids])
    update(conn, force=True, gaz=gaz)
    return len(cids)


# -- reading --------------------------------------------------------------------

PRESENT_PLACE = "EXISTS (SELECT 1 FROM files f WHERE f.content_id=mp.content_id AND f.status='present')"


def name_filter(kind: str, value: str) -> tuple[str, str]:
    """The library filter for a name from names_in_library: a big city counts with its districts."""
    if kind == "place" and gazetteer().city_around(int(value)):
        return "city", value
    return (kind if kind in ("place", "area") else "country"), value


def city_sql(place_id: int) -> tuple[str, list]:
    """WHERE for media_place: everything in this big city, also in its districts and suburbs."""
    gaz = gazetteer()
    city = gaz.city_around(place_id)
    if city is None:
        return "place_id=?", [place_id]
    small, big = gaz.districts(city)
    km = 111.2
    return (f"(place_id IN ({','.join(map(str, small))}) OR (cc=? AND lat BETWEEN ? AND ?"
            f" AND (lat-?)*(lat-?)*{km * km} + (lon-?)*(lon-?)*? <= ?"
            f" AND COALESCE(place_id, 0) NOT IN ({','.join(map(str, big or (-1,)))})))",
            [city.cc, city.lat - 0.2, city.lat + 0.2, city.lat, city.lat, city.lon, city.lon,
             (km * math.cos(math.radians(city.lat))) ** 2, gaz.reach_km(city) ** 2])


def city_name(r, home: dict | None) -> str | None:
    """What a trip or event calls the town of this row: the big city it is a district of. Not around
    home: there the districts are what tells the days apart."""
    if not r["city"] or r["place_id"] is None:
        return r["city"]
    gaz = gazetteer()
    town = gaz.by_id.get(r["place_id"])
    if town is None:
        return r["city"]
    city = gaz.city_at(r["lat"] if r["lat"] is not None else town.lat,
                       r["lon"] if r["lon"] is not None else town.lon, town)
    if city is town or (home and home.get("lat") is not None
                        and distance_km(home["lat"], home["lon"], city.lat, city.lon) <= gaz.reach_km(city)):
        return r["city"]
    return city.name


def summary(conn: sqlite3.Connection) -> list[dict]:
    """Countries with their towns, islands and areas, and how many items each has, most first."""
    countries: dict[str, dict] = {}
    for r in conn.execute(
        f"SELECT mp.cc, mp.country, COUNT(*) AS n, SUM(mp.place_id IS NULL AND mp.area IS NULL) AS vague"
        f" FROM media_place mp WHERE mp.cc IS NOT NULL AND {PRESENT_PLACE} GROUP BY mp.cc ORDER BY n DESC"
    ):
        countries[r["cc"]] = {"cc": r["cc"], "name": r["country"], "count": r["n"], "towns": [], "areas": [],
                              "vague": r["vague"]}
    for r in conn.execute(
        f"SELECT mp.cc, mp.place_id, mp.city, mp.region, COUNT(*) AS n,"
        f" AVG(mp.lat) AS lat, AVG(mp.lon) AS lon, SUM(mp.how NOT IN ('gps', 'manual')) AS borrowed"
        f" FROM media_place mp WHERE mp.place_id IS NOT NULL AND {PRESENT_PLACE}"
        f" GROUP BY mp.cc, mp.place_id ORDER BY n DESC"
    ):
        if r["cc"] in countries:
            countries[r["cc"]]["towns"].append({
                "id": r["place_id"], "name": r["city"], "region": r["region"], "count": r["n"],
                "lat": round(r["lat"], 4), "lon": round(r["lon"], 4), "borrowed": r["borrowed"]})
    for r in conn.execute(
        f"SELECT mp.cc, mp.area, COUNT(*) AS n FROM media_place mp WHERE mp.area IS NOT NULL AND {PRESENT_PLACE}"
        f" GROUP BY mp.cc, mp.area ORDER BY n DESC"
    ):
        if r["cc"] in countries:
            countries[r["cc"]]["areas"].append({"name": r["area"], "count": r["n"]})
    return list(countries.values())


POINT_GRID = 4                                   # photos within about 10 m share one map point
POINT_GRID_BIG = 3                               # about 100 m, when a library still has more points than:
POINT_MAX = 60_000
POINT_IDS = 5                                    # ids a shared point carries (the globe shows at most 5)


def points(conn: sqlite3.Connection, filters_sql: str = "1", args: tuple = ()) -> list[list]:
    """Map points, newest first: [lat, lon, id, borrowed, video] for a photo alone at its spot, and
    [lat, lon, id, borrowed, video, n, [more ids]] for n photos at one spot (POINT_GRID; with very
    big libraries POINT_GRID_BIG). Every phone burst and day at home stays one point, which keeps the
    list, the globe and the map light; the counts stay exact. lat/lon is the middle of the photos."""
    rows = conn.execute(
        f"SELECT mp.lat, mp.lon, mp.content_id, mp.how, m.kind FROM media_place mp JOIN media m USING (content_id)"
        f" WHERE mp.lat IS NOT NULL AND {PRESENT_PLACE} AND {filters_sql} ORDER BY m.taken_sort DESC",
        args,
    ).fetchall()
    for grid in (POINT_GRID, POINT_GRID_BIG):
        spots: dict[tuple, list] = {}
        for lat, lon, cid, how, kind in rows:
            borrowed, video = (0 if how in ("gps", "manual") else 1), (1 if kind == "video" else 0)
            key = (round(lat, grid), round(lon, grid), borrowed, video)
            s = spots.get(key)
            if s is None:
                spots[key] = [lat, lon, cid.split(":", 1)[1], borrowed, video, 1, []]
            else:
                s[0] += lat; s[1] += lon; s[5] += 1
                if len(s[6]) < POINT_IDS - 1:
                    s[6].append(cid.split(":", 1)[1])
        if len(spots) <= POINT_MAX:
            break
    out = []
    for s in spots.values():
        s[0], s[1] = round(s[0] / s[5], 5), round(s[1] / s[5], 5)
        out.append(s if s[5] > 1 else s[:5])
    return out


def place_of(conn: sqlite3.Connection, content_id: str) -> dict | None:
    r = conn.execute("SELECT * FROM media_place WHERE content_id=?", (content_id,)).fetchone()
    manual = conn.execute("SELECT level FROM place_manual WHERE content_id=?", (content_id,)).fetchone()
    if r is None:
        return {"how": "none", "manual": True} if manual else None
    return {"lat": r["lat"], "lon": r["lon"], "how": r["how"], "level": r["level"], "gap_min": r["gap_min"],
            "id": r["place_id"], "city": r["city"], "area": r["area"], "region": r["region"],
            "country": r["country"], "cc": r["cc"], "detail": json.loads(r["detail"]) if r["detail"] else None,
            "manual": manual is not None}


def text_of(p: dict | None) -> str | None:
    """'Palma, Mallorca, Spain', 'Somewhere in Spain'."""
    if not p or not p.get("cc"):
        return None
    parts = [p.get("city"), p.get("area"), p.get("region") if not p.get("city") else None, p.get("country")]
    text = ", ".join(dict.fromkeys(x for x in parts if x))
    return text if p.get("city") or p.get("area") or p.get("region") else f"Somewhere in {p.get('country')}"


def names_in_library(conn: sqlite3.Connection, gaz: Gazetteer | None = None) -> dict[str, tuple[str, str]]:
    """Every name a place in the library goes by, lower case -> ('place', id), ('area', name) or ('country', cc)."""
    gaz = gaz or gazetteer()
    out: dict[str, tuple[str, str]] = {}
    own: set[str] = set()
    cities: dict[int, Place] = {}
    for r in conn.execute("SELECT DISTINCT place_id, cc FROM media_place WHERE cc IS NOT NULL"):
        name, other = gaz.countries.get(r["cc"], (r["cc"], ()))
        for n in (name, *other):
            out.setdefault(n.lower(), ("country", r["cc"]))
        p = gaz.by_id.get(r["place_id"]) if r["place_id"] is not None else None
        if p:
            for n in (p.name, *p.other):
                if len(n) >= 3 and not n.isupper():
                    out[n.lower()] = ("place", str(p.id))
                    own.add(n.lower())
            city = gaz.city_at(p.lat, p.lon, p)
            if city is not p:                       # photos in Minato City: "Tokyo" finds them
                cities[city.id] = city
    for city in cities.values():
        for n in (city.name, *city.other):
            if len(n) >= 3 and not n.isupper() and n.lower() not in own:
                out[n.lower()] = ("place", str(city.id))
    areas = {a.name: a for a in gaz.areas}
    for (name,) in conn.execute("SELECT DISTINCT area FROM media_place WHERE area IS NOT NULL"):
        a = areas.get(name)
        for n in (name, *(a.other if a else ())):
            out[n.lower()] = ("area", name)
    return out
