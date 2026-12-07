"""GPS logs: GPX and Google location history, local times from the town's time zone, places from them."""

from __future__ import annotations

import io
import json
import urllib.error
import urllib.request
import zipfile

import pytest

from imagesorter import gpslog, places

from test_app import server  # noqa: F401 - the server fixture
from test_places import add

LISBON = (38.7108, -9.1365)      # UTC+1 in summer (WEST)
MUNICH = (48.1372, 11.5756)      # UTC+2 in summer

GPX = f"""<?xml version="1.0" encoding="UTF-8"?>
<gpx version="1.1" creator="test" xmlns="http://www.topografix.com/GPX/1/1">
  <trk><trkseg>
    <trkpt lat="{LISBON[0]}" lon="{LISBON[1]}"><time>2024-06-03T09:00:00Z</time></trkpt>
    <trkpt lat="{LISBON[0]}" lon="{LISBON[1]}"><time>2024-06-03T09:00:00Z</time></trkpt>
    <trkpt lat="{MUNICH[0]}" lon="{MUNICH[1]}"><time>2024-06-05T16:00:00Z</time></trkpt>
    <trkpt lat="0" lon="0"><time>2024-06-05T17:00:00Z</time></trkpt>
  </trkseg></trk>
  <wpt lat="{MUNICH[0]}" lon="{MUNICH[1]}"><name>no time</name></wpt>
</gpx>""".encode()


@pytest.fixture(scope="module")
def gaz():
    return places.gazetteer()


def test_reading_a_gpx_file():
    kind, points = gpslog.read("walk.gpx", GPX)
    assert kind == "gpx"
    assert [(round(t), lat) for t, lat, _ in points] == [(1717405200, LISBON[0]), (1717603200, MUNICH[0])]


def test_reading_google_location_history():
    records = {"locations": [
        {"latitudeE7": 387108000, "longitudeE7": -91365000, "timestamp": "2024-06-03T09:00:00.123Z"},
        {"latitudeE7": 481372000, "longitudeE7": 115756000, "timestampMs": "1717603200000"},
    ]}
    kind, points = gpslog.read("Records.json", json.dumps(records).encode())
    assert kind == "google" and len(points) == 2 and points[1][1] == pytest.approx(48.1372)

    semantic = {"timelineObjects": [
        {"placeVisit": {"location": {"latitudeE7": 387108000, "longitudeE7": -91365000},
                        "duration": {"startTimestamp": "2024-06-03T09:00:00Z", "endTimestamp": "2024-06-03T09:30:00Z"}}},
        {"activitySegment": {"startLocation": {"latitudeE7": 387108000, "longitudeE7": -91365000},
                             "endLocation": {"latitudeE7": 481372000, "longitudeE7": 115756000},
                             "duration": {"startTimestamp": "2024-06-03T10:00:00Z", "endTimestamp": "2024-06-03T14:00:00Z"},
                             "simplifiedRawPath": {"points": [{"latE7": 450000000, "lngE7": 50000000,
                                                               "timestamp": "2024-06-03T12:00:00Z"}]}}},
    ]}
    _, points = gpslog.read("2024_JUNE.json", json.dumps(semantic).encode())
    assert len(points) == 4 + 3      # the stay every 10 minutes (09:00, :10, :20, :30), then start, path, end

    android = {"semanticSegments": [
        {"startTime": "2024-06-03T11:00:00.000+02:00", "endTime": "2024-06-03T11:20:00.000+02:00",
         "visit": {"topCandidate": {"placeLocation": {"latLng": "48.1372°, 11.5756°"}}}},
        {"startTime": "2024-06-03T12:00:00.000+02:00", "endTime": "2024-06-03T13:00:00.000+02:00",
         "timelinePath": [{"point": "48.2°, 11.6°", "time": "2024-06-03T12:30:00.000+02:00"}]},
    ], "rawSignals": [{"position": {"LatLng": "48.1°, 11.5°", "timestamp": "2024-06-03T14:00:00.000+02:00"}}]}
    _, points = gpslog.read("Timeline.json", json.dumps(android).encode())
    assert len(points) == 3 + 1 + 1 and points[0][0] == 1717405200           # 11:00 +02:00 is 09:00 UTC

    iphone = [{"startTime": "2024-06-03T11:00:00.000+02:00", "endTime": "2024-06-03T12:00:00.000+02:00",
               "timelinePath": [{"point": "geo:48.137200,11.575600", "durationMinutesOffsetFromStartTime": "30"}]},
              {"startTime": "2024-06-03T12:00:00.000+02:00", "endTime": "2024-06-03T12:10:00.000+02:00",
               "activity": {"start": "geo:48.1,11.5", "end": "geo:48.2,11.6"}}]
    _, points = gpslog.read("location-history.json", json.dumps(iphone).encode())
    assert [round(t) - 1717405200 for t, _, _ in points] == [1800, 3600, 4200]

    # A Takeout zip with other files in it too.
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("Takeout/Location History/Records.json", json.dumps(records))
        z.writestr("Takeout/archive_browser.html", "<html></html>")
        z.writestr("Takeout/Profile/Profile.json", json.dumps({"name": "x"}))
        z.writestr("Takeout/Tracks/walk.gpx", GPX)
    kind, points = gpslog.read("takeout.zip", buf.getvalue())
    assert kind == "mixed" and len(points) == 2       # the same two moments in both


