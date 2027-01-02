"""Travel: the trips in the library, worked out from where and when photos were taken.

Home is the town with photos on the most different days (or the one set in Travel → Home). A day
is away when a photo of that day was taken more than HOME_KM from home, or in another country when
only the country is known. Away days in a row make a trip; a day without placed photos in between
does not end it (people do not photograph every day), a day with photos at home does.

Nothing is stored: trips are worked out again from the places each time (a few ms for a large
library), so they follow every new photo, GPS log and place set by hand.
"""

from __future__ import annotations

import json
import sqlite3
from collections import Counter
from datetime import date

from . import db, library, places

HOME_KM = 50.0          # farther than this from home is away
GAP_DAYS = 2            # days without placed photos that still keep a trip together
MIN_ITEMS = 3           # fewer photos than this is not a trip (a single borrowed place, a wrong date)
HOME_SETTING = "travel_home"


def _day(s: str) -> date | None:
    try:
        return date.fromisoformat(s[:10])
    except (TypeError, ValueError):
        return None


def get_home(conn: sqlite3.Connection) -> dict | None:
    """{lat, lon, name, cc, set: True} when set by hand, else the town with photos on the most days."""
    raw = db.get_setting(conn, HOME_SETTING)
    if raw:
        try:
            h = json.loads(raw)
            if isinstance(h.get("lat"), (int, float)) and isinstance(h.get("lon"), (int, float)):
                return {"lat": float(h["lat"]), "lon": float(h["lon"]), "name": str(h.get("name") or ""),
                        "cc": h.get("cc"), "set": True}
        except (ValueError, AttributeError):
            pass
    r = conn.execute(
        f"SELECT mp.place_id, mp.city, mp.cc, mp.country, AVG(mp.lat) AS lat, AVG(mp.lon) AS lon,"
        f" COUNT(DISTINCT substr(m.taken_sort, 1, 10)) AS days"
        f" FROM media_place mp JOIN media m USING (content_id)"
        f" WHERE mp.place_id IS NOT NULL AND mp.lat IS NOT NULL AND mp.how IN ('gps', 'manual')"
        f" AND {library.DATED} AND {library.PRESENT}"
        f" GROUP BY mp.place_id ORDER BY days DESC, COUNT(*) DESC LIMIT 1"
    ).fetchone()
    if r is None:
        return None
    return {"lat": round(r["lat"], 4), "lon": round(r["lon"], 4), "name": r["city"], "cc": r["cc"],
            "country": r["country"], "set": False}


def set_home(conn: sqlite3.Connection, home: dict | None) -> None:
    """A place from /api/places/find ({lat, lon, name, cc}) as home, or None to go back to automatic."""
    if home is None:
        conn.execute("DELETE FROM meta WHERE key=?", ("setting." + HOME_SETTING,))
        return
    try:
        lat, lon = float(home["lat"]), float(home["lon"])
    except (KeyError, TypeError, ValueError):
        raise ValueError("A home needs lat and lon.") from None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError("lat or lon out of range.")
    db.set_setting(conn, HOME_SETTING, json.dumps(
        {"lat": lat, "lon": lon, "name": str(home.get("name") or "")[:120], "cc": home.get("cc")}))


def _rows(conn: sqlite3.Connection):
    """Every dated item in the library (stacked originals left out), with its place if it has one."""
    return conn.execute(
        f"SELECT m.content_id, m.kind, substr(m.taken_sort, 1, 10) AS day, mp.lat, mp.lon, mp.cc, mp.country,"
        f" mp.city, mp.place_id, mp.area, mp.how"
        f" FROM media m LEFT JOIN media_place mp USING (content_id)"
        f" WHERE {library.PRESENT} AND {library.DATED} AND {library.NOT_STACKED}"
        f" ORDER BY m.taken_sort"
    )


def _names(towns: Counter, areas: Counter, countries: list[str], placed: int) -> list[str]:
    """What a trip is called: an island or town most photos are from, up to three towns, or the countries."""
    for c in (areas, towns):
        if c:
            name, n = c.most_common(1)[0]
            if n >= 0.6 * placed:
                return [name]
    if len(countries) == 1:
        best = {t for t, n in towns.most_common(3) if n >= 0.15 * placed}
        top = [t for t in towns if t in best]      # in the order they were visited
        return top if len(top) >= 2 else countries
    return countries[:3]


def _day_summary(d: date, info: dict) -> dict:
    """One day of a trip, for the phone's day-by-day view: the towns of its photos (most first), photos, videos."""
    towns = Counter(r["city"] for r in info["items"] if r["city"])
    return {"day": d.isoformat(), "towns": [t for t, _ in towns.most_common(3)],
            "photos": sum(1 for r in info["items"] if r["kind"] == "photo"),
            "videos": sum(1 for r in info["items"] if r["kind"] == "video")}


