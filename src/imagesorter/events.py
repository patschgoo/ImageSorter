"""Events: the library sorted into trips, days out, celebrations and times at home, by itself.

- **Trips** come from Travel (trips.py): days in a row away from home. A trip of one day is a
  **day out**.
- The other photos are cut where more than GAP_HOURS pass without a photo. A run with at least
  MIN_ITEMS photos and videos is an event: a **day out** when most of its placed photos are more
  than OUT_KM from home, else **at home**.
- An event becomes a **celebration** (birthday, Christmas, wedding, New Year's Eve, Halloween, a
  party) when enough of its photos look like one to smart search (the picture vectors against a
  few descriptions, as kinds.py does), or when the descriptions of photos and videos say so (tags).
  Christmas, New Year's Eve and Halloween only count near their dates.
- People are the named people (People) seen most often in the event.

Each event has its **best shots** (quality.py): bursts count as one photo (their best), then the
best photo of each moment (photos with no more than MOMENT_MIN minutes between them; days on a
trip), then the next best ones, up to about one in ten.

Nothing is stored but what the user changed (table event_hand: a name, hidden, the album it was
kept as); events are worked out again when the library changes (cached in Events).
"""

from __future__ import annotations

import base64
import json
import logging
import sqlite3
import threading
import time
from collections import Counter
from datetime import date, datetime

import numpy as np

from imagesorter import library, places, quality, trips
from imagesorter.db import get_setting, set_setting, transaction

log = logging.getLogger(__name__)

GAP_HOURS = 3.0         # longer without a photo ends an event
MIN_ITEMS = 12          # fewer photos and videos than this is not an event (at home or nearby)
MIN_ITEMS_OCCASION = 6  # ... unless it is clearly a celebration
OUT_KM = 3.0            # farther than this from home is a day out
MOMENT_MIN = 30         # minutes between two moments of an event
NAME_MAX = 80
NOT_EVENTS = ("screenshot", "screen_recording", "download")

KINDS = ("trip", "out", "party", "home")

# Smart search descriptions of celebrations. A photo counts for one when its best description
# beats the plain ones (OTHER) by OCCASION_MARGIN.
OCCASIONS = {
    "birthday": ["a birthday party", "a birthday cake with lit candles", "a child blowing out birthday candles",
                 "people singing happy birthday", "birthday presents and balloons"],
    "christmas": ["a christmas tree with lights", "christmas presents under the tree", "a family at christmas",
                  "christmas dinner", "christmas decorations"],
    "wedding": ["a wedding", "a bride in a white wedding dress", "a bride and groom", "a wedding ceremony",
                "a wedding cake"],
    "new_year": ["new year's eve fireworks", "people celebrating new year with sparklers", "a midnight toast with champagne"],
    "halloween": ["halloween costumes", "a carved halloween pumpkin", "children trick or treating"],
    "party": ["a party with friends", "people dancing at a party", "a garden party", "a party with drinks and music"],
}
OTHER = ["a photo of people", "a family photo", "a photo of a landscape", "a photo of a city street",
         "a photo of food on a table", "a photo of a room", "children playing", "a photo of an animal",
         "a selfie", "a group of people outdoors"]
OCCASION_MARGIN = 0.015
OCCASION_SHARE = 0.2    # at least this share of the photos with vectors (and 3) must look like it
TAG_WORDS = {
    "birthday": ("birthday", "geburtstag", "anniversaire", "cumpleaños", "compleanno", "verjaardag",
                 "birthday cake", "candles"),
    "christmas": ("christmas", "weihnachten", "christmas tree", "weihnachtsbaum", "noël", "navidad", "natale", "kerst"),
    "wedding": ("wedding", "hochzeit", "bride", "braut", "mariage", "boda", "matrimonio", "bruiloft"),
    "new_year": ("new year", "silvester", "fireworks", "feuerwerk"),
    "halloween": ("halloween", "pumpkin", "kürbis"),
    "party": ("party", "feier", "celebration", "fête", "fiesta", "festa", "feest"),
}
# Only near these days (month, day, days before, days after).
SEASON = {"christmas": (12, 24, 14, 12), "new_year": (12, 31, 1, 1), "halloween": (10, 31, 6, 2)}
OCCASION_TITLE = {"birthday": "Birthday", "christmas": "Christmas", "wedding": "Wedding",
                  "new_year": "New Year's Eve", "halloween": "Halloween", "party": "Party"}


