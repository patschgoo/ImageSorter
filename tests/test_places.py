"""Places: town names for GPS points, places borrowed from photos near in time, and search by place."""

from __future__ import annotations

import pytest

from imagesorter import library, places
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
    assert r["placed"] == 2 and r["borrowed"] == 1 and r["by_how"] == {"gps": 1, "nearby": 1}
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


# -- worked-out places: stays, UTC videos, folder names, folder mates, set by hand -------------------

BCN = (41.3874, 2.1686)
MADRID = (40.4168, -3.7038)
VALENCIA = (39.4699, -0.3763)
LISBON = (38.7108, -9.1365)
ZURICH = (47.3769, 8.5417)


def add(conn, cid, taken=None, *, path=None, at=None, ts="exif", source="camera", offset=None, utc=None, kind="photo"):
    lat, lon = at or (None, None)
    conn.execute(
        "INSERT INTO media(content_id, kind, size, created_at, taken_local, tz_offset_min, taken_utc, taken_sort,"
        " time_source, source_app, gps_lat, gps_lon) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (cid, kind, 1, now(), taken, offset, utc, taken, ts, source, lat, lon),
    )
    conn.execute("INSERT INTO volumes(volume_id, guid, is_online) VALUES (1, 'v', 1) ON CONFLICT DO NOTHING")
    rel = path or f"Photos/{cid[3:]}.jpg"
    conn.execute(
        "INSERT INTO files(volume_id, rel_path, rel_key, name, size, mtime_ns, kind, content_id, first_seen_at,"
        " updated_at) VALUES (1,?,?,?,1,1,?,?,1,1)", (rel, rel.lower(), rel.rpartition("/")[2], kind, cid))


def test_a_stay_between_two_phone_photos_in_the_same_town(conn, gaz):
    add(conn, "c1:mon", "2024-06-03T10:00:00", at=BCN, source=None)
    add(conn, "c1:wed", "2024-06-05T18:00:00", at=BCN, source=None)
    add(conn, "c1:tue", "2024-06-04T15:00:00")                           # the camera, no GPS
    add(conn, "c1:chat", "2024-06-04T15:00:00", source="whatsapp")      # sent then, not taken there
    r = places.update(conn, gaz=gaz)
    assert r["by_how"] == {"gps": 2, "stay": 1}
    p = places.place_of(conn, "c1:tue")
    assert p["city"] == "Barcelona" and p["how"] == "stay" and p["level"] == "town"
    assert p["detail"]["before"]["name"] == "mon.jpg" and p["detail"]["after"]["place"] == "Barcelona"
    assert places.place_of(conn, "c1:chat") is None


def test_a_stay_in_one_country_knows_only_the_country(conn, gaz):
    add(conn, "c1:a", "2024-06-03T10:00:00", at=MADRID)
    add(conn, "c1:b", "2024-06-07T18:00:00", at=VALENCIA)               # 4 days later, another region
    add(conn, "c1:mid", "2024-06-05T12:00:00")
    add(conn, "c1:day", "2024-06-05T00:00:00", ts="filename_date")      # a date without a time: that day
    places.update(conn, gaz=gaz)
    p = places.place_of(conn, "c1:mid")
    assert p["level"] == "country" and p["cc"] == "ES" and p["city"] is None and p["lat"] is None
    assert places.text_of(p) == "Somewhere in Spain"
    assert places.place_of(conn, "c1:day")["level"] == "country"
    es = places.summary(conn)[0]
    assert es["count"] == 4 and es["vague"] == 2 and len(places.points(conn)) == 2     # not on the map


def test_no_stay_across_a_border_or_too_long(conn, gaz):
    add(conn, "c1:a", "2024-06-03T10:00:00", at=LISBON)
    add(conn, "c1:b", "2024-06-04T10:00:00", at=MADRID)
    add(conn, "c1:travel", "2024-06-03T18:00:00")                       # a travel day
    add(conn, "c1:c", "2024-07-04T10:00:00", at=MADRID)
    add(conn, "c1:month", "2024-06-20T10:00:00")                        # Madrid both sides, but 30 days apart
    places.update(conn, gaz=gaz)
    assert places.place_of(conn, "c1:travel") is None and places.place_of(conn, "c1:month") is None


