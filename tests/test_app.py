"""Previews, the background indexer and the local server behind the app window."""

import json
import time
import urllib.error
import urllib.request

import pytest
from PIL import Image

from imagesorter import jobs
from imagesorter.indexer import Indexer
from imagesorter.scanner import add_root, scan_all
from imagesorter.server import AppServer
from imagesorter.stages import thumbs
from imagesorter.stages.thumbs import thumb_path

from conftest import HAS_FFMPEG, ffmpeg, needs_exiftool


def make_photo(path, size=(800, 600), color=(200, 80, 40), exif_orientation=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", size, color)
    if exif_orientation:
        exif = Image.Exif()
        exif[0x0112] = exif_orientation
        img.save(path, exif=exif)
    else:
        img.save(path)
    return path


# --- previews ----------------------------------------------------------------

def test_thumbs_for_photos(tmp_path, resolver, conn):
    jobs.set_stages([thumbs.STAGE])
    lib = tmp_path / "lib"
    make_photo(lib / "a.jpg")
    make_photo(lib / "rotated.jpg", exif_orientation=6)
    make_photo(lib / "b.png", (300, 300), (10, 200, 10))
    (lib / "broken.jpg").write_bytes(b"not really a jpeg")
    resolver.plug("vol", lib)
    add_root(conn, resolver, str(lib))
    scan_all(conn, resolver)

    stats = jobs.run_stage(conn, thumbs.STAGE)
    assert stats.done == 3 and stats.failed == 1
    data_dir = tmp_path / "data"
    sizes = {}
    for name, in conn.execute("SELECT name FROM files"):
        cid = conn.execute("SELECT content_id FROM files WHERE name=?", (name,)).fetchone()[0]
        p = thumb_path(data_dir, cid)
        if p.exists():
            sizes[name] = Image.open(p).size
    assert sizes["a.jpg"] == (400, 300)
    assert sizes["rotated.jpg"] == (300, 400)  # turned upright
    assert sizes["b.png"] == (300, 300)  # never enlarged
    err = conn.execute("SELECT error FROM stage_state WHERE status!='done'").fetchone()[0]
    assert err.startswith("UnidentifiedImageError")  # a readable reason is stored


@pytest.mark.skipif(not HAS_FFMPEG, reason="needs ffmpeg")
def test_thumbs_for_videos(tmp_path, resolver, conn):
    jobs.set_stages([thumbs.STAGE])
    lib = tmp_path / "lib"
    lib.mkdir()
    ffmpeg("-f", "lavfi", "-i", "testsrc=size=320x240:rate=10", "-t", "2", "-c:v", "mpeg4", str(lib / "clip.mp4"))
    resolver.plug("vol", lib)
    add_root(conn, resolver, str(lib))
    scan_all(conn, resolver)
    assert jobs.run_stage(conn, thumbs.STAGE).done == 1
    cid = conn.execute("SELECT content_id FROM media").fetchone()[0]
    assert Image.open(thumb_path(tmp_path / "data", cid)).size == (320, 240)


# --- background indexer ------------------------------------------------------

def wait_idle(indexer, timeout=30):
    end = time.time() + timeout
    while time.time() < end:
        if not indexer.is_running():
            return indexer.snapshot()
        time.sleep(0.05)
    raise AssertionError("indexer did not finish")


def test_indexer_runs_scan_and_steps(tmp_path, resolver, conn):
    seen = []
    jobs.set_stages([jobs.Stage("s", 1, lambda c, items: seen.extend(items) or {i.content_id: None for i in items})])
    lib = tmp_path / "lib"
    make_photo(lib / "a.jpg")
    make_photo(lib / "b.jpg", color=(1, 2, 3))
    resolver.plug("vol", lib)
    add_root(conn, resolver, str(lib))

    ix = Indexer(tmp_path / "data" / "index.sqlite", lambda: resolver)
    assert ix.start()
    snap = wait_idle(ix)
    assert len(seen) == 2
    assert snap["summary"]["found"] == 2 and snap["summary"]["s"] == {"done": 2, "failed": 0}
    assert snap["phase"] == "idle" and not snap["running"]


def test_indexer_stop_keeps_finished_work(tmp_path, resolver, conn):
    def slow(c, items):
        time.sleep(0.05)
        return {i.content_id: None for i in items}

    stage = jobs.Stage("slow", 1, slow, batch_size=1)
    jobs.set_stages([stage])
    lib = tmp_path / "lib"
    for i in range(40):
        make_photo(lib / f"{i}.jpg", (8, 8), (i, i, i))
    resolver.plug("vol", lib)
    add_root(conn, resolver, str(lib))
    ix = Indexer(tmp_path / "data" / "index.sqlite", lambda: resolver)
    ix.start()
    # "done" also counts files during the scan: wait for the step itself.
    end = time.time() + 30
    while not (ix.snapshot()["phase"] == "slow" and ix.snapshot()["done"] >= 3) and time.time() < end:
        time.sleep(0.01)
    ix.stop()
    snap = wait_idle(ix)
    assert snap["summary"].get("stopped")
    done = conn.execute("SELECT COUNT(*) FROM stage_state WHERE status='done'").fetchone()[0]
    pending = conn.execute("SELECT COUNT(*) FROM stage_state WHERE status='pending'").fetchone()[0]
    assert 3 <= done < 40 and done + pending == 40


def test_indexer_reports_missing_tool(tmp_path, resolver, conn):
    def check(c):
        raise RuntimeError("ExifTool was not found.\nmore help")

    jobs.set_stages([jobs.Stage("needs_tool", 1, lambda c, i: {}, check=check)])
    lib = tmp_path / "lib"
    make_photo(lib / "a.jpg")
    resolver.plug("vol", lib)
    add_root(conn, resolver, str(lib))
    ix = Indexer(tmp_path / "data" / "index.sqlite", lambda: resolver)
    ix.start()
    snap = wait_idle(ix)
    assert snap["skipped_steps"] == [{"step": "needs_tool", "reason": "ExifTool was not found.", "off": False}]


# --- local server --------------------------------------------------------------

@pytest.fixture
def server(tmp_path, resolver):
    jobs.set_stages([thumbs.STAGE])
    lib = tmp_path / "phone"
    make_photo(lib / "DCIM" / "Camera" / "IMG_20240501_123045.jpg")
    make_photo(lib / "WhatsApp" / "Media" / "WhatsApp Images" / "IMG-20230102-WA0001.jpg", color=(9, 9, 9))
    resolver.plug("vol", lib)
    srv = AppServer(tmp_path / "data", resolver_factory=lambda: resolver)
    srv.start()
    srv.lib = lib
    yield srv
    srv.stop()


def call(srv, method, path, body=None, token=True, host=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["X-Token"] = srv.token
    if host:
        headers["Host"] = host
    req = urllib.request.Request(
        f"http://127.0.0.1:{srv.port}{path}", method=method, headers=headers,
        data=json.dumps(body).encode() if body is not None else None,
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if r.headers.get_content_type() == "application/json" else raw), r.headers
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}"), e.headers



def test_unexpected_error_shows_a_plain_message(server, monkeypatch, caplog):
    """A crash in a request: the details go to the log, the page gets a plain message and a code."""
    import imagesorter.server as server_mod

    def boom(h):
        raise OSError(2, "No such file", str(server.lib / "secret" / "path.db"))

    monkeypatch.setattr(server_mod, "ROUTES", [("GET", r"/api/state", boom)])
    with caplog.at_level("ERROR", logger="imagesorter.server"):
        status, body, headers = call(server, "GET", "/api/state")
    assert status == 500
    assert body["error"].startswith("Something went wrong.") and body["code"] in body["error"]
    assert "OSError" not in body["error"] and "secret" not in body["error"]
    assert "Python" not in (headers.get("Server") or "")
    assert any(body["code"] in r.getMessage() and r.exc_info for r in caplog.records)

def test_server_requires_token_and_local_host(server):
    assert call(server, "GET", "/api/state", token=False)[0] == 403
    assert call(server, "GET", "/api/state", host="evil.example:80")[0] == 403
    status, page, _ = call(server, "GET", "/", token=False)
    assert status == 200 and b"ImageSorter" in page
    assert call(server, "GET", "/ui/../server.py", token=False)[0] == 404


def test_server_add_folder_index_and_browse(server):
    status, data, _ = call(server, "POST", "/api/roots", {"path": str(server.lib)})
    assert status == 200 and data["created"]
    wait_idle(server.indexer)

    status, data, _ = call(server, "GET", "/api/media?limit=10")
    assert data["total"] == 2
    assert [i["source"] for i in data["items"]] == [None, None] or len(data["items"]) == 2
    first = data["items"][0]
    assert first["thumb"] and first["online"]

    status, data, _ = call(server, "GET", "/api/facets")
    assert sum(s["count"] for s in data["sources"]) == 2

    status, data, _ = call(server, "GET", "/api/media?q=WA0001")
    assert data["total"] == 1

    status, raw, headers = call(server, "GET", f"/thumb/{first['id']}")
    assert status == 200 and headers["Content-Type"] == "image/webp" and raw[:4] == b"RIFF"

    status, detail, _ = call(server, "GET", f"/api/media/{first['id']}")
    assert detail["preview"]["type"] == "image" and detail["files"][0]["online"]

    status, data, _ = call(server, "GET", "/api/roots")
    assert data["roots"][0]["files"] == 2 and data["roots"][0]["online"]


def test_server_range_requests(server):
    call(server, "POST", "/api/roots", {"path": str(server.lib)})
    wait_idle(server.indexer)
    item = call(server, "GET", "/api/media?limit=1")[1]["items"][0]
    req = urllib.request.Request(
        f"http://127.0.0.1:{server.port}/file/{item['id']}",
        headers={"X-Token": server.token, "Range": "bytes=0-9"},
    )
    with urllib.request.urlopen(req) as r:
        assert r.status == 206 and len(r.read()) == 10
        assert r.headers["Content-Range"].startswith("bytes 0-9/")


def test_server_rejects_bad_folder(server):
    status, data, _ = call(server, "POST", "/api/roots", {"path": str(server.lib / "nope")})
    assert status == 400 and "does not exist" in data["error"]


def test_server_settings(server):
    assert call(server, "POST", "/api/settings", {"key": "honor_nomedia", "value": False})[0] == 200
    assert call(server, "GET", "/api/settings")[1]["honor_nomedia"] is False
    assert call(server, "POST", "/api/settings", {"key": "bogus", "value": 1})[0] == 400
    assert call(server, "POST", "/api/settings", {"key": "exiftool", "value": "/no/such/exiftool"})[0] == 400


def test_server_update_check(server, monkeypatch):
    from imagesorter import updates

    monkeypatch.setattr(updates, "check", lambda: {"current": "0.3.0", "latest": "9.0.0", "newer": True,
                                                   "url": updates.RELEASES_PAGE, "notes": ""})
    status, body, _ = call(server, "GET", "/api/update")
    assert status == 200 and body["newer"]

    def offline():
        raise updates.UpdateError("Could not reach GitHub.")

    monkeypatch.setattr(updates, "check", offline)
    status, body, _ = call(server, "GET", "/api/update")
    assert status == 502 and "GitHub" in body["error"]

    opened = []
    monkeypatch.setattr("webbrowser.open", opened.append)
    assert call(server, "POST", "/api/update/open", {"url": "https://evil.example/"})[0] == 200
    assert opened == [updates.RELEASES_PAGE]


def test_offline_drive_still_listed(server, resolver):
    call(server, "POST", "/api/roots", {"path": str(server.lib)})
    wait_idle(server.indexer)
    resolver.unplug("vol")
    server.refresh_volumes_soon(force=True)
    data = call(server, "GET", "/api/media")[1]
    assert data["total"] == 2 and not any(i["online"] for i in data["items"])
    detail = call(server, "GET", f"/api/media/{data['items'][0]['id']}")[1]
    assert detail["preview"]["type"] == "offline"
    assert call(server, "GET", f"/file/{data['items'][0]['id']}")[0] == 409


# --- self-check (what the Windows build runs on the packaged exe) -------------

@needs_exiftool
def test_self_check(tmp_path):
    from imagesorter import selfcheck

    jobs.set_stages(None)  # the real steps: dates/places and previews
    srv = AppServer(tmp_path / "data")
    srv.start()
    try:
        report = selfcheck.run(srv, tmp_path / "data")
    finally:
        srv.stop()
    assert report.ok, [s for s in report.steps if s["result"] == "FAILED"]
    assert any(s["step"] == "library" and s["result"] == "ok" for s in report.steps)
    for step in ("phone pairing", "phone stars", "gps log", "languages"):
        assert any(s["step"] == step and s["result"] == "ok" for s in report.steps), step
    if HAS_FFMPEG:
        assert any(s["step"] == "kept video frames" and s["result"] == "ok" for s in report.steps)


def test_server_set_place_by_hand(server):
    make_photo(server.lib / "DCIM" / "Camera" / "IMG_20240501_130000.jpg", color=(20, 200, 20))
    call(server, "POST", "/api/roots", {"path": str(server.lib)})
    wait_idle(server.indexer)
    items = call(server, "GET", "/api/media?limit=10")[1]["items"]
    hexid = next(i["id"] for i in items if "Camera" in call(server, "GET", f"/api/media/{i['id']}")[1]["files"][0]["path"])
    status, found, _ = call(server, "GET", "/api/places/find?q=Teneri")
    assert status == 200 and found["places"][0]["name"] == "Tenerife" and found["places"][0]["level"] == "area"
    scope = call(server, "GET", f"/api/media/{hexid}/place")[1]
    assert scope["day"] == 1 and scope["folder"] == 2 and scope["folder_name"] == "Camera"   # no dates read here
    status, r, _ = call(server, "POST", f"/api/media/{hexid}/place", {"place": found["places"][0], "scope": "folder"})
    assert status == 200 and r["count"] == 2 and r["place"]["area"] == "Tenerife" and r["place"]["manual"]
    assert call(server, "GET", "/api/media?area=Tenerife")[1]["total"] == 2
    assert call(server, "GET", "/api/media?q=Teneriffa")[1]["total"] == 2           # its German name finds it
    assert call(server, "GET", "/api/places")[1]["countries"][0]["areas"] == [{"name": "Tenerife", "count": 2}]
    assert call(server, "POST", f"/api/media/{hexid}/place", {"place": {"level": "town", "id": -5}})[0] == 400
    call(server, "POST", f"/api/media/{hexid}/place", {"place": None, "scope": "folder"})
    assert call(server, "GET", f"/api/media/{hexid}")[1]["place"] is None


def test_server_dates_for_the_calendar(server):
    from test_places import add
    with server.db() as conn:
        for cid, taken, kind in [("c1:" + "a" * 32, "2024-12-24T10:00:00", "photo"), ("c1:" + "b" * 32, "2024-12-24T11:00:00", "video"),
                                 ("c1:" + "c" * 32, "2024-12-18T09:00:00", "photo"), ("c1:" + "d" * 32, "2023-12-24T09:00:00", "photo"),
                                 ("c1:" + "e" * 32, "2025-01-02T09:00:00", "photo")]:
            add(conn, cid, taken, kind=kind)
        add(conn, "c1:" + "f" * 32, "2025-03-01T09:00:00", ts="mtime")          # a file date only
    r = call(server, "GET", "/api/dates?month=2024-12&year=2024&around=2024-12-24")[1]
    assert r["months"] == [["2025-01", 1, 0], ["2024-12", 3, 1], ["2023-12", 1, 0]] and r["undated"] == 1
    assert r["days"]["2024-12-24"] == {"n": 2, "videos": 1, "cover": "a" * 32}             # a photo to show, not the video
    assert r["year_days"] == {"2024-12-18": 1, "2024-12-24": 2}
    assert r["prev"] == "2024-12-18" and r["next"] == "2025-01-02"
    assert r["other_years"] == [{"year": "2023", "n": 1, "videos": 0}]
    assert call(server, "GET", "/api/dates?kind=video")[1]["months"] == [["2024-12", 1, 1]]
    # The fullscreen calendar: several pictures of each day, and a photo of each day of a year.
    r = call(server, "GET", "/api/dates?month=2024-12&per=6")[1]
    assert r["days"]["2024-12-24"]["covers"] == ["a" * 32, "b" * 32] and r["days"]["2024-12-18"]["covers"] == ["c" * 32]
    assert "covers" not in call(server, "GET", "/api/dates?month=2024-12")[1]["days"]["2024-12-24"]
    assert call(server, "GET", "/api/dates?year=2024&covers=1")[1]["year_covers"] == {"2024-12-18": "c" * 32, "2024-12-24": "a" * 32}
    assert call(server, "GET", "/api/media?md=12-24")[1]["total"] == 3
    assert call(server, "GET", "/api/media?from=2024-12-18&to=2024-12-24")[1]["total"] == 3


def test_server_refuses_bad_content_length(server):
    import socket
    s = socket.create_connection(("127.0.0.1", server.port), timeout=10)
    s.sendall(f"POST /api/settings HTTP/1.1\r\nHost: 127.0.0.1:{server.port}\r\nX-Token: {server.token}\r\n"
              "Content-Type: application/json\r\nContent-Length: -1\r\n\r\n{}".encode())
    head = s.recv(200)
    s.close()
    assert head.startswith(b"HTTP/1.0 400") or head.startswith(b"HTTP/1.1 400")