def _when(s: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat(s[:19])
    except (TypeError, ValueError):
        return None


def _hex(cid: str) -> str:
    return cid.split(":", 1)[-1]


def _in_season(occ: str, d: date) -> bool:
    if occ not in SEASON:
        return True
    m, day, before, after = SEASON[occ]
    for year in (d.year - 1, d.year, d.year + 1):
        try:
            center = date(year, m, day)
        except ValueError:
            continue
        delta = (d - center).days
        if -before <= delta <= after:
            return True
    return False


# -- the photos -----------------------------------------------------------------------------------

def _rows(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """Every dated photo and video that can be in an event, oldest first."""
    return conn.execute(
        f"SELECT m.content_id, m.kind, m.taken_sort, mp.lat, mp.lon, mp.place_id, mp.city, mp.area, mp.country, mp.cc,"
        f" q.score, bh.pick"
        f" FROM media m LEFT JOIN media_place mp USING (content_id)"
        f" LEFT JOIN media_quality q USING (content_id) LEFT JOIN best_hand bh USING (content_id)"
        f" LEFT JOIN media_kind k ON k.content_id = m.content_id"
        f" WHERE {library.PRESENT} AND {library.DATED} AND {library.NOT_STACKED}"
        f" AND (k.origin IS NULL OR k.origin NOT IN ({','.join('?' * len(NOT_EVENTS))}))"
        f" ORDER BY m.taken_sort, m.content_id", NOT_EVENTS).fetchall()


def _prompt_vectors(conn: sqlite3.Connection) -> tuple[np.ndarray, list[str], int] | None:
    """(matrix of every description, the occasion of each row or "" for OTHER, model id), kept in
    the index once worked out; None without smart search."""
    from imagesorter.ai import models as ai_models
    from imagesorter.db import data_dir_of
    from imagesorter.stages import visual

    spec = visual.active_model(conn)
    if not ai_models.is_ready(data_dir_of(conn), spec):
        return None
    labels = [k for k, ps in OCCASIONS.items() for _ in ps] + [""] * len(OTHER)
    texts = [p for ps in OCCASIONS.values() for p in ps] + OTHER
    key = f"event_prompts_{spec.id}"
    stored = get_setting(conn, key)
    if stored:
        try:
            data = json.loads(stored)
            if data.get("texts") == texts:
                mat = np.frombuffer(base64.b64decode(data["vectors"]), dtype=np.float16).astype(np.float32)
                return mat.reshape(len(texts), -1), labels, spec.id
        except (ValueError, KeyError, TypeError):
            pass
    try:
        mat = visual.embedder_for(conn).embed_texts(texts).astype(np.float32)
    except Exception as e:   # noqa: BLE001 - smart search not usable: no celebrations from the picture
        log.info("celebrations from the picture skipped: %s", e)
        return None
    with transaction(conn):
        set_setting(conn, key, json.dumps({"texts": texts, "vectors": base64.b64encode(mat.astype(np.float16).tobytes()).decode()}))
    return mat, labels, spec.id


def _looks_like(conn: sqlite3.Connection, cids: list[str]) -> dict[str, str]:
    """content_id -> occasion, for the photos that clearly look like one."""
    pv = _prompt_vectors(conn)
    if pv is None or not cids:
        return {}
    mat, labels, model = pv
    other = np.array([lab == "" for lab in labels])
    out: dict[str, str] = {}
    for i in range(0, len(cids), 500):
        chunk = cids[i:i + 500]
        rows = conn.execute(
            f"SELECT content_id, vec FROM vectors WHERE model=? AND t < 0 AND content_id IN ({','.join('?' * len(chunk))})",
            [model, *chunk]).fetchall()
        if not rows:
            continue
        vecs = np.frombuffer(b"".join(r[1] for r in rows), dtype=np.float16).reshape(len(rows), -1).astype(np.float32)
        if vecs.shape[1] != mat.shape[1]:
            return {}
        vecs /= np.maximum(np.linalg.norm(vecs, axis=1, keepdims=True), 1e-6)
        s = vecs @ mat.T
        base = s[:, other].max(axis=1)
        s[:, other] = -1
        best = s.argmax(axis=1)
        for r, b, top, plain in zip(rows, best, s.max(axis=1), base, strict=True):
            if top - plain >= OCCASION_MARGIN:
                out[r[0]] = labels[int(b)]
    return out


def _tagged(conn: sqlite3.Connection, cids: list[str]) -> dict[str, str]:
    """content_id -> occasion from the tags of the descriptions (understand step)."""
    out: dict[str, str] = {}
    words = {w: occ for occ, ws in TAG_WORDS.items() for w in ws}
    for i in range(0, len(cids), 500):
        chunk = cids[i:i + 500]
        for cid, tag in conn.execute(
                f"SELECT content_id, tag FROM media_tags WHERE content_id IN ({','.join('?' * len(chunk))})", chunk):
            occ = words.get(str(tag).lower().strip())
            if occ and (cid not in out or out[cid] == "party"):
                out[cid] = occ
    return out


def _people(conn: sqlite3.Connection, cids: list[str]) -> dict[str, list[int]]:
    """content_id -> person ids of named, shown people in it."""
    out: dict[str, list[int]] = {}
    for i in range(0, len(cids), 500):
        chunk = cids[i:i + 500]
        for cid, pid in conn.execute(
                f"SELECT DISTINCT f.content_id, f.person_id FROM faces f JOIN persons p ON p.person_id=f.person_id"
                f" WHERE p.name IS NOT NULL AND p.name<>'' AND p.hidden=0 AND f.content_id IN ({','.join('?' * len(chunk))})",
                chunk):
            out.setdefault(cid, []).append(pid)
    return out


# -- grouping -------------------------------------------------------------------------------------

def _runs(rows: list[sqlite3.Row], gap_hours: float) -> list[list[sqlite3.Row]]:
    out: list[list[sqlite3.Row]] = []
    last = None
    for r in rows:
        t = _when(r["taken_sort"])
        if t is None:
            continue
        if last is None or (t - last).total_seconds() > gap_hours * 3600:
            out.append([])
        out[-1].append(r)
        last = t
    return out


def _occasion(items: list[sqlite3.Row], looks: dict[str, str], tags: dict[str, str]) -> str | None:
    d = _when(items[0]["taken_sort"]).date()
    votes: Counter = Counter()
    with_vec = 0
    for r in items:
        cid = r["content_id"]
        if cid in looks:
            votes[looks[cid]] += 1
        if cid in tags:
            votes[tags[cid]] += 2       # a description that names it is surer than a look
        with_vec += 1
    need = max(3, OCCASION_SHARE * with_vec)
    for occ, n in votes.most_common():
        if occ != "party" and n >= need and _in_season(occ, d):
            return occ
    if votes.get("party", 0) + sum(n for o, n in votes.items() if o != "party") >= need * 1.5:
        return "party"
    return None


def _names(people_of: dict[str, list[int]], items: list[sqlite3.Row], names: dict[int, str]) -> list[str]:
    seen: Counter = Counter()
    with_faces = 0
    for r in items:
        ps = people_of.get(r["content_id"])
        if ps:
            with_faces += 1
            seen.update(ps)
    need = max(2, 0.1 * with_faces)
    return [names[p] for p, n in seen.most_common(4) if n >= need and p in names]


def _where(items: list[sqlite3.Row], home: dict | None) -> tuple[str | None, str | None, float | None]:
    """(town or area most photos are from, country, median km from home)."""
    placed = [r for r in items if r["lat"] is not None]
    towns = Counter(r["area"] or places.city_name(r, home) for r in items if r["area"] or r["city"])
    country = Counter(r["country"] for r in items if r["country"]).most_common(1)
    km = None
    if home and placed:
        ds = sorted(places.distance_km(home["lat"], home["lon"], r["lat"], r["lon"]) for r in placed)
        km = ds[len(ds) // 2]
    return (towns.most_common(1)[0][0] if towns else None, country[0][0] if country else None, km)


def _title(kind: str, occasion: str | None, people: list[str], town: str | None) -> str:
    """The English title (the app translates the words, never the names)."""
    who = ""
    if people:
        who = people[0] if len(people) == 1 else f"{', '.join(people[:-1])} and {people[-1]}"
    if occasion:
        t = OCCASION_TITLE[occasion]
        return f"{t} with {who}" if who else (f"{t} in {town}" if town and kind == "out" else t)
    if kind == "out":
        return town or "Day out"
    return f"At home with {who}" if who else "At home"


def find(conn: sqlite3.Connection) -> list[dict]:
    """Every event, newest first, with its photos (content ids, oldest first) under "_items"."""
    rows = _rows(conn)
    if not rows:
        return []
    home = trips.get_home(conn)
    tr = trips.trips(conn, home)["trips"] if home else []
    trip_days: dict[str, dict] = {}
    for t in tr:
        d0, d1 = date.fromisoformat(t["start"]), date.fromisoformat(t["end"])
        for o in range(d0.toordinal(), d1.toordinal() + 1):
            trip_days[date.fromordinal(o).isoformat()] = t
    by_trip: dict[str, list[sqlite3.Row]] = {}
    rest: list[sqlite3.Row] = []
    for r in rows:
        t = trip_days.get(r["taken_sort"][:10])
        if t is not None:
            by_trip.setdefault(t["id"], []).append(r)
        else:
            rest.append(r)
    runs = [g for g in _runs(rest, GAP_HOURS) if len(g) >= MIN_ITEMS_OCCASION]
    cids = [r["content_id"] for g in runs for r in g]
    every = cids + [r["content_id"] for g in by_trip.values() for r in g]
    looks = _looks_like(conn, [r["content_id"] for g in runs for r in g if r["kind"] == "photo"])
    tags = _tagged(conn, cids)
    people_of = _people(conn, every)
    pnames = {r[0]: r[1] for r in conn.execute("SELECT person_id, name FROM persons WHERE name IS NOT NULL")}

    out = []
    for t in tr:
        items = by_trip.get(t["id"])
        if not items:
            continue
        people = _names(people_of, items, pnames)
        out.append({"kind": "trip" if t["days"] > 1 else "out", "occasion": None, "title": t["title"],
                    "names": t["names"], "town": t["towns"][0]["name"] if t["towns"] else None,
                    "country": t["countries"][0]["name"] if t["countries"] else None, "km": t["km"],
                    "trip": t["id"], "people": people, "_items": items})
    for g in runs:
        occ = _occasion(g, looks, tags)
        if len(g) < MIN_ITEMS and not occ:
            continue
        town, country, km = _where(g, home)
        kind = "party" if occ else ("out" if km is not None and km > OUT_KM else "home")
        people = _names(people_of, g, pnames)
        out.append({"kind": kind, "occasion": occ, "title": _title("out" if km is not None and km > OUT_KM else kind,
                                                                     occ, people, town),
                    "names": None, "town": town, "country": country, "km": round(km) if km is not None else None,
                    "trip": None, "people": people, "_items": g})
    for e in out:
        items = e.pop("_items")
        e["_items"] = [r["content_id"] for r in items]
        e["_rows"] = items
        e["start"] = items[0]["taken_sort"][:19]
        e["end"] = items[-1]["taken_sort"][:19]
        e["days"] = (date.fromisoformat(e["end"][:10]) - date.fromisoformat(e["start"][:10])).days + 1
        e["photos"] = sum(1 for r in items if r["kind"] == "photo")
        e["videos"] = sum(1 for r in items if r["kind"] == "video")
        e["id"] = f"{e['start'][:10]}-{_hex(items[0]['content_id'])[:8]}"
    _apply_hand(conn, out)
    out.sort(key=lambda e: e["start"], reverse=True)
    return out


def _apply_hand(conn: sqlite3.Connection, events: list[dict]) -> None:
    hand = {r["anchor"]: r for r in conn.execute("SELECT anchor, name, hidden, album_id FROM event_hand")}
    for e in events:
        e["hidden"] = False
        e["album"] = None
        e["named"] = False
        if not hand:
            continue
        for cid in e["_items"]:
            h = hand.get(cid)
            if h is None:
                continue
            if h["name"]:
                e["title"] = h["name"]
                e["named"] = True
            e["hidden"] = bool(h["hidden"])
            e["album"] = h["album_id"]
            e["anchor"] = cid
            break


# -- best shots -----------------------------------------------------------------------------------

def _moments(rows: list[sqlite3.Row], by_day: bool) -> list[list[sqlite3.Row]]:
    if by_day:
        out: list[list[sqlite3.Row]] = []
        for r in rows:
            if not out or out[-1][0]["taken_sort"][:10] != r["taken_sort"][:10]:
                out.append([])
            out[-1].append(r)
        return out
    return _runs(rows, MOMENT_MIN / 60)


def best_shots(rows: list[sqlite3.Row], bursts: dict[str, int], burst_best: dict[int, str],
               by_day: bool) -> list[str]:
    """The best shots of an event (content ids, oldest first): one per burst at most, the best of each
    moment first, then the best of the rest, about one photo in ten (4 to 30)."""
    cands = []
    for r in rows:
        if r["kind"] != "photo" or r["score"] is None or r["pick"] == -1:
            continue
        b = bursts.get(r["content_id"])
        if b is not None and burst_best.get(b) != r["content_id"]:
            continue
        cands.append(r)
    if not cands:
        return []
    shown = sum(1 for r in rows if bursts.get(r["content_id"]) is None or burst_best.get(bursts[r["content_id"]]) == r["content_id"])
    want = max(4, min(30, round(shown / 10)))
    key = (lambda r: (r["pick"] == 1, r["score"]))
    picked: list[sqlite3.Row] = []
    ids = {r["content_id"] for r in cands}
    for m in sorted(_moments(rows, by_day), key=lambda m: -len(m)):
        mine = [r for r in m if r["content_id"] in ids]
        if mine and len(picked) < want:
            top = max(mine, key=key)
            if top["score"] >= 35 or top["pick"] == 1:
                picked.append(top)
    have = {r["content_id"] for r in picked}
    for r in sorted(cands, key=key, reverse=True):
        if len(picked) >= want:
            break
        if r["content_id"] not in have and (r["score"] >= 50 or r["pick"] == 1):
            picked.append(r)
            have.add(r["content_id"])
    if not picked:
        picked = [max(cands, key=key)]
    return [r["content_id"] for r in sorted(picked, key=lambda r: r["taken_sort"])]


def _bursts(series: list[dict]) -> tuple[dict[str, int], dict[int, str]]:
    bursts: dict[str, int] = {}
    best: dict[int, str] = {}
    for k, g in enumerate(series):
        for x in g["items"]:
            bursts["c1:" + x] = k
        best[k] = "c1:" + g["best"]
    return bursts, best


# -- the cache and what the app shows ---------------------------------------------------------------

class Events:
    """Events are worked out on request and kept until the library changes."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._key = None
        self._events: list[dict] | None = None
        self._at = 0.0

    @staticmethod
    def _signature(conn: sqlite3.Connection) -> tuple:
        return tuple(conn.execute(
            "SELECT (SELECT COUNT(*) FROM files WHERE status='present'), (SELECT COALESCE(MAX(updated_at), 0) FROM files),"
            " (SELECT COUNT(*) || ':' || COALESCE(SUM(score), 0) FROM media_quality),"
            " (SELECT COUNT(*) || ':' || COALESCE(MAX(set_at), 0) FROM best_hand),"
            " (SELECT COUNT(*) || ':' || COALESCE(MAX(set_at), 0) FROM event_hand),"
            " (SELECT COUNT(*) FROM media_place), (SELECT COUNT(*) FROM vectors WHERE t < 0),"
            " (SELECT COUNT(*) || ':' || COALESCE(SUM(person_id), 0) FROM faces),"
            " (SELECT group_concat(person_id || name) FROM persons WHERE name IS NOT NULL),"
            " (SELECT COUNT(*) FROM media_tags), (SELECT value FROM meta WHERE key='setting.' || ?)",
            (trips.HOME_SETTING,)).fetchone())

    def forget(self) -> None:
        with self._lock:
            self._events = None

    def all(self, conn: sqlite3.Connection, series: list[dict]) -> list[dict]:
        key = self._signature(conn)
        with self._lock:
            if self._events is not None and key == self._key and time.time() - self._at < 3600:
                return self._events
        t0 = time.time()
        events = find(conn)
        bursts, burst_best = _bursts(series)
        for e in events:
            e["_bursts"] = (bursts, burst_best)
            e["best"] = best_shots(e["_rows"], bursts, burst_best, by_day=e["kind"] == "trip")
            scored = [r for r in e["_rows"] if r["score"] is not None]
            e["cover"] = (max((r for r in scored if r["content_id"] in set(e["best"])), key=lambda r: r["score"],
                              default=None) or e["_rows"][len(e["_rows"]) // 2])["content_id"]
        log.info("events: %d in %.2f s", len(events), time.time() - t0)
        with self._lock:
            self._key, self._events, self._at = key, events, time.time()
        return events


def summary(e: dict) -> dict:
    """An event for the list."""
    return {"id": e["id"], "kind": e["kind"], "occasion": e["occasion"], "title": e["title"], "named": e["named"],
            "names": e["names"], "people": e["people"], "town": e["town"], "country": e["country"], "km": e["km"],
            "start": e["start"], "end": e["end"], "days": e["days"], "photos": e["photos"], "videos": e["videos"],
            "cover": _hex(e["cover"]), "best": len(e["best"]), "trip": e["trip"], "album": e["album"],
            "hidden": e["hidden"]}


def detail(conn: sqlite3.Connection, e: dict) -> dict:
    """An event with its best shots and its photos by moment; a burst is one item with its count."""
    bursts, burst_best = e["_bursts"]
    best = set(e["best"])
    size: Counter = Counter(bursts[c] for c in e["_items"] if c in bursts)
    rep: dict[int, str] = {}                  # what stands for each burst: its best, or its first photo here
    for c in e["_items"]:
        b = bursts.get(c)
        if b is not None and b not in rep:
            rep[b] = burst_best[b] if burst_best.get(b) in set(e["_items"]) else c
    shown = [r for r in e["_rows"] if bursts.get(r["content_id"]) is None or rep[bursts[r["content_id"]]] == r["content_id"]]
    tiles = library.tiles_for(conn, [r["content_id"] for r in shown])
    moments = []
    for m in _moments(shown, by_day=e["kind"] == "trip"):
        towns = Counter(r["city"] for r in m if r["city"])
        items = []
        for r in m:
            t = tiles.get(r["content_id"])
            if t is None:
                continue
            b = bursts.get(r["content_id"])
            items.append({**t, "score": r["score"], "best": r["content_id"] in best,
                          "burst": size[b] if b is not None and size[b] > 1 else 0})
        if items:
            moments.append({"start": m[0]["taken_sort"][:19], "end": m[-1]["taken_sort"][:19],
                             "towns": [x for x, _ in towns.most_common(3)], "items": items})
    best_tiles = library.tiles_for(conn, e["best"])
    score = {r["content_id"]: r["score"] for r in e["_rows"]}
    return {**summary(e), "moments": moments,
            "best_items": [{**best_tiles[c], "score": score.get(c)} for c in e["best"] if c in best_tiles]}


def burst(conn: sqlite3.Connection, series: list[dict], cid: str) -> dict | None:
    """The burst a photo is in: its photos (oldest first) with their scores and which one is best."""
    for g in series:
        if _hex(cid) in g["items"]:
            ids = ["c1:" + x for x in g["items"]]
            tiles = library.tiles_for(conn, ids)
            rows = {r["content_id"]: r for r in conn.execute(
                f"SELECT q.content_id, {quality.COLUMNS}, bh.pick FROM media_quality q LEFT JOIN best_hand bh USING (content_id)"
                f" WHERE q.content_id IN ({','.join('?' * len(ids))})", ids)}
            items = []
            for c in ids:
                if c not in tiles:
                    continue
                r = rows.get(c)
                items.append({**tiles[c], "score": r["score"] if r else None, "pick": (r["pick"] or 0) if r else 0,
                              "why": quality.weak_point(r) if r else None})
            items.sort(key=lambda x: x["taken"] or "")
            return {"items": items, "best": g["best"], "seconds": _span(items)}
    return None


def _span(items: list[dict]) -> float | None:
    ts = [t for t in (_when(x["taken"]) for x in items) if t is not None]
    return (max(ts) - min(ts)).total_seconds() if len(ts) > 1 else None


def find_event(events: list[dict], event_id: str) -> dict | None:
    for e in events:
        if e["id"] == event_id:
            return e
    return None


def rename(conn: sqlite3.Connection, e: dict, name: str | None) -> None:
    name = " ".join(str(name or "").split())[:NAME_MAX] or None
    _hand(conn, e, name=name)


def hide(conn: sqlite3.Connection, e: dict, hidden: bool) -> None:
    _hand(conn, e, hidden=int(hidden))


def keep_as_album(conn: sqlite3.Connection, e: dict) -> int:
    """Turn the event into a normal album (or add new photos to the one it was kept as)."""
    from imagesorter import albums

    album_id = e.get("album")
    if album_id and conn.execute("SELECT 1 FROM albums WHERE album_id=?", (album_id,)).fetchone() is None:
        album_id = None
    if not album_id:
        album_id = albums.create(conn, f"{e['title']} ({e['start'][:10]})" if not e["named"] else e["title"])
    albums.add(conn, album_id, e["_items"])
    _hand(conn, e, album_id=album_id)
    return album_id


def _hand(conn: sqlite3.Connection, e: dict, **change) -> None:
    anchor = e.get("anchor") or e["_items"][0]
    with transaction(conn):
        r = conn.execute("SELECT name, hidden, album_id FROM event_hand WHERE anchor=?", (anchor,)).fetchone()
        cur = {"name": r["name"], "hidden": r["hidden"], "album_id": r["album_id"]} if r else \
            {"name": None, "hidden": 0, "album_id": None}
        cur.update(change)
        conn.execute("INSERT OR REPLACE INTO event_hand(anchor, name, hidden, album_id, set_at) VALUES (?,?,?,?,?)",
                     (anchor, cur["name"], cur["hidden"], cur["album_id"], time.time()))


def counts(events: list[dict]) -> dict:
    c = Counter(e["kind"] for e in events if not e["hidden"])
    return {k: c.get(k, 0) for k in KINDS}

