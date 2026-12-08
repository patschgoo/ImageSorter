"""XMP sidecars: written next to the photos, readable by ExifTool (as Lightroom and digiKam read them),
sidecars of other programs only changed in ImageSorter's own values, and Remove taking it all back."""

from __future__ import annotations

import json
import shutil
import subprocess
import time

import pytest

from imagesorter import xmp
from imagesorter.db import set_setting
from imagesorter.scanner import add_root, scan_all

from test_app import call, make_photo, server, wait_idle  # noqa: F401 - the server fixture

pytestmark = pytest.mark.skipif(shutil.which("exiftool") is None, reason="needs exiftool on PATH")


def _cid(conn, name):
    return conn.execute("SELECT content_id FROM files WHERE name=?", (name,)).fetchone()[0]


def _read(path):
    out = subprocess.run(["exiftool", "-j", "-n", "-G1", "-struct", str(path)], capture_output=True, check=True)
    return json.loads(out.stdout)[0]


class _Lib:
    """The index connection, with the library folder."""

    def __init__(self, conn, lib):
        self.conn, self.lib = conn, lib

    def __getattr__(self, name):
        return getattr(self.conn, name)


@pytest.fixture
def lib(tmp_path, resolver, conn):
    lib = tmp_path / "lib"
    make_photo(lib / "a" / "IMG_1.jpg", color=(1, 2, 3))
    make_photo(lib / "a" / "IMG_2.jpg", color=(4, 5, 6))
    make_photo(lib / "a" / "plain.jpg", color=(7, 8, 9))
    make_photo(lib / "b" / "LR_1.jpg", color=(9, 1, 1))
    resolver.plug("vol", lib)
    add_root(conn, resolver, str(lib))
    scan_all(conn, resolver)
    one, two, lr = _cid(conn, "IMG_1.jpg"), _cid(conn, "IMG_2.jpg"), _cid(conn, "LR_1.jpg")
    t = time.time()
    conn.execute("INSERT INTO favorites VALUES (?,?)", (one, t))
    conn.execute("INSERT INTO favorites VALUES (?,?)", (lr, t))
    conn.execute("INSERT INTO albums(album_id, name, created_at) VALUES (1, 'Holiday', ?)", (t,))
    conn.executemany("INSERT INTO album_items VALUES (1, ?, ?)", [(one, t), (two, t), (lr, t)])
    conn.execute("INSERT INTO persons(person_id, name, hidden, created_at) VALUES (1, 'Mia', 0, ?), (2, 'Secret', 1, ?)", (t, t))
    conn.execute("UPDATE media SET width=400, height=300 WHERE content_id=?", (one,))
    conn.execute("INSERT INTO faces(content_id, t, x, y, w, h, score, vec, person_id, created_at)"
                 " VALUES (?, -1, 0.1, 0.2, 0.2, 0.3, 0.9, x'00', 1, ?), (?, -1, 0.5, 0.5, 0.1, 0.1, 0.9, x'00', 2, ?)",
                 (one, t, one, t))
    conn.execute("INSERT INTO media_place(content_id, lat, lon, how, level, city, region, country, cc)"
                 " VALUES (?, 41.9, 12.5, 'log', 'point', 'Rome', 'Lazio', 'Italy', 'it')", (one,))
    conn.execute("UPDATE media SET taken_local='2023-04-05T10:00:00', tz_offset_min=120, time_source='filename'"
                 " WHERE content_id=?", (two,))
    # A sidecar Lightroom made: its rating and keyword must stay.
    subprocess.run(["exiftool", "-q", "-o", str(lib / "b" / "LR_1.jpg.xmp"), "-XMP-xmp:Rating=3",
                    "-XMP-dc:Subject=Lightroom", "-XMP-crs:Exposure2012=+0.50", str(lib / "b" / "LR_1.jpg")], check=True)
    set_setting(conn, xmp.SETTING, "yes")
    conn.commit()
    return _Lib(conn, lib)


def test_sidecar_names():
    assert xmp.sidecar_name("IMG_1.CR2") == "IMG_1.xmp"
    assert xmp.sidecar_name("IMG_1.CR2", raw_twin=True) == "IMG_1.CR2.xmp"
    assert xmp.sidecar_name("IMG_1.JPG") == "IMG_1.JPG.xmp"
    assert xmp.sidecar_name("clip.mp4") == "clip.mp4.xmp"


def test_writes_what_is_known(lib):
    st = xmp.sync(lib)
    a = lib.lib / "a"
    assert st["written"] == 3 and not (a / "plain.jpg.xmp").exists()     # nothing to say: no sidecar
    one = _read(a / "IMG_1.jpg.xmp")
    assert one["XMP-xmp:Rating"] == 5
    assert set(one["XMP-dc:Subject"]) == {"Holiday", "Mia", "Italy", "Rome"}
    assert "Secret" not in json.dumps(one)                                # hidden people never
    assert set(one["XMP-lr:HierarchicalSubject"]) >= {"Albums|Holiday", "People|Mia", "Places|Italy|Rome"}
    assert "People/Mia" in one["XMP-digiKam:TagsList"]
    assert one["XMP-photoshop:City"] == "Rome" and one["XMP-iptcCore:CountryCode"] == "IT"
    assert abs(one["XMP-exif:GPSLatitude"] - 41.9) < 1e-4 and abs(one["XMP-exif:GPSLongitude"] - 12.5) < 1e-4
    region = one["XMP-mwg-rs:RegionInfo"]["RegionList"][0]
    assert region["Name"] == "Mia" and abs(region["Area"]["X"] - 0.2) < 1e-6 and abs(region["Area"]["Y"] - 0.35) < 1e-6
    two = _read(a / "IMG_2.jpg.xmp")
    assert two["XMP-exif:DateTimeOriginal"] == "2023:04:05 10:00:00+02:00"
    assert "XMP-xmp:Rating" not in two
    assert xmp.sync(lib)["written"] == 0                                   # nothing changed: nothing written


