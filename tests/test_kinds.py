"""What a file is (camera, screenshot, screen recording, downloaded), the Recycle Bin, download
speed and time left, Settings → Downloads and space, and installing Tailscale / Syncthing.
No network: winget and the Recycle Bin are replaced."""

from __future__ import annotations

import io
import time

import pytest

from imagesorter import places, programs, trash
from imagesorter.ai import models as ai_models
from imagesorter.stages import origin

from conftest import needs_exiftool
from test_app import call, server, wait_idle  # noqa: F401 - the server fixture


def kind(rel, k="photo", mime="image/jpeg", w=4000, h=3000, make=None, model=None, tags=None, host=None, cams=None):
    return origin.detect([rel] if isinstance(rel, str) else rel, k, mime, w, h, make, model, tags or {}, host, cams)[0]


# -- what a file is ------------------------------------------------------------------------------

def test_names_folders_and_iphone_note_mark_screenshots_and_recordings():
    assert kind("Pictures/Screenshots/Screenshot_20240501-101010.png", mime="image/png") == "screenshot"
    assert kind("Bilder/Bildschirmfoto 2024-05-01 um 10.10.10.png", mime="image/png") == "screenshot"
    assert kind("Desktop/Capture d’écran 2024-05-01.png", mime="image/png") == "screenshot"
    assert kind("DCIM/100APPLE/RPReplay_Final1714550000.mp4", k="video", w=886, h=1920) == "screen_recording"
    assert kind("Movies/Screen Recording 2024-05-01 at 10.10.10.mov", k="video", w=1920, h=1080) == "screen_recording"
    assert kind("DCIM/Screen recordings/clip.mp4", k="video", w=1080, h=1920) == "screen_recording"
    iphone = {"XMP:UserComment": "Screenshot"}
    assert kind("DCIM/100APPLE/IMG_1234.PNG", mime="image/png", w=1170, h=2532, tags=iphone) == "screenshot"


def test_camera_data_or_camera_folder_means_camera():
    assert kind("DCIM/Camera/IMG_20240501_101010.jpg", make="samsung", model="SM-S911B") == "camera"
    assert kind("DCIM/Camera/IMG_20240501_101010.jpg") == "camera"                 # stripped, but a camera's
    assert kind("Holiday/P1000123.JPG", make="Panasonic", model="DMC-TZ100") == "camera"
    # A WhatsApp photo says nothing about what it is.
    assert kind("WhatsApp/Media/WhatsApp Images/IMG-20240501-WA0001.jpg", w=1600, h=1200) is None


def test_the_shape_of_a_screen_without_camera_data():
    # A screenshot someone sent on WhatsApp: as tall as a phone screen.
    assert kind("WhatsApp/Media/WhatsApp Images/IMG-20240501-WA0002.jpg", w=720, h=1600) == "screenshot"
    assert kind("Exports/clip.mp4", k="video", w=1080, h=2400) == "screen_recording"
    assert kind("Desktop/image.png", mime="image/png", w=1920, h=1080) == "screenshot"
    # Not screens: a camera's 16:9 video, a JPEG panorama, a small sticker, a phone photo in 20:9 with camera data.
    assert kind("Exports/clip.mp4", k="video", w=1080, h=1920) is None
    assert kind("Exports/pano.jpg", w=8000, h=2000) is None
    assert kind("Stickers/s.png", mime="image/png", w=300, h=700) is None
    assert kind("DCIM/Camera/x.jpg", w=1080, h=2400, make="Google", model="Pixel 8") == "camera"


def test_downloads_by_windows_note_folder_or_web_format():
    assert kind("Pictures/Holiday/wallpaper.jpg", host="example.com") == "download"
    assert kind("Users/me/Downloads/sunset.jpg") == "download"
    assert kind("Pictures/Saved Pictures/meme.jpg") == "download"
    assert kind("Pictures/funny.webp", mime="image/webp", w=800, h=800) == "download"
    # Someone else's camera in Downloads (a stock photo) is a download; your own camera is not.
    mine = {("Apple", "iPhone 13")}
    assert kind("Downloads/IMG_0001.jpg", make="Canon", model="EOS 5D", cams=mine) == "download"
    assert kind("Downloads/IMG_0001.jpg", make="Apple", model="iPhone 13", cams=mine) == "camera"
    assert kind("Pictures/x.jpg", make="Apple", model="iPhone 13", host="photos.google.com", cams=mine) == "camera"
    # Telegram Desktop saves into Downloads/Telegram Desktop: that is Telegram, not a download.
    assert kind("Downloads/Telegram Desktop/photo_2024-05-01_10-10-10.jpg") is None
    # A screenshot in Downloads is still a screenshot.
    assert kind("Downloads/Screenshot 2024-05-01 101010.png", mime="image/png") == "screenshot"


