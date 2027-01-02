"""Events (trips, days out, celebrations, at home) and best shots (the quality step)."""

from __future__ import annotations

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFilter
from test_app import call, server  # noqa: F401 - the server fixture
from test_places import media

from imagesorter import dupes, events, places, quality

MUNICH = (48.1372, 11.5756)
STARNBERG = (47.9990, 11.3400)     # about 25 km away
LISBON = (38.7108, -9.1365)


@pytest.fixture(scope="module")
def gaz():
    return places.gazetteer()


# -- the quality step -----------------------------------------------------------------------------

def _scene(seed: int = 1) -> Image.Image:
    rng = np.random.default_rng(seed)
    img = Image.new("RGB", (900, 600), (110, 130, 150))
    d = ImageDraw.Draw(img)
    for _ in range(120):
        x, y = rng.integers(0, 900), rng.integers(0, 600)
        c = tuple(int(v) for v in rng.integers(0, 255, 3))
        d.rectangle([x, y, x + rng.integers(5, 60), y + rng.integers(5, 60)], fill=c)
    return img


def _row(m: dict) -> dict:
    return {"sharp": m["sharp"], "bright": m["bright"], "clip_hi": m["clip_hi"], "clip_lo": m["clip_lo"],
            "contrast": m["contrast"], "faces": 0, "face_sharp": None, "eyes": None, "frontal": None, "cut": 0}