def _title(names: list[str]) -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def trips(conn: sqlite3.Connection, home: dict | None = None) -> dict:
    """{"home": ..., "trips": [...newest first]}. Each trip: id, start, end, days, photos, videos,
    title (and names, to join in the language in use), countries [{cc, name}], towns [{name, count, lat, lon}], km (farthest from home),
    lat/lon/bbox of where it went, cover (up to 4 item ids), per_day [{day, towns, photos, videos}]
    (only the days with photos)."""
    home = home if home is not None else get_home(conn)
    if home is None:
        return {"home": None, "trips": []}
    hlat, hlon, hcc = home["lat"], home["lon"], home.get("cc")
    days: dict[date, dict] = {}
    for r in _rows(conn):
        d = _day(r["day"])
        if d is None:
            continue
        day = days.setdefault(d, {"items": [], "away": [], "home": False})
        day["items"].append(r)
        if r["cc"] is None:
            continue
        if r["lat"] is not None:
            km = places.distance_km(hlat, hlon, r["lat"], r["lon"])
            if km > HOME_KM:
                day["away"].append((r, km))
            else:
                day["home"] = True
        elif hcc and r["cc"] != hcc:
            day["away"].append((r, None))
    groups: list[list[date]] = []
    last: date | None = None
    for d in sorted(days):
        info = days[d]
        if info["away"]:
            # A day photographed at home in between ends the trip, as does a long gap.
            if last is not None and groups and (d - last).days <= GAP_DAYS + 1 and not any(
                    days.get(date.fromordinal(o), {}).get("home") and not days[date.fromordinal(o)]["away"]
                    for o in range(last.toordinal() + 1, d.toordinal())):
                groups[-1].append(d)
            else:
                groups.append([d])
            last = d
    out = []
    for g in groups:
        items = [r for d in g for r in days[d]["items"]]
        if len(items) < MIN_ITEMS:
            continue
        away = [(r, km) for d in g for r, km in days[d]["away"]]
        towns: Counter = Counter()
        cities: Counter = Counter()          # for the title: districts count for their city
        where: dict[str, list] = {}
        areas: Counter = Counter()
        countries: dict[str, str] = {}
        for r, _ in away:
            countries.setdefault(r["cc"], r["country"])
            if r["area"]:
                areas[r["area"]] += 1
            if r["city"]:
                towns[r["city"]] += 1
                cities[places.city_name(r, home)] += 1
                if r["lat"] is not None:
                    where.setdefault(r["city"], []).append((r["lat"], r["lon"]))
        pts = [(r["lat"], r["lon"]) for r, _ in away if r["lat"] is not None]
        kms = [km for _, km in away if km is not None]
        photos = [r for r, _ in away if r["kind"] == "photo"] or [r for r, _ in away]
        step = max(1, len(photos) // 4)
        cover = [r["content_id"].split(":", 1)[-1] for r in photos[::step][:4]]
        names = [countries[c] for c in sorted(countries, key=lambda c: -sum(1 for r, _ in away if r["cc"] == c))]
        trip = {
            "id": g[0].isoformat(), "start": g[0].isoformat(), "end": g[-1].isoformat(),
            "days": (g[-1] - g[0]).days + 1,
            "photos": sum(1 for r in items if r["kind"] == "photo"),
            "videos": sum(1 for r in items if r["kind"] == "video"),
            "names": _names(cities, areas, names, len(away)),
            "countries": [{"cc": c, "name": countries[c]} for c in sorted(countries, key=lambda c: names.index(countries[c]))],
            "towns": [{"name": t, "count": n,
                       "lat": round(sum(p[0] for p in where.get(t, [])) / len(where[t]), 4) if where.get(t) else None,
                       "lon": round(sum(p[1] for p in where.get(t, [])) / len(where[t]), 4) if where.get(t) else None}
                      for t, n in towns.most_common(8)],
            "km": round(max(kms)) if kms else None,
            "cover": cover,
            "per_day": [_day_summary(d, days[d]) for d in g],
        }
        if pts:
            trip["lat"] = round(sum(p[0] for p in pts) / len(pts), 4)
            trip["lon"] = round(sum(p[1] for p in pts) / len(pts), 4)
            trip["bbox"] = [round(min(p[0] for p in pts), 4), round(min(p[1] for p in pts), 4),
                            round(max(p[0] for p in pts), 4), round(max(p[1] for p in pts), 4)]
        trip["title"] = _title(trip["names"])
        out.append(trip)
    out.reverse()
    return {"home": home, "trips": out}