def test_files_that_are_no_log():
    for name, raw in (("a.json", b'{"x": 1}'), ("a.json", b"{nope"), ("a.gpx", b"<gpx><trk>"),
                      ("a.zip", b"PK\x03\x04broken"), ("a.txt", b"hello")):
        with pytest.raises(gpslog.LogError):
            gpslog.read(name, raw)


def test_photos_without_gps_get_the_place_of_the_log(conn, gaz):
    log = gpslog.add(conn, "walk.gpx", GPX, gaz=gaz)
    assert log["points"] == 2 and log["first"] == "2024-06-03T10:00:00"     # Lisbon, UTC+1
    assert log["last"] == "2024-06-05T18:00:00"                             # Munich, UTC+2
    add(conn, "c1:lisbon", "2024-06-03T10:10:00")                           # the camera's clock, 10 min after
    add(conn, "c1:munich", "2024-06-05T17:00:00", offset=120, utc="2024-06-05T15:50:00Z")   # 10 min in UTC
    add(conn, "c1:late", "2024-06-04T12:00:00")                             # far from any point, between two countries
    add(conn, "c1:shot", "2024-06-03T10:00:00", source="screenshot")        # a screenshot borrows nothing
    add(conn, "c1:chat", "2024-06-03T10:00:00", source="whatsapp")          # a messenger picture neither
    add(conn, "c1:after", "2024-06-03T10:40:00")                            # 30 min: not from the log, but
    r = places.update(conn, gaz=gaz)                                        # from the photo placed by it
    assert r["by_how"] == {"log": 2, "nearby": 1}
    assert places.place_of(conn, "c1:after")["detail"]["from"]["name"] == "lisbon.jpg"
    p = places.place_of(conn, "c1:lisbon")
    assert p["city"] == "Lisbon" and p["how"] == "log" and p["gap_min"] == 10 and p["detail"]["name"] == "walk.gpx"
    assert places.place_of(conn, "c1:munich")["city"] == "Munich"
    assert all(places.place_of(conn, c) is None for c in ("c1:late", "c1:shot", "c1:chat"))
    assert gpslog.logs(conn)[0]["placed"] == 2

    assert gpslog.remove(conn, log["id"])
    places.update(conn, gaz=gaz)
    assert places.place_of(conn, "c1:lisbon") is None
    assert conn.execute("SELECT COUNT(*) FROM gps_points").fetchone()[0] == 0


def test_gps_log_api(server):  # noqa: F811
    req = urllib.request.Request(f"http://127.0.0.1:{server.port}/api/gps-logs?name=walk.gpx", data=GPX, method="POST",
                                 headers={"X-Token": server.token, "Content-Type": "application/gpx+xml"})
    with urllib.request.urlopen(req, timeout=30) as r:
        got = json.loads(r.read())
    assert got["points"] == 2 and got["logs"][0]["name"] == "walk.gpx"
    req = urllib.request.Request(f"http://127.0.0.1:{server.port}/api/gps-logs?name=x.json", data=b'{"x": 1}', method="POST",
                                 headers={"X-Token": server.token})
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(req, timeout=30)
    assert e.value.code == 400 and "No GPS log" in json.loads(e.value.read())["error"]
    from test_app import call
    assert call(server, "DELETE", f"/api/gps-logs/{got['id']}")[1]["logs"] == []
    assert call(server, "DELETE", f"/api/gps-logs/{got['id']}")[0] == 404