def test_sharp_and_well_lit_scores_higher():
    sharp = quality.measure(_scene())
    blurred = quality.measure(_scene().filter(ImageFilter.GaussianBlur(4)))
    dark = quality.measure(Image.eval(_scene(), lambda v: v // 8))
    burnt = quality.measure(Image.eval(_scene(), lambda v: min(255, v * 4)))
    s = {k: quality.score(_row(m)) for k, m in (("sharp", sharp), ("blurred", blurred), ("dark", dark), ("burnt", burnt))}
    assert s["sharp"] > 80 and s["sharp"] > s["blurred"] + 30 and s["sharp"] > s["dark"] + 20 and s["sharp"] > s["burnt"] + 20
    assert quality.weak_point(_row(blurred)) == "Blurred"
    assert quality.weak_point(_row(dark)) == "Too dark"
    assert quality.weak_point(_row(sharp)) is None


def test_faces_count_in_the_score():
    base = {"sharp": 500.0, "bright": 120.0, "clip_hi": 0.0, "clip_lo": 0.0, "contrast": 50.0, "faces": 2,
            "face_sharp": 300.0, "eyes": 1.0, "frontal": 0.9, "cut": 0}
    closed = {**base, "eyes": 0.0}
    away = {**base, "frontal": 0.0}
    assert quality.score(base) > quality.score(closed) and quality.score(base) > quality.score(away)
    assert quality.burst_key(base) - quality.burst_key(closed) > quality.score(base) / 100 - quality.score(closed) / 100
    assert quality.weak_point(closed) == "Eyes closed" and quality.weak_point(away) == "Turned away"


# -- events ---------------------------------------------------------------------------------------

def _shots(conn, prefix, day, start_h, n, where, minutes=5, score=60):
    cids = []
    for i in range(n):
        h, m = divmod(start_h * 60 + i * minutes, 60)
        cid = f"c1:{prefix}{i:04d}".ljust(35, "0")
        media(conn, cid, f"{day}T{h:02d}:{m:02d}:00", "camera", *where)
        conn.execute("INSERT INTO media_quality(content_id, sharp, bright, clip_hi, clip_lo, contrast, faces, score)"
                     " VALUES (?,?,?,?,?,?,0,?)", (cid, 300.0, 120.0, 0, 0, 50.0, score + (i * 7) % 30))
        cids.append(cid)
    return cids


def _library(conn, gaz):
    for d in ("2024-01-10", "2024-02-11", "2024-03-12", "2024-04-13", "2024-05-14"):
        _shots(conn, f"a{d[5:7]}", d, 9, 2, MUNICH)                     # home: photos on many days
    party = _shots(conn, "b0", "2024-06-01", 14, 20, MUNICH, minutes=10)     # an afternoon at home
    out = _shots(conn, "c0", "2024-06-08", 10, 15, STARNBERG, minutes=12)    # a day by the lake
    trip = _shots(conn, "d0", "2024-07-01", 10, 10, LISBON, minutes=30)      # Lisbon, two days
    trip += _shots(conn, "d1", "2024-07-02", 10, 10, LISBON, minutes=30)
    _shots(conn, "e0", "2024-06-20", 12, 5, MUNICH)                     # five photos: not an event
    places.update(conn, gaz=gaz)
    return party, out, trip


def test_events_from_trips_days_out_and_home(conn, gaz):
    party, out, trip = _library(conn, gaz)
    found = events.find(conn)
    got = [(e["kind"], e["start"][:10], e["photos"], e["title"]) for e in found]
    assert got == [
        ("trip", "2024-07-01", 20, "Lisbon"),
        ("out", "2024-06-08", 15, "Starnberg"),
        ("home", "2024-06-01", 20, "At home"),
    ], got
    assert found[2]["_items"] == party and found[0]["trip"] == "2024-07-01"
    assert found[1]["km"] > OUT_KM_MIN


OUT_KM_MIN = 10


def test_celebrations_from_tags_and_people(conn, gaz):
    party, _, _ = _library(conn, gaz)
    conn.executemany("INSERT INTO media_tags(content_id, tag) VALUES (?, 'birthday cake')", [(c,) for c in party[:6]])
    conn.execute("INSERT INTO persons(person_id, name, hidden, created_at) VALUES (1, 'Lena', 0, 0)")
    for c in party[:10]:
        conn.execute("INSERT INTO faces(content_id, x, y, w, h, score, vec, person_id, created_at)"
                     " VALUES (?, 0.1, 0.1, 0.2, 0.2, 0.9, x'00', 1, 0)", (c,))
    e = next(e for e in events.find(conn) if e["start"].startswith("2024-06-01"))
    assert (e["kind"], e["occasion"], e["title"], e["people"]) == ("party", "birthday", "Birthday with Lena", ["Lena"])


def test_christmas_only_near_christmas():
    assert events._in_season("christmas", events.date(2024, 12, 26))
    assert events._in_season("christmas", events.date(2025, 1, 2))
    assert not events._in_season("christmas", events.date(2024, 7, 1))
    assert events._in_season("birthday", events.date(2024, 7, 1))


def test_best_shots_one_per_burst_and_moment(conn, gaz):
    party, _, _ = _library(conn, gaz)
    rows = next(e for e in events.find(conn) if e["start"].startswith("2024-06-01"))["_rows"]
    bursts = {c: 0 for c in party[:5]}
    best = events.best_shots(rows, bursts, {0: party[2]}, by_day=False)
    assert 4 <= len(best) <= 6
    assert not ({party[0], party[1], party[3], party[4]} & set(best))      # only the burst's best can be one
    assert best == sorted(best, key=lambda c: next(r["taken_sort"] for r in rows if r["content_id"] == c))


def test_burst_best_by_hand(conn):
    rows = [{"content_id": c, "pick": p, "q_score": s, "sharp": 10, "bright": 128, "q_sharp": 300.0 + s,
             "q_bright": 120.0, "clip_hi": 0, "clip_lo": 0, "contrast": 50.0, "faces": 0, "face_sharp": None,
             "eyes": None, "frontal": None, "cut": 0} for c, p, s in (("a", None, 50), ("b", None, 90), ("c", None, 70))]
    assert dupes.best_of(rows, [0, 1, 2]) == 1
    rows[2]["pick"] = 1
    assert dupes.best_of(rows, [0, 1, 2]) == 2
    rows[2]["pick"], rows[1]["pick"] = None, -1
    assert dupes.best_of(rows, [0, 1, 2]) == 2


def test_events_api(server, gaz):  # noqa: F811
    with server.db() as conn:
        party, _, _ = _library(conn, gaz)
    status, r, _ = call(server, "GET", "/api/events")
    assert status == 200 and [e["kind"] for e in r["events"]] == ["trip", "out", "home"]
    assert r["counts"] == {"trip": 1, "out": 1, "party": 0, "home": 1}
    home = r["events"][2]
    status, d, _ = call(server, "GET", f"/api/events/{home['id']}")
    assert status == 200 and sum(len(m["items"]) for m in d["moments"]) == 20 and d["best_items"]
    assert call(server, "POST", f"/api/events/{home['id']}", {"name": "Summer party"})[0] == 200
    r = call(server, "GET", "/api/events")[1]
    assert r["events"][2]["title"] == "Summer party" and r["events"][2]["named"]
    status, a, _ = call(server, "POST", f"/api/events/{home['id']}/album")
    assert status == 200 and a["album"]["name"] == "Summer party"
    assert call(server, "GET", "/api/albums")[1]["albums"][0]["count"] == 20
    assert call(server, "POST", f"/api/events/{home['id']}", {"hidden": True})[0] == 200
    assert [e["kind"] for e in call(server, "GET", "/api/events")[1]["events"]] == ["trip", "out"]
    assert call(server, "GET", "/api/events/2020-01-01-00000000")[0] == 404
    hexid = party[0].split(":")[1]
    status, q, _ = call(server, "POST", f"/api/best/{hexid}", {"pick": -1})
    assert status == 200 and q["quality"]["hand"] == -1
    assert call(server, "POST", f"/api/best/{hexid}", {"pick": 5})[0] == 400
    assert call(server, "GET", f"/api/burst/{hexid}")[0] == 404


def test_best_picks_and_event_names_are_in_the_backup(conn, gaz):
    from imagesorter import backup

    party, _, _ = _library(conn, gaz)
    quality.set_hand(conn, party[3], -1)
    e = next(e for e in events.find(conn) if e["start"].startswith("2024-06-01"))
    events.rename(conn, e, "Summer party")
    data = backup.parse(json_dumps(backup.export(conn)))
    assert data["best"] == [{"c": party[3][3:], "pick": -1}] and data["events"][0]["name"] == "Summer party"
    conn.execute("DELETE FROM best_hand")
    conn.execute("DELETE FROM event_hand")
    done = backup.restore(conn, data)
    assert done["best"] == 1 and done["events"] == 1
    assert next(e for e in events.find(conn) if e["start"].startswith("2024-06-01"))["title"] == "Summer party"


def json_dumps(d):
    import json

    return json.dumps(d)


def test_unreadable_photos_do_not_keep_it_looking(conn):
    """A photo whose preview failed is not waited for: "Still looking" ends (Clean up, Events)."""
    from imagesorter.server import _waiting

    for n, error in enumerate((None, "UnidentifiedImageError: cannot identify image file")):
        cid = f"c1:{n:032x}"
        media(conn, cid, f"2024-05-0{n + 1}T10:00:00")
        conn.execute("INSERT INTO stage_state(content_id, stage, version, status, attempts, error, updated_at)"
                     " VALUES (?, 'thumbs', 1, 'pending', ?, ?, 0)", (cid, 1 if error else 0, error))
    assert _waiting(conn, "media_hash", "hashes") == 1
    assert _waiting(conn, "media_quality", "quality") == 1