def test_a_video_with_only_utc_is_compared_in_utc_and_gets_the_local_time(conn, gaz):
    # The phone's photo: 14:00 in Barcelona (UTC+2) is 12:00 UTC. The camera's video says 12:20 UTC.
    add(conn, "c1:phone", "2024-06-03T14:00:00", at=BCN, offset=120, utc="2024-06-03T12:00:00Z")
    add(conn, "c1:clip", "2024-06-03T13:20:00", ts="quicktime_utc", utc="2024-06-03T12:20:00Z", kind="video")
    places.update(conn, gaz=gaz)
    p = places.place_of(conn, "c1:clip")
    assert p["how"] == "nearby" and p["gap_min"] == 20 and p["city"] == "Barcelona"
    clip = conn.execute("SELECT * FROM media WHERE content_id='c1:clip'").fetchone()
    assert clip["taken_local"] == "2024-06-03T14:20:00" and clip["tz_offset_min"] == 120
    assert conn.execute("SELECT kind, shift_min FROM time_fix").fetchone()[:] == ("zone", 120)
    assert not places.update(conn, gaz=gaz)["changed"]                  # settled
    conn.execute("DELETE FROM files WHERE content_id='c1:phone'")       # the phone photo goes
    conn.execute("DELETE FROM media WHERE content_id='c1:phone'")
    places.update(conn, gaz=gaz)
    clip = conn.execute("SELECT * FROM media WHERE content_id='c1:clip'").fetchone()
    assert clip["taken_local"] == "2024-06-03T13:20:00" and clip["tz_offset_min"] is None    # its own guess again
    assert conn.execute("SELECT COUNT(*) FROM time_fix").fetchone()[0] == 0


def test_folder_names(conn, gaz):
    add(conn, "c1:m", "2019-07-10T00:00:00", ts="mtime", path="Bilder/2019-07 Mallorca Urlaub/DSC_0001.JPG")
    add(conn, "c1:v", None, ts=None, path="Fotos/Spanien/Valencia/IMG_1.JPG")
    add(conn, "c1:s", None, ts=None, path="Sofia Geburtstag/IMG_2.JPG")            # a name, most likely
    add(conn, "c1:zh", "2015-04-02T11:00:00", at=ZURICH)
    add(conn, "c1:p", "2015-04-02T15:00:00", path="Paris 2015/IMG_3.JPG")           # the phone was in Zurich then
    places.update(conn, gaz=gaz)
    m = places.place_of(conn, "c1:m")
    assert m["how"] == "folder" and m["level"] == "area" and m["area"] == "Mallorca" and m["cc"] == "ES"
    assert m["detail"] == {"folder": "2019-07 Mallorca Urlaub"}
    assert places.place_of(conn, "c1:v")["city"] == "Valencia"
    assert places.place_of(conn, "c1:s") is None and places.place_of(conn, "c1:p") is None
    assert split_names(conn, "Mallorca").places == [("area", "Mallorca", "Mallorca")]
    assert split_names(conn, "Majorca beach").places[0][0] == "area"


def test_a_folder_name_makes_a_stay_more_exact(conn, gaz):
    add(conn, "c1:a", "2024-06-03T10:00:00", at=MADRID)
    add(conn, "c1:b", "2024-06-07T18:00:00", at=BCN)
    add(conn, "c1:c", "2024-06-05T12:00:00", path="Spanien 2024/Valencia/DSC_1.JPG")
    places.update(conn, gaz=gaz)
    p = places.place_of(conn, "c1:c")
    assert p["city"] == "Valencia" and p["how"] == "folder" and p["detail"]["before"]["place"] == "Madrid"