def test_mark_of_the_web_needs_a_website(tmp_path, monkeypatch):
    monkeypatch.setattr(origin, "IS_WINDOWS", False)
    assert origin.mark_of_the_web(str(tmp_path / "x.jpg")) is None


# -- places: downloads get none, screenshots lend none ------------------------------------------

def _media(conn, cid, rel, *, origin_kind=None, gps=None, taken="2024-05-01T12:00:00", src="camera", ts="exif"):
    conn.execute(
        "INSERT INTO media(content_id, kind, size, created_at, taken_local, taken_sort, time_source, gps_lat, gps_lon,"
        " source_app) VALUES (?,?,?,?,?,?,?,?,?,?)",
        (cid, "photo", 1, 0, taken, taken, ts, *(gps or (None, None)), src))
    vol = conn.execute("SELECT volume_id FROM volumes").fetchone()
    if vol is None:
        conn.execute("INSERT INTO volumes(guid, label, last_mount, is_online) VALUES ('posix:/v', 'v', '/v', 1)")
        vol = conn.execute("SELECT volume_id FROM volumes").fetchone()
    conn.execute(
        "INSERT INTO files(volume_id, rel_path, rel_key, name, size, mtime_ns, kind, content_id, status, first_seen_at,"
        " updated_at) VALUES (?,?,?,?,1,1,'photo',?,'present',0,0)", (vol[0], rel, rel.lower(), rel.rsplit("/", 1)[-1], cid))
    if origin_kind:
        conn.execute("INSERT INTO media_origin(content_id, origin, why) VALUES (?,?,'test')", (cid, origin_kind))


def test_downloads_get_no_place_and_screenshots_borrow_none(conn):
    lisbon = (38.7223, -9.1393)
    _media(conn, "c1:" + "1" * 32, "Trip/IMG_1.jpg", gps=lisbon, taken="2024-05-01T12:00:00")
    _media(conn, "c1:" + "2" * 32, "Trip/IMG_2.jpg", taken="2024-05-01T12:10:00")           # borrows
    _media(conn, "c1:" + "3" * 32, "Trip/shot.png", taken="2024-05-01T12:05:00", origin_kind="screenshot")
    _media(conn, "c1:" + "4" * 32, "Trip/web.jpg", gps=(48.8566, 2.3522), taken="2024-05-01T12:06:00",
           origin_kind="download")
    places.update(conn, force=True)
    got = {r[0][3]: r[1] for r in conn.execute("SELECT content_id, how FROM media_place")}
    assert got.get("1") == "gps" and got.get("2") == "nearby"
    assert "3" not in got and "4" not in got


@needs_exiftool
def test_kind_filter_and_api(server):
    from imagesorter import jobs
    from imagesorter.stages import metadata, thumbs
    jobs.set_stages([metadata.STAGE, origin.STAGE, thumbs.STAGE])
    lib = server.lib
    (lib / "Downloads").mkdir(exist_ok=True)
    from test_app import make_photo
    make_photo(lib / "Downloads" / "web.jpg", color=(10, 200, 30))
    make_photo(lib / "Screenshots" / "Screenshot_20240501-101010.jpg", color=(200, 10, 30))
    call(server, "POST", "/api/roots", {"path": str(lib)})
    wait_idle(server.indexer)
    facets = call(server, "GET", "/api/facets")[1]
    assert facets["made"].get("download") == 1 and facets["made"].get("screenshot") == 1
    shots = call(server, "GET", "/api/media?made=screenshot")[1]
    assert shots["total"] == 1 and shots["items"][0]["made"] == "screenshot"
    web = call(server, "GET", "/api/media?made=download")[1]["items"][0]
    detail = call(server, "GET", f"/api/media/{web['id']}")[1]
    assert detail["made"]["origin"] == "download" and "downloads" in detail["made"]["why"]


# -- Recycle Bin ----------------------------------------------------------------------------------