def test_other_programs_values_stay(lib):
    xmp.sync(lib)
    lr = _read(lib.lib / "b" / "LR_1.jpg.xmp")
    assert lr["XMP-xmp:Rating"] == 3                                       # Lightroom's rating stays
    assert set(lr["XMP-dc:Subject"]) == {"Lightroom", "Holiday"}
    assert float(lr["XMP-crs:Exposure2012"]) == 0.5                              # and its develop settings
    # The album is renamed: only ImageSorter's keyword changes.
    lib.execute("UPDATE albums SET name='Summer' WHERE album_id=1")
    lib.commit()
    xmp.sync(lib)
    lr = _read(lib.lib / "b" / "LR_1.jpg.xmp")
    assert set(lr["XMP-dc:Subject"]) == {"Lightroom", "Summer"} and lr["XMP-xmp:Rating"] == 3
    # Someone removes "Summer" in Lightroom: ImageSorter does not put it back.
    subprocess.run(["exiftool", "-q", "-overwrite_original", "-XMP-dc:Subject-=Summer", str(lib.lib / "b" / "LR_1.jpg.xmp")], check=True)
    lib.execute("UPDATE media SET taken_local='2020-01-01T00:00:00', time_source='nearby' WHERE content_id=?",
                (_cid(lib, "LR_1.jpg"),))
    lib.commit()
    xmp.sync(lib)
    lr = _read(lib.lib / "b" / "LR_1.jpg.xmp")
    assert set(lr["XMP-dc:Subject"]) == {"Lightroom"} and lr["XMP-exif:DateTimeOriginal"].startswith("2020:01:01")


def test_changes_follow_and_remove_takes_it_back(lib):
    xmp.sync(lib)
    a = lib.lib / "a"
    lib.execute("DELETE FROM favorites WHERE content_id=?", (_cid(lib, "IMG_1.jpg"),))
    lib.execute("DELETE FROM album_items WHERE content_id=?", (_cid(lib, "IMG_2.jpg"),))
    lib.commit()
    xmp.sync(lib)
    assert "XMP-xmp:Rating" not in _read(a / "IMG_1.jpg.xmp")
    assert "XMP-dc:Subject" not in _read(a / "IMG_2.jpg.xmp")
    # A sidecar ImageSorter made, changed by digiKam: from now on only ImageSorter's values change.
    subprocess.run(["exiftool", "-q", "-overwrite_original", "-XMP-dc:Subject+=digiKam", str(a / "IMG_1.jpg.xmp")], check=True)
    st = xmp.remove_all(lib)
    assert st["failed"] == 0
    assert not (a / "IMG_2.jpg.xmp").exists()                             # ours, unchanged: deleted
    left = _read(a / "IMG_1.jpg.xmp")
    assert left.get("XMP-dc:Subject") in ("digiKam", ["digiKam"]) and "XMP-photoshop:City" not in left
    lr = _read(lib.lib / "b" / "LR_1.jpg.xmp")
    assert lr["XMP-xmp:Rating"] == 3 and lr["XMP-dc:Subject"] in ("Lightroom", ["Lightroom"])
    assert lib.execute("SELECT COUNT(*) FROM xmp_state WHERE written IS NOT NULL").fetchone()[0] == 0


def test_read_only_folder_is_noted(lib):
    a = lib.lib / "a"
    a.chmod(0o555)
    try:
        st = xmp.sync(lib)
    finally:
        a.chmod(0o755)
    if st["failed"] == 0:
        pytest.skip("running as root: the folder is writable anyway")
    assert xmp.status(lib)["read_only"] == 2
    assert xmp.sync(lib)["failed"] == 0                                    # not tried again by itself
    assert xmp.sync(lib, force=True)["written"] == 2                        # Write now tries again


def test_api(server):
    call(server, "POST", "/api/roots", {"path": str(server.lib)})
    wait_idle(server.indexer)
    with server.db() as conn:
        cid = conn.execute("SELECT content_id FROM files WHERE name LIKE 'IMG_2024%'").fetchone()[0]
    with server.db() as conn:
        conn.execute("INSERT OR IGNORE INTO favorites VALUES (?, 0)", (cid,))
        conn.commit()
    x = call(server, "GET", "/api/xmp")[1]
    assert x["on"] is False and "stars" in x["what"] and "descriptions" not in x["what"]
    call(server, "POST", "/api/xmp", {"on": True, "what": ["stars"]})
    for _ in range(200):
        x = call(server, "GET", "/api/xmp")[1]
        if not x["state"]["running"] and x["with_values"]:
            break
        time.sleep(0.05)
    side = server.lib / "DCIM" / "Camera" / "IMG_20240501_123045.jpg.xmp"
    assert x["what"] == ["stars"] and x["with_values"] == 1 and side.is_file()
    assert call(server, "POST", "/api/xmp/remove", {})[0] == 200
    for _ in range(200):
        x = call(server, "GET", "/api/xmp")[1]
        if not x["state"]["running"]:
            break
        time.sleep(0.05)
    assert not side.exists() and x["on"] is False and x["with_values"] == 0
    p = call(server, "GET", "/api/power")[1]
    assert p["keep_awake"] is True and p["pause_for_games"] is True and isinstance(p["adapters"], list)
