"""Places: town names for GPS points, places borrowed from photos near in time, and search by place."""

from __future__ import annotations

import pytest

from imagesorter import places
from imagesorter.db import now
from imagesorter.search import split_names


@pytest.fixture(scope="module")
def gaz():
    return places.gazetteer()


@pytest.mark.parametrize(("lat", "lon", "town", "cc"), [
    (48.1372, 11.5756, "Munich", "DE"),            # Marienplatz
    (48.1500, 11.5600, "Munich", "DE"),            # a district: still Munich, not the district
    (38.7108, -9.1365, "Lisbon", "PT"),
    (41.9028, 12.4964, "Rome", "IT"),
    (-33.8568, 151.2153, "Sydney", "AU"),          # southern and eastern hemispheres
    (64.1466, -21.9426, "Reykjavík", "IS"),
])
def test_nearest_town(gaz, lat, lon, town, cc):
    p = gaz.nearest(lat, lon)
    assert p is not None and p.name == town and p.cc == cc


def test_no_town_at_sea(gaz):
    assert gaz.nearest(0.0, -30.0) is None
    assert gaz.country_name("DE") == "Germany" and "Deutschland" in gaz.countries["DE"][1]


def media(conn, cid, taken, source="camera", lat=None, lon=None, time_source="exif"):
    conn.execute(
        "INSERT INTO media(content_id, kind, size, created_at, taken_local, taken_sort, time_source, source_app,"
        " gps_lat, gps_lon) VALUES (?,?,?,?,?,?,?,?,?,?)",
        (cid, "photo", 1, now(), taken, taken, time_source, source, lat, lon),
    )
    conn.execute(
        "INSERT INTO volumes(volume_id, guid, is_online) VALUES (1, 'v', 1) ON CONFLICT DO NOTHING")
    conn.execute(
        "INSERT INTO files(volume_id, rel_path, rel_key, name, size, mtime_ns, kind, content_id, first_seen_at,"
        " updated_at) VALUES (1,?,?,?,1,1,'photo',?,1,1)", (cid, cid, cid, cid))


def test_places_from_gps_and_borrowed(conn, gaz):
    media(conn, "c1:phone", "2023-05-14T12:00:00", "camera", 38.7108, -9.1365)   # phone photo in Lisbon
    media(conn, "c1:dslr", "2023-05-14T12:40:00", "camera")                       # big camera, no GPS, 40 min later
    media(conn, "c1:later", "2023-05-14T16:30:00", "camera")                      # 4.5 h later: too far apart
    media(conn, "c1:wa", "2023-05-14T12:05:00", "whatsapp")                       # sent, not taken here
    media(conn, "c1:guess", "2023-05-14T12:10:00", "camera", time_source="filename")  # time only from the name
    r = places.update(conn, gaz=gaz)
    assert r == {"changed": True, "placed": 2, "borrowed": 1}
    phone, dslr = places.place_of(conn, "c1:phone"), places.place_of(conn, "c1:dslr")
    assert phone["city"] == "Lisbon" and phone["how"] == "gps" and phone["country"] == "Portugal"
    assert dslr["city"] == "Lisbon" and dslr["how"] == "nearby" and dslr["gap_min"] == 40
    assert places.place_of(conn, "c1:later") is None and places.place_of(conn, "c1:wa") is None
    assert places.place_of(conn, "c1:guess") is None
    assert not places.update(conn, gaz=gaz)["changed"]       # nothing changed: nothing to do
    summary = places.summary(conn)
    assert summary[0]["name"] == "Portugal" and summary[0]["towns"][0]["count"] == 2
    assert len(places.points(conn)) == 2


def test_search_text_names_people_and_places(conn, gaz):
    media(conn, "c1:phone", "2023-05-14T12:00:00", "camera", 38.7108, -9.1365)
    places.update(conn, gaz=gaz)
    pid = conn.execute("INSERT INTO persons(name, created_at) VALUES ('Anna Berger', 0)").lastrowid
    n = split_names(conn, "Anna Berger in Lisbon")
    assert n.people == [(pid, "Anna Berger")] and n.places[0][:2] == ("place", str(gaz.nearest(38.7108, -9.1365).id))
    assert n.rest == ""                                       # only filler words left
    n = split_names(conn, "anna berger at the beach in Portugal")
    assert n.rest == "at the beach in" and n.places[0][:2] == ("country", "PT")
    assert split_names(conn, "Lissabon").places[0][0] == "place"      # German name of the town
    assert split_names(conn, "Portugal").places == [("country", "PT", "Portugal")]
    assert split_names(conn, "dog in the snow").rest == "dog in the snow"