def test_folder_mates(conn, gaz):
    for i in range(3):
        add(conn, f"c1:g{i}", f"2023-05-1{i}T12:00:00", at=LISBON, path=f"Trip/G{i}.jpg")
    add(conn, "c1:undated", None, ts="mtime", path="Trip/DSC_9.jpg")
    add(conn, "c1:later", "2023-09-01T12:00:00", path="Trip/DSC_10.jpg")            # months after the trip
    places.update(conn, gaz=gaz)
    p = places.place_of(conn, "c1:undated")
    assert p["how"] == "mates" and p["city"] == "Lisbon" and p["detail"] == {"folder": "Trip", "n": 3}
    assert places.place_of(conn, "c1:later") is None


def test_set_a_place_by_hand(conn, gaz):
    add(conn, "c1:gps", "2024-06-03T10:00:00", at=MADRID)
    add(conn, "c1:cam", "2024-06-03T10:30:00")
    lisbon = next(d for d in gaz.find("Lisbon") if d["level"] == "town")
    assert gaz.find("Spai")[0]["name"] == "Spain" and gaz.find("Teneriffa")[0]["level"] == "area"
    places.set_manual(conn, ["c1:gps"], lisbon, gaz=gaz)                # the GPS was wrong
    assert places.place_of(conn, "c1:gps")["city"] == "Lisbon" and places.place_of(conn, "c1:gps")["manual"]
    assert places.place_of(conn, "c1:cam")["city"] == "Lisbon"         # and the camera photo follows it
    places.set_manual(conn, ["c1:cam"], {"level": "none"}, gaz=gaz)
    assert places.place_of(conn, "c1:cam") == {"how": "none", "manual": True}
    places.set_manual(conn, ["c1:gps", "c1:cam"], None, gaz=gaz)       # work them out again
    assert places.place_of(conn, "c1:cam")["city"] == "Madrid" and not places.place_of(conn, "c1:gps")["manual"]
    with pytest.raises(ValueError):
        places.set_manual(conn, ["c1:cam"], {"level": "town", "id": -1}, gaz=gaz)


@pytest.mark.parametrize(("folder", "level", "name", "sure"), [
    ("Bilder/2019/2019-07 Mallorca Urlaub", "area", "Mallorca", True),
    ("Mallorca Island", "area", "Mallorca", True),              # not Iceland ("Island" in German)
    ("Island 2018", "country", "IS", False),                    # Iceland, if the GPS agrees
    ("Fotos/Spanien/Valencia", "town", "Valencia", True),       # the one in Spain
    ("Valencia", "town", "Valencia", True),                     # the city in the Spanish region of that name
    ("Urlaub Toskana", "region", "Tuscany", True),
    ("Bayern 2020", "region", "Bavaria", True),
    ("Florida 2012", "region", "Florida", True),                # the state, not a town of that name
    ("Reise nach Lissabon", "town", "Lisbon", True),
    ("2018 New York", "town", "New York City", True),
    ("Sofia Geburtstag", "town", "Sofia", False),               # most likely a name
    ("Phone/WhatsApp/Media/WhatsApp Images", None, None, True),  # not Médéa in Algeria
    ("DCIM/100CANON", None, None, True),
])
def test_places_in_folder_names(gaz, folder, level, name, sure):
    spots, confirm, _ = places.folder_spots(gaz, folder)
    if level is None:
        assert spots == []
        return
    s = spots[0]
    assert s.level == level and (s.town.name if s.town else s.area or s.region or s.cc) == name
    assert confirm is (not sure)


