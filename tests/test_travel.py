"""Travel: trips worked out from where and when photos were taken, and the home they start from."""

from __future__ import annotations

import pytest
from test_app import call, server  # noqa: F401 - the server fixture
from test_places import media

from imagesorter import places, trips

MUNICH = (48.1372, 11.5756)
LISBON = (38.7108, -9.1365)
PORTO = (41.1496, -8.6109)
ROME = (41.9028, 12.4964)


@pytest.fixture(scope="module")
def gaz():
    return places.gazetteer()


def library_with_trips(conn, gaz):
    n = 0

    def shot(day, where, count=3):
        nonlocal n
        for i in range(count):
            n += 1
            media(conn, f"c{n:04d}:x", f"{day}T1{i}:00:00", "camera", *where)
    for d in ("2023-03-01", "2023-03-08", "2023-04-02", "2023-05-20", "2023-06-01", "2023-06-14"):
        shot(d, MUNICH)                       # home: photos on many days
    shot("2023-05-10", LISBON)                # Portugal, 10 to 14 May, a day without photos in between
    shot("2023-05-11", LISBON, 4)
    shot("2023-05-13", PORTO, 5)
    shot("2023-05-14", PORTO)
    shot("2023-05-25", ROME, 2)               # two photos: not a trip
    shot("2023-06-10", ROME)                  # Rome, then home, then Rome again: two trips
    shot("2023-06-12", ROME)
    shot("2023-06-11", MUNICH, 1)
    places.update(conn, gaz=gaz)


def test_trips_from_places(conn, gaz):
    library_with_trips(conn, gaz)
    r = trips.trips(conn)
    assert r["home"]["name"] == "Munich" and r["home"]["set"] is False
    got = [(t["start"], t["end"], t["days"], t["title"], t["photos"]) for t in r["trips"]]
    assert got == [
        ("2023-06-12", "2023-06-12", 1, "Rome", 3),
        ("2023-06-10", "2023-06-10", 1, "Rome", 3),
        ("2023-05-10", "2023-05-14", 5, "Lisbon and Porto", 15),
    ]
    pt = r["trips"][2]
    assert [c["name"] for c in pt["countries"]] == ["Portugal"]
    assert [t["name"] for t in pt["towns"]] == ["Porto", "Lisbon"] and pt["km"] > 1500
    assert len(pt["cover"]) == 4 and pt["bbox"][0] < pt["bbox"][2]
    assert [(d["day"], d["towns"], d["photos"]) for d in pt["per_day"]] == [
        ("2023-05-10", ["Lisbon"], 3), ("2023-05-11", ["Lisbon"], 4), ("2023-05-13", ["Porto"], 5), ("2023-05-14", ["Porto"], 3)]


def test_home_set_by_hand(conn, gaz):
    library_with_trips(conn, gaz)
    trips.set_home(conn, {"lat": LISBON[0], "lon": LISBON[1], "name": "Lisbon", "cc": "PT"})
    r = trips.trips(conn)
    assert r["home"]["set"] and r["home"]["name"] == "Lisbon"
    assert "Munich" in [t["title"] for t in r["trips"]]          # now the Munich days are away
    with pytest.raises(ValueError):
        trips.set_home(conn, {"lat": 100, "lon": 0})
    trips.set_home(conn, None)
    assert trips.trips(conn)["home"]["name"] == "Munich"


def test_travel_api(server):  # noqa: F811
    status, r, _ = call(server, "GET", "/api/travel")
    assert status == 200 and r == {"home": None, "trips": []}
    lisbon = places.gazetteer().find("Lisbon")[0]
    status, r, _ = call(server, "POST", "/api/travel/home", {"home": lisbon})
    assert status == 200 and r["home"]["name"] == "Lisbon" and r["home"]["set"]
    assert call(server, "POST", "/api/travel/home", {"home": {"id": "x"}})[0] == 400
    assert call(server, "POST", "/api/travel/home", {"home": None})[1]["home"] is None
