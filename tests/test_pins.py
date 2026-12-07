"""Pins: places you want to go, set on the globe; and the globe's online map setting."""

from __future__ import annotations

import pytest

from test_app import call, server  # noqa: F401 - the server fixture
from test_phone import ask, pair, srv  # noqa: F401 - the phone listener fixture

from imagesorter import backup, pins, places
from imagesorter.db import transaction


@pytest.fixture(scope="module")
def gaz():
    return places.gazetteer()


def test_a_pin_is_named_after_the_town_there(conn, gaz):
    p = pins.add(conn, 38.7108, -9.1365, gaz=gaz)
    assert p["name"] == "Lisbon" and p["city"] == "Lisbon" and p["country"] == "Portugal" and p["cc"] == "PT" and p["note"] == ""
    q = pins.add(conn, 35.0116, 135.7681, "  Cherry   blossom ", "Late March.\r\nPhilosopher's Path", gaz=gaz)
    assert q["name"] == "Cherry blossom" and q["note"] == "Late March.\nPhilosopher's Path" and q["city"] == "Kyoto"
    assert [x["id"] for x in pins.pins(conn)] == [q["id"], p["id"]]            # newest first
    sea = pins.add(conn, 0.0, -30.0, gaz=gaz)
    assert sea["name"] == "Pin" and sea["city"] is None


def test_change_move_and_remove(conn, gaz):
    p = pins.add(conn, 38.7108, -9.1365, gaz=gaz)
    assert pins.change(conn, p["id"], note="Pastéis", gaz=gaz)["name"] == "Lisbon"      # only what is given changes
    moved = pins.change(conn, p["id"], name="Rome trip", lat=41.9028, lon=12.4964, gaz=gaz)
    assert moved["name"] == "Rome trip" and moved["city"] == "Rome" and moved["note"] == "Pastéis"
    with pytest.raises(pins.PinError):
        pins.change(conn, p["id"], name="   ", gaz=gaz)
    pins.remove(conn, p["id"])
    assert pins.pins(conn) == []
    with pytest.raises(pins.PinError):
        pins.get(conn, p["id"])


@pytest.mark.parametrize(("lat", "lon"), [(91, 0), ("north", 3), (None, None), (float("nan"), 2), (10, 999)])
def test_a_pin_needs_a_point(conn, gaz, lat, lon):
    with pytest.raises(pins.PinError):
        pins.add(conn, lat, lon, gaz=gaz)


def test_the_longitude_wraps(conn, gaz):
    assert pins.add(conn, 35.0, 190.0, gaz=gaz)["lon"] == -170.0


def test_pins_are_in_the_backup(conn, gaz):
    pins.add(conn, 38.7108, -9.1365, "Lisbon again", "Tram 28", gaz=gaz)
    saved = pins.export(conn)
    assert saved[0]["name"] == "Lisbon again" and saved[0]["note"] == "Tram 28"
    assert backup.has_work({"pins": saved}) and backup.summary({"pins": saved})["pins"] == 1
    with transaction(conn):
        assert pins.restore(conn, saved, gaz=gaz) == 0                    # already here
        conn.execute("DELETE FROM pins")
        assert pins.restore(conn, saved + ["junk", {"lat": "x"}], gaz=gaz) == 1
    back = pins.pins(conn)[0]
    assert back["name"] == "Lisbon again" and back["note"] == "Tram 28" and back["city"] == "Lisbon"


def test_pins_api(server):  # noqa: F811
    assert call(server, "GET", "/api/pins")[1] == {"pins": []}
    status, r, _ = call(server, "POST", "/api/pins", {"lat": 41.9028, "lon": 12.4964, "note": "Carbonara"})
    assert status == 200 and r["pin"]["name"] == "Rome" and len(r["pins"]) == 1
    pid = r["pin"]["id"]
    assert call(server, "POST", "/api/pins", {"lat": 200, "lon": 0})[0] == 400
    status, r, _ = call(server, "POST", f"/api/pins/{pid}", {"name": "Roma"})
    assert status == 200 and r["pin"]["name"] == "Roma" and r["pin"]["note"] == "Carbonara"
    assert call(server, "POST", f"/api/pins/{pid}", {"name": ""})[0] == 400
    assert call(server, "POST", "/api/pins/9999", {"name": "x"})[0] in (400, 404)
    status, at, _ = call(server, "GET", "/api/places/near?lat=48.1372&lon=11.5756")
    assert status == 200 and at["city"] == "Munich" and at["country"] == "Germany"
    assert call(server, "GET", "/api/places/near?lat=x&lon=1")[0] == 400
    found = call(server, "GET", "/api/places/find?q=Lisbon&where=1")[1]["places"]
    assert found and abs(found[0]["lat"] - 38.72) < 0.2 and abs(found[0]["lon"] + 9.14) < 0.2
    status, r, _ = call(server, "DELETE", f"/api/pins/{pid}")
    assert status == 200 and r["pins"] == []


def test_the_online_map_can_be_turned_off_or_pointed_elsewhere(server):  # noqa: F811
    m = call(server, "GET", "/api/places")[1]["map"]
    assert m["url"].startswith("https://") and all(part in m["url"] for part in ("{z}", "{x}", "{y}")) and "OpenStreetMap" in m["credit"]
    assert call(server, "GET", "/api/settings")[1]["online_map"] is True
    for bad in ("ftp://x/{z}/{x}/{y}.png", "https://tiles.example/{z}/{x}.png", "https://tiles.example/{z}/{x}/{y}.png\"><script>"):
        assert call(server, "POST", "/api/settings", {"key": "map_tiles", "value": bad})[0] == 400
    assert call(server, "POST", "/api/settings", {"key": "map_tiles", "value": "https://tiles.example/{z}/{x}/{y}.png"})[0] == 200
    m = call(server, "GET", "/api/places")[1]["map"]
    assert m["url"] == "https://tiles.example/{z}/{x}/{y}.png" and m["credit"] == ""
    assert call(server, "POST", "/api/settings", {"key": "map_tiles", "value": ""})[0] == 200
    assert call(server, "POST", "/api/settings", {"key": "online_map", "value": False})[0] == 200
    assert call(server, "GET", "/api/places")[1]["map"] is None


def test_the_globe_is_served(server):  # noqa: F811
    for name in ("globe.js", "globe.css", "labels.json", "terrain.jpg", "terrain-small.jpg", "world.json"):
        assert call(server, "GET", f"/ui/{name}", token=False)[0] == 200, name


def test_a_phone_sees_pins_and_sets_them_only_when_allowed(srv):  # noqa: F811
    call(srv, "POST", "/api/phone/settings", {"enabled": True})
    key = pair(srv)
    status, r = ask(srv, "POST", "/api/pins", {"lat": 41.9028, "lon": 12.4964}, key=key)      # changes are on by default
    assert status == 200 and r["pin"]["name"] == "Rome"
    assert ask(srv, "GET", "/api/places", key=key)[1]["map"]["url"].startswith("https://")
    call(srv, "POST", "/api/phone/settings", {"edit": False})
    assert len(ask(srv, "GET", "/api/pins", key=key)[1]["pins"]) == 1
    assert ask(srv, "POST", "/api/pins", {"lat": 1, "lon": 1}, key=key)[0] == 403
    assert ask(srv, "POST", f"/api/pins/{r['pin']['id']}", {"name": "x"}, key=key)[0] == 403
    assert ask(srv, "DELETE", f"/api/pins/{r['pin']['id']}", key=key)[0] == 403
    assert ask(srv, "GET", "/api/pins")[0] == 401