def test_photos_at_one_spot_share_a_map_point(conn, gaz, monkeypatch):
    for i in range(7):                                                        # a burst at the same spot
        media(conn, f"c1:b{i}", f"2023-05-14T12:00:0{i}", "camera", 38.71080 + i * 1e-6, -9.13650)
    media(conn, "c1:near", "2023-05-14T15:00:00", "camera", 38.71120, -9.13650)  # 45 m away
    places.update(conn, gaz=gaz)
    pts = places.points(conn)
    assert len(pts) == 2
    burst = next(p for p in pts if len(p) > 5)
    assert burst[5] == 7 and len(burst[6]) == places.POINT_IDS - 1 and burst[2] == "b6"     # newest first
    assert abs(burst[0] - 38.710803) < 1e-5 and len(next(p for p in pts if len(p) == 5)) == 5
    monkeypatch.setattr(places, "POINT_MAX", 1)                               # a very big library: coarser
    assert len(places.points(conn)) == 1 and places.points(conn)[0][5] == 8


def test_a_big_city_is_searched_with_its_districts(conn, gaz):
    media(conn, "c1:tower", "2024-04-01T10:00:00", lat=35.6586, lon=139.7454)        # Minato City
    media(conn, "c1:ginza", "2024-04-01T12:00:00", lat=35.7148, lon=139.7967)        # Asakusa
    media(conn, "c1:yokohama", "2024-04-02T12:00:00", lat=35.4437, lon=139.6380)     # a big city of its own
    media(conn, "c1:lisbon", "2024-05-01T12:00:00", lat=38.7108, lon=-9.1365)
    media(conn, "c1:almada", "2024-05-01T15:00:00", lat=38.6790, lon=-9.1569)        # across the river
    places.update(conn, gaz=gaz)
    assert places.place_of(conn, "c1:tower")["city"] != "Tokyo"

    def found(text):
        n = split_names(conn, text)
        where, args = library.filter_sql(n.filters())
        assert n and n.rest == ""
        return {r[0] for r in conn.execute(f"SELECT m.content_id FROM media m WHERE {where}", args)}

    assert found("Tokyo") == {"c1:tower", "c1:ginza"}          # no photo there is "in Tokyo" itself
    assert found("Minato City") == {"c1:tower"}
    assert found("Lisbon") == found("Lissabon") == {"c1:lisbon", "c1:almada"}
    assert found("Almada") == {"c1:almada"}

    row = conn.execute("SELECT * FROM media_place WHERE content_id='c1:tower'").fetchone()
    assert places.city_name(row, None) == places.city_name(row, {"lat": 48.1, "lon": 11.5}) == "Tokyo"
    assert places.city_name(row, {"lat": 35.69, "lon": 139.69}) == row["city"]       # at home the district says more


@pytest.mark.parametrize(("text", "date", "rest"), [
    ("June 2023", "2023-06", ""), ("Juni 2023", "2023-06", ""), ("juin 2023", "2023-06", ""),
    ("junio de 2023", "2023-06", ""), ("giugno 2023", "2023-06", ""), ("im Juni 2023", "2023-06", ""),
    ("5. Juni 2023", "2023-06-05", ""), ("June 5, 2023", "2023-06-05", ""), ("5 de junio de 2023", "2023-06-05", ""),
    ("dog märz 2021", "2021-03", "dog"), ("may 2023", "2023-05", ""),
    ("may", None, "may"), ("2023", None, "2023"), ("june 1023", None, "june 1023"), ("Marsch 2023", None, "Marsch 2023"),
])
def test_a_month_in_the_search(conn, text, date, rest):
    n = split_names(conn, text)
    assert (n.when and n.when[0], n.rest) == (date, rest)


def test_a_month_finds_its_photos_and_folders_named_so(conn, gaz):
    media(conn, "c1:june", "2023-06-10T10:00:00")
    media(conn, "c1:july", "2023-07-10T10:00:00")
    media(conn, "c1:Juni 2023/scan", "2001-01-01T10:00:00")
    where, args = library.filter_sql(split_names(conn, "Juni 2023").filters())
    got = {r[0] for r in conn.execute(f"SELECT m.content_id FROM media m WHERE {where}", args)}
    assert got == {"c1:june", "c1:Juni 2023/scan"}