def test_recycle_bin_moves_only_known_copies_and_the_index_lets_go(server, monkeypatch):
    moved = []

    def fake_bin(path):
        moved.append(path)
        import os
        os.remove(path)

    monkeypatch.setattr(trash, "available", lambda: True)
    monkeypatch.setattr(trash, "to_bin", fake_bin)
    call(server, "POST", "/api/roots", {"path": str(server.lib)})
    wait_idle(server.indexer)
    state = call(server, "GET", "/api/state")[1]
    assert state["can_trash"] is True
    items = call(server, "GET", "/api/media")[1]["items"]
    first = items[0]["id"]
    # A path the index does not have for this item is never touched.
    status, r, _ = call(server, "POST", "/api/trash", {"files": [{"id": first, "path": "/etc/passwd"}]})
    assert status == 200 and r["moved"] == 0 and moved == []
    assert call(server, "POST", "/api/trash", {"ids": ["../x"]})[0] == 400
    status, r, _ = call(server, "POST", "/api/trash", {"ids": [first]})
    assert status == 200 and r["moved"] == 1 and len(moved) == 1
    left = call(server, "GET", "/api/media")[1]
    assert first not in [i["id"] for i in left["items"]] and left["total"] == len(items) - 1


def test_recycle_bin_refuses_and_reports(server, monkeypatch):
    monkeypatch.setattr(trash, "available", lambda: True)

    def refuse(path):
        raise trash.TrashError("USB sticks and memory cards have no Recycle Bin.")

    monkeypatch.setattr(trash, "to_bin", refuse)
    call(server, "POST", "/api/roots", {"path": str(server.lib)})
    wait_idle(server.indexer)
    first = call(server, "GET", "/api/media")[1]["items"][0]["id"]
    r = call(server, "POST", "/api/trash", {"ids": [first]})[1]
    assert r["moved"] == 0 and "no Recycle Bin" in r["failed"][0]["reason"]
    assert call(server, "GET", "/api/media")[1]["items"][0]["id"] == first     # still there


def test_trash_why_not_off_windows(monkeypatch):
    monkeypatch.setattr(trash, "IS_WINDOWS", False)
    monkeypatch.setattr(trash.shutil, "which", lambda name: None)
    assert trash.available() is False and trash.why_not("/x") is not None
    with pytest.raises(trash.TrashError):
        trash.to_bin("/x")


# -- download speed, time left, and the overview -------------------------------------------------

class _Slow(io.BytesIO):
    status = 200

    def read(self, n=-1):
        time.sleep(0.02)
        return super().read(min(n, 64 << 10))

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_download_reports_speed_and_time_left(tmp_path):
    import hashlib
    blob = b"x" * (3 << 20)
    f = ai_models.ModelFile("w.bin", "w.bin", len(blob), hashlib.sha256(blob).hexdigest())
    spec = ai_models.ModelSpec("t", "T", "", "r", "rev", (f,), 1, 1, 0.0, 0.0)
    seen = []
    dl = ai_models.Downloader(tmp_path, opener=lambda req, timeout: _Slow(blob))
    orig = dl._tick

    def tick(n):
        orig(n)
        seen.append(dl.snapshot())

    dl._tick = tick
    dl.CHUNK = 64 << 10
    dl.WINDOW = 0.1
    dl._state.update(running=True, total=len(blob))
    dl.download(spec)
    rated = [s for s in seen if s["rate"]]
    assert rated and rated[-1]["rate"] > 0 and rated[-1]["eta_s"] is not None
    ai_models.save_speed(tmp_path, 5e6)
    assert ai_models.last_speed(tmp_path) == 5e6


def test_space_and_programs_api(server, monkeypatch):
    monkeypatch.setattr(programs, "installed", lambda key: key == "tailscale")
    monkeypatch.setattr(programs.tools, "winget_available", lambda: True)
    calls = []
    monkeypatch.setattr(programs, "winget_install", lambda pid, timeout=900: (calls.append(pid) or (True, "ok")))
    status, sp, _ = call(server, "GET", "/api/space")
    assert status == 200 and sp["space"]["total"] > 0 and "free" in sp["space"]
    assert sp["programs"]["tailscale"]["installed"] and not sp["programs"]["syncthing"]["installed"]
    assert sp["programs"]["tailscale"]["phone"][0]["qr"].startswith("<svg")
    assert call(server, "POST", "/api/programs/syncthing/install")[0] == 200
    for _ in range(50):
        if not call(server, "GET", "/api/space")[1]["installer"]["running"]:
            break
        time.sleep(0.05)
    assert calls == ["BillStewart.SyncthingWindowsSetup"]
    assert call(server, "POST", "/api/programs/other/install")[0] == 404


# -- kinds worked out for files that say nothing; kinds set by hand ------------------------------

def test_twins_lend_their_kind_and_hand_wins(conn, monkeypatch):
    from imagesorter import backup, dupes, kinds

    _media(conn, "c1:" + "a" * 32, "DCIM/Camera/IMG_20240501_120000.jpg", origin_kind="camera")
    _media(conn, "c1:" + "b" * 32, "WhatsApp/Media/WhatsApp Images/IMG-20240502-WA0001.jpg", src="whatsapp")
    _media(conn, "c1:" + "c" * 32, "WhatsApp/Media/WhatsApp Images/IMG-20240502-WA0002.jpg", src="whatsapp")
    monkeypatch.setattr(dupes, "find_groups", lambda c: {"similar": [{"items": ["a" * 32, "b" * 32], "best": "a" * 32}],
                                                         "series": [], "hashed": 3})
    kinds.update(conn, force=True)
    row = conn.execute("SELECT origin, how, why FROM media_kind WHERE content_id=?", ("c1:" + "b" * 32,)).fetchone()
    assert row["origin"] == "camera" and row["how"] == "twin" and "IMG_20240501_120000.jpg" in row["why"]
    assert conn.execute("SELECT origin FROM media_kind WHERE content_id=?", ("c1:" + "c" * 32,)).fetchone()[0] is None

    # By hand wins over everything, "none" too, and the backup keeps it.
    kinds.set_by_hand(conn, ["c1:" + "b" * 32], "screenshot", 1.0)
    kinds.set_by_hand(conn, ["c1:" + "a" * 32], "none", 1.0)
    got = {r[0][3]: (r[1], r[2]) for r in conn.execute("SELECT content_id, origin, how FROM media_kind")}
    assert got["b"] == ("screenshot", "hand") and got["a"] == (None, "hand")
    data = backup.export(conn)
    assert {"c": "b" * 32, "kind": "screenshot"} in data["kinds"] and {"c": "a" * 32, "kind": "none"} in data["kinds"]
    kinds.set_by_hand(conn, ["c1:" + "b" * 32, "c1:" + "a" * 32], None, 2.0)     # let ImageSorter decide again
    assert conn.execute("SELECT origin FROM media_kind WHERE content_id=?", ("c1:" + "a" * 32,)).fetchone()[0] == "camera"
    assert backup.restore(conn, backup.parse(__import__("json").dumps(data)))["kinds"] == 2
    assert conn.execute("SELECT origin FROM media_kind WHERE content_id=?", ("c1:" + "b" * 32,)).fetchone()[0] == "screenshot"


def test_kind_from_the_picture_needs_a_clear_winner():
    import numpy as np

    from imagesorter import kinds

    e = np.eye(4, dtype=np.float32)
    prompts = {"camera": e[[0]], "screenshot": e[[1]], "download": e[[2]]}
    assert kinds.classify(np.array([0.9, 0.1, 0.0, 0.4], np.float32), prompts) == "camera"
    assert kinds.classify(np.array([0.5, 0.49, 0.0, 0.7], np.float32), prompts) is None     # too close to call


@needs_exiftool
def test_kind_api_by_hand(server):
    from imagesorter import jobs
    from imagesorter.stages import metadata, thumbs
    jobs.set_stages([metadata.STAGE, origin.STAGE, thumbs.STAGE])
    call(server, "POST", "/api/roots", {"path": str(server.lib)})
    wait_idle(server.indexer)
    wa = next(i["id"] for i in call(server, "GET", "/api/media?source=whatsapp")[1]["items"])
    assert call(server, "GET", f"/api/media/{wa}")[1]["made"] is None
    assert call(server, "POST", "/api/kind", {"ids": [wa], "origin": "robot"})[0] == 400
    assert call(server, "POST", "/api/kind", {"ids": [wa], "origin": "download"})[0] == 200
    made = call(server, "GET", f"/api/media/{wa}")[1]["made"]
    assert made["origin"] == "download" and made["how"] == "hand"
    assert call(server, "GET", "/api/media?made=download")[1]["total"] == 1
    call(server, "POST", "/api/kind", {"ids": [wa], "origin": "none"})
    assert call(server, "GET", f"/api/media/{wa}")[1]["made"]["how"] == "hand"
    assert call(server, "GET", "/api/media?made=unknown")[1]["total"] >= 1
