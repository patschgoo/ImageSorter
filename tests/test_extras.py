"""Favourites, albums, Copy out, Clean up, the backup file, moving the index, updating in one
click and the hourly / weekly checks. No network."""

from __future__ import annotations

import hashlib
import io
import json
import time
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

from imagesorter import albums, backup, copyout, dupes, jobs, library, paths, relocate, updates
from imagesorter.db import connect, get_setting, set_setting, transaction
from imagesorter.scanner import add_root, scan_all
from imagesorter.stages import thumbs

from test_app import call, make_photo, server, wait_idle  # noqa: F401 - the server fixture


def _hexes(conn):
    return [r[0].split(":", 1)[1] for r in conn.execute("SELECT content_id FROM media ORDER BY content_id")]


def _library(tmp_path, resolver, conn, n=3):
    lib = tmp_path / "lib"
    for i in range(n):
        make_photo(lib / f"2024/IMG_{i}.jpg", color=(40 * i, 90, 200 - 30 * i))
    resolver.plug("vol", lib)
    add_root(conn, resolver, str(lib))
    scan_all(conn, resolver)
    return lib


# -- favourites and albums ---------------------------------------------------------------------

def test_favourites_and_albums_filter_the_library(tmp_path, resolver, conn):
    _library(tmp_path, resolver, conn)
    cids = [r[0] for r in conn.execute("SELECT content_id FROM media ORDER BY content_id")]
    albums.set_favorite(conn, cids[:1], True)
    aid = albums.create(conn, "  Summer   2024 ")
    assert albums.create(conn, "summer 2024") == aid            # the same name is the same album
    assert albums.add(conn, aid, cids[1:]) == 2
    assert albums.add(conn, aid, cids[1:]) == 0

    def count(q):
        where, args = library.filter_sql(q)
        return conn.execute(f"SELECT COUNT(*) FROM media m WHERE {where}", args).fetchone()[0]

    assert count({"fav": "1"}) == 1
    assert count({"album": str(aid)}) == 2
    assert count({"album": str(aid), "fav": "1"}) == 0
    assert albums.albums(conn)[0] | {"cover": None} == {"id": aid, "name": "Summer 2024", "count": 2, "cover": None}
    assert albums.albums_of(conn, cids[1]) == [{"id": aid, "name": "Summer 2024"}]
    with pytest.raises(albums.AlbumError):
        albums.rename(conn, aid, "   ")
    albums.remove(conn, aid, cids[1:2])
    assert count({"album": str(aid)}) == 1
    albums.delete(conn, aid)
    assert albums.albums(conn) == [] and conn.execute("SELECT COUNT(*) FROM media").fetchone()[0] == 3


def test_album_and_favourite_api(server):
    call(server, "POST", "/api/roots", {"path": str(server.lib)})
    wait_idle(server.indexer)
    ids = [i["id"] for i in call(server, "GET", "/api/media")[1]["items"]]
    assert call(server, "POST", "/api/favorite", {"ids": ids[:1], "on": True})[0] == 200
    assert call(server, "POST", "/api/favorite", {"ids": ["../x"]})[0] == 400
    status, made, _ = call(server, "POST", "/api/albums", {"name": "Trip", "ids": ids})
    assert status == 200 and made["added"] == 2
    listed = call(server, "GET", "/api/albums")[1]
    assert listed["favorites"] == 1 and listed["albums"][0]["count"] == 2
    assert call(server, "GET", "/api/media?fav=1")[1]["total"] == 1
    assert call(server, "GET", f"/api/media?album={made['id']}")[1]["total"] == 2
    detail = call(server, "GET", f"/api/media/{ids[0]}")[1]
    assert detail["favorite"] and detail["albums"][0]["name"] == "Trip"
    assert call(server, "POST", f"/api/albums/{made['id']}", {"remove": ids[:1]})[1]["removed"] == 1
    assert call(server, "POST", f"/api/albums/{made['id']}", {"name": "Trip 2"})[0] == 200
    assert call(server, "POST", "/api/albums/999", {"name": "x"})[0] == 404
    assert call(server, "POST", f"/api/albums/{made['id']}", {"delete": True})[0] == 200
    assert call(server, "GET", "/api/albums")[1]["albums"] == []


# -- copy out ------------------------------------------------------------------------------------

def test_copy_out_by_date_skips_what_is_there(tmp_path, resolver, conn):
    _library(tmp_path, resolver, conn)
    conn.execute("UPDATE media SET taken_sort='2024-08-14T10:00:00', time_source='exif'")
    cids = [r[0] for r in conn.execute("SELECT content_id FROM media")]
    items = copyout.plan(conn, cids, "date")
    assert {str(i["folder"]).replace("\\", "/") for i in items} == {"2024/2024-08-14"}
    out = tmp_path / "out"
    copier = copyout.Copier()
    copier.start(items, str(out))
    for _ in range(100):
        if copier.snapshot()["phase"] != "copying":
            break
        time.sleep(0.05)
    assert copier.snapshot()["copied"] == 3
    assert len(list((out / "2024" / "2024-08-14").iterdir())) == 3
    copier.start(items, str(out))                       # again: nothing new to copy
    for _ in range(100):
        if copier.snapshot()["phase"] != "copying":
            break
        time.sleep(0.05)
    assert copier.snapshot()["already"] == 3 and copier.snapshot()["copied"] == 0
    with pytest.raises(copyout.CopyError):
        copyout.plan(conn, cids, "sideways")


def _copy_all(items, out):
    copier = copyout.Copier()
    copier.start(items, str(out))
    for _ in range(200):
        if copier.snapshot()["phase"] != "copying":
            break
        time.sleep(0.02)
    return copier.snapshot()


@pytest.mark.parametrize("size", [50_000, 9 << 20])        # hashed whole, and sampled
def test_copy_out_keeps_a_different_photo_of_the_same_name_and_size(tmp_path, size):
    out, src = tmp_path / "out", tmp_path / "card" / "DSC00001.ARW"
    out.mkdir()
    src.parent.mkdir()
    (out / "DSC00001.ARW").write_bytes(b"a" * size)
    src.write_bytes(b"b" * size)
    items = [{"cid": "c1:1", "src": str(src), "folder": Path(), "name": src.name}]
    got = _copy_all(items, out)
    assert (got["copied"], got["already"]) == (1, 0)
    assert (out / "DSC00001.ARW").read_bytes()[:1] == b"a" and (out / "DSC00001 (2).ARW").read_bytes() == src.read_bytes()
    got = _copy_all(items, out)                             # again: it is there, under its second name
    assert (got["copied"], got["already"]) == (0, 1) and len(list(out.iterdir())) == 2


def test_copy_out_leaves_no_half_photo_behind(tmp_path, monkeypatch):
    src = tmp_path / "a.jpg"
    src.write_bytes(b"x" * 50_000)
    out = tmp_path / "out"
    real = copyout.shutil.copy2

    def full(a, b):
        Path(b).write_bytes(b"x" * 20_000)
        raise OSError(28, "No space left on device")

    items = [{"cid": "c1:1", "src": str(src), "folder": Path(), "name": "a.jpg"}]
    monkeypatch.setattr(copyout.shutil, "copy2", full)
    assert _copy_all(items, out)["failed"] == 1 and list(out.iterdir()) == []
    monkeypatch.setattr(copyout.shutil, "copy2", real)
    assert _copy_all(items, out)["copied"] == 1 and (out / "a.jpg").read_bytes() == src.read_bytes()


def test_copy_out_names_and_zip(tmp_path):
    src = tmp_path / "a.jpg"
    src.write_bytes(b"one")
    other = tmp_path / "b" / "a.jpg"
    other.parent.mkdir()
    other.write_bytes(b"other")
    items = [{"cid": "c1:1", "src": str(src), "folder": Path(), "name": "a.jpg"},
             {"cid": "c1:2", "src": str(other), "folder": Path(), "name": "a.jpg"},
             {"cid": "c1:3", "src": None, "folder": Path(), "name": "gone.jpg"}]
    buf = io.BytesIO()
    assert copyout.zip_stream(items, buf.write) == 2
    import zipfile

    names = zipfile.ZipFile(io.BytesIO(buf.getvalue())).namelist()
    assert names == ["a.jpg", "a (2).jpg"]
    assert copyout._safe('bad:name?/x', "f") == "bad_name__x"


def test_copy_out_api(server, tmp_path):
    call(server, "POST", "/api/roots", {"path": str(server.lib)})
    wait_idle(server.indexer)
    out = tmp_path / "copied"
    status, body, _ = call(server, "POST", "/api/copyout",
                           {"query": {"q": "WA0001"}, "layout": "flat", "folder": str(out)})
    assert status == 200
    for _ in range(100):
        if call(server, "GET", "/api/state")[1]["copy"]["phase"] != "copying":
            break
        time.sleep(0.05)
    assert [p.name for p in out.iterdir()] == ["IMG-20230102-WA0001.jpg"]
    assert call(server, "POST", "/api/copyout", {"ids": [], "folder": "relative"})[0] == 400


# -- clean up ------------------------------------------------------------------------------------

def _scene(path, seed, shift=0, blur=False, size=(640, 480)):
    rng = np.random.default_rng(seed)
    img = Image.new("RGB", size, (30, 30, 30))
    d = ImageDraw.Draw(img)
    for _ in range(12):
        x, y = rng.integers(0, size[0] - 80), rng.integers(0, size[1] - 80)
        d.rectangle([x + shift, y, x + shift + 70, y + 60], fill=tuple(int(v) for v in rng.integers(60, 255, 3)))
    if blur:
        from PIL import ImageFilter

        img = img.filter(ImageFilter.GaussianBlur(6))
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, quality=92)


def test_dhash_and_close_pairs():
    a = Image.new("L", (90, 80))
    for x in range(90):
        for y in range(80):
            a.putpixel((x, y), (x * 3 + y) % 256)
    h = dupes.dhash(a)
    assert 0 <= h < 1 << 64
    assert dupes.dhash(a.resize((45, 40))) == h or bin(dupes.dhash(a.resize((45, 40))) ^ h).count("1") <= 3
    hashes = np.array([0, 0b111, 0b11111111, (1 << 63) | 1], dtype=np.uint64)
    assert dupes.close_pairs(hashes, 5) == [(0, 1), (0, 3), (1, 2), (1, 3)]   # 0b111 vs 0b11111111: 5 bits
    assert dupes.to_unsigned(dupes.to_signed((1 << 63) + 5)) == (1 << 63) + 5


def test_clean_up_finds_copies_lookalikes_and_series(tmp_path, resolver, conn):
    jobs.set_stages([thumbs.STAGE, dupes.STAGE])
    lib = tmp_path / "lib"
    _scene(lib / "trip/IMG_1.jpg", 1)
    _scene(lib / "trip/IMG_2.jpg", 1, shift=3, blur=True)       # the same moment, blurred: a series
    _scene(lib / "trip/IMG_3.jpg", 1, shift=4)
    _scene(lib / "other/beach.jpg", 7)
    Image.open(lib / "other/beach.jpg").resize((320, 240)).save(lib / "whatsapp/IMG-WA0001.jpg") \
        if (lib / "whatsapp").mkdir() is None else None                       # a smaller copy: looks the same
    (lib / "backup").mkdir()
    (lib / "backup/beach.jpg").write_bytes((lib / "other/beach.jpg").read_bytes())    # a byte-for-byte copy
    resolver.plug("vol", lib)
    add_root(conn, resolver, str(lib))
    scan_all(conn, resolver)
    stamps = {"IMG_1.jpg": "2024-05-01T10:00:00", "IMG_2.jpg": "2024-05-01T10:00:02", "IMG_3.jpg": "2024-05-01T10:00:05",
              "beach.jpg": "2024-06-01T10:00:00", "IMG-WA0001.jpg": "2024-06-03T10:00:00"}
    for name, t in stamps.items():
        conn.execute("UPDATE media SET taken_sort=?, time_source='exif', make='Cam', model=?"
                     " WHERE content_id IN (SELECT content_id FROM files WHERE name=?)",
                     (t, "X" if name.startswith("IMG_") else name, name))
    jobs.run_stage(conn, thumbs.STAGE)
    assert jobs.run_stage(conn, dupes.STAGE).done == 5
    groups = dupes.find_groups(conn)
    names = {r[0]: r[1] for r in conn.execute("SELECT content_id, name FROM files")}

    def named(hexes):
        return sorted(names["c1:" + x] for x in hexes)

    assert [named(g["items"]) for g in groups["series"]] == [["IMG_1.jpg", "IMG_2.jpg", "IMG_3.jpg"]]
    assert names["c1:" + groups["series"][0]["best"]] != "IMG_2.jpg"           # not the blurred one
    assert [named(g["items"]) for g in groups["similar"]] == [["IMG-WA0001.jpg", "beach.jpg"]]
    assert names["c1:" + groups["similar"][0]["best"]] == "beach.jpg"          # the bigger one
    copies = dupes.copies(conn)
    assert len(copies) == 1 and copies[0]["copies"] == 2


# -- backup --------------------------------------------------------------------------------------

def _face(conn, cid, x, pid=None, locked=0):
    return conn.execute(
        "INSERT INTO faces(content_id, t, x, y, w, h, score, vec, person_id, locked, created_at)"
        " VALUES (?, -1, ?, 0.2, 0.2, 0.2, 0.9, ?, ?, ?, 0)",
        (cid, x, np.ones(128, np.float16).tobytes(), pid, locked)).lastrowid


def test_backup_round_trip_and_faces_that_come_later(tmp_path, resolver, conn):
    _library(tmp_path, resolver, conn)
    cids = [r[0] for r in conn.execute("SELECT content_id FROM media ORDER BY content_id")]
    with transaction(conn):
        pid = conn.execute("INSERT INTO persons(name, hidden, created_at) VALUES ('Anna', 0, 0)").lastrowid
        _face(conn, cids[0], 0.1, pid, locked=1)
        other = _face(conn, cids[1], 0.5)
        conn.execute("INSERT INTO face_rejects(face_id, person_id) VALUES (?, ?)", (other, pid))
        conn.execute("INSERT INTO place_manual(content_id, level, cc, set_at) VALUES (?, 'country', 'ES', 0)",
                     (cids[2],))
        set_setting(conn, "check_hourly", "no")
        set_setting(conn, "server_password", "secret-hash")          # never in a backup
    albums.set_favorite(conn, cids[:2], True)
    albums.add(conn, albums.create(conn, "Best"), cids[1:])
    data = backup.export(conn)
    assert backup.summary(data) == {"people": 1, "places": 1, "favorites": 2, "albums": 1, "kinds": 0, "pins": 0}
    assert "server_password" not in json.dumps(data)

    # A new index of the same files: faces not found yet.
    fresh = connect(tmp_path / "new" / "index.sqlite")
    for r in conn.execute("SELECT * FROM media"):
        fresh.execute(f"INSERT INTO media({','.join(r.keys())}) VALUES ({','.join('?' * len(r))})", tuple(r))
    fresh.commit()
    done = backup.restore(fresh, backup.parse(json.dumps(data)))
    assert done["favorites"] == 2 and done["albums"] == 1 and done["places"] == 1 and done["faces_waiting"] == 2
    assert get_setting(fresh, "check_hourly") == "no"
    assert fresh.execute("SELECT level, cc FROM place_manual").fetchone()[:] == ("country", "ES")
    assert fresh.execute("SELECT COUNT(*) FROM persons").fetchone()[0] == 0

    # The faces step finds them later (a little off where they were): Anna comes back.
    with transaction(fresh):
        f1 = _face(fresh, cids[0], 0.11)
        f2 = _face(fresh, cids[1], 0.5)
    backup.apply_pending(fresh)
    anna = fresh.execute("SELECT person_id FROM persons WHERE name='Anna'").fetchone()[0]
    assert fresh.execute("SELECT person_id, locked FROM faces WHERE face_id=?", (f1,)).fetchone()[:] == (anna, 1)
    assert fresh.execute("SELECT 1 FROM face_rejects WHERE face_id=? AND person_id=?", (f2, anna)).fetchone()
    assert not get_setting(fresh, backup.PENDING)
    fresh.close()

    with pytest.raises(backup.BackupError):
        backup.parse(b'{"something": "else"}')


def test_weekly_backup_keeps_five(tmp_path, resolver, conn):
    _library(tmp_path, resolver, conn)
    albums.set_favorite(conn, [conn.execute("SELECT content_id FROM media").fetchone()[0]], True)
    day = 24 * 3600
    for k in range(7):
        assert backup.auto(conn, tmp_path / "data", now=1_700_000_000 + k * 8 * day) is not None
        assert backup.auto(conn, tmp_path / "data", now=1_700_000_000 + k * 8 * day + day) is None
    assert len(list((tmp_path / "data" / "backups").glob("*.json"))) == 5


def test_backup_api(server, tmp_path):
    call(server, "POST", "/api/roots", {"path": str(server.lib)})
    wait_idle(server.indexer)
    ids = [i["id"] for i in call(server, "GET", "/api/media")[1]["items"]]
    call(server, "POST", "/api/favorite", {"ids": ids, "on": True})
    status, raw, headers = call(server, "GET", "/api/backup/file")
    assert status == 200 and "attachment" in headers["Content-Disposition"]
    data = raw if isinstance(raw, dict) else json.loads(raw)
    assert len(data["favorites"]) == 2
    call(server, "POST", "/api/favorite", {"ids": ids, "on": False})
    status, done, _ = call(server, "POST", "/api/backup/restore", data)
    assert status == 200 and done["favorites"] == 2
    assert call(server, "GET", "/api/media?fav=1")[1]["total"] == 2
    saved = tmp_path / "mine"
    assert call(server, "POST", "/api/backup/save", {"path": str(saved)})[1]["path"].endswith("mine.json")
    assert call(server, "POST", "/api/backup/restore", {"path": str(saved) + ".json"})[0] == 200
    assert call(server, "POST", "/api/backup/restore", {"nonsense": 1})[0] == 400
    assert call(server, "GET", "/api/backup")[1]["favorites"] == 2


# -- moving the index ----------------------------------------------------------------------------

@pytest.fixture
def base(tmp_path, monkeypatch):
    monkeypatch.delenv("IMAGESORTER_HOME", raising=False)
    home = tmp_path / "local" / "ImageSorter"
    monkeypatch.setattr(paths, "base_data_dir", lambda: home)
    monkeypatch.setattr(relocate, "base_data_dir", lambda: home)
    home.mkdir(parents=True)
    c = connect(home / "index.sqlite")
    c.execute("INSERT INTO meta(key, value) VALUES ('setting.x', 'kept')")
    c.commit()
    c.close()
    (home / "thumbs" / "ab").mkdir(parents=True)
    (home / "thumbs" / "ab" / "ab12.webp").write_bytes(b"preview")
    return home


def test_move_index_and_back(base, tmp_path):
    assert paths.default_data_dir() == base
    drive = tmp_path / "D"
    drive.mkdir()
    mover = relocate.Mover()
    target = mover.start(base, str(drive))
    for _ in range(200):
        if not mover.busy:
            break
        time.sleep(0.05)
    assert mover.snapshot()["phase"] == "done", mover.snapshot()
    assert target == drive / "ImageSorter"
    assert paths.default_data_dir() == target and paths.moved_index() == target
    assert (target / "thumbs" / "ab" / "ab12.webp").read_bytes() == b"preview"
    c = connect(target / "index.sqlite")
    assert get_setting(c, "x") == "kept"
    c.close()

    relocate.finish_move(target)            # the next start, from the new place, tidies the old one
    for _ in range(100):
        if not (base / "index.sqlite").exists():
            break
        time.sleep(0.05)
    assert sorted(p.name for p in base.iterdir()) == [paths.INDEX_POINTER]

    with pytest.raises(relocate.MoveError):
        relocate.check_target(target, target / "inside")
    (tmp_path / "full").mkdir()
    (tmp_path / "full" / "ImageSorter").mkdir()
    (tmp_path / "full" / "ImageSorter" / "x.txt").write_text("x")
    with pytest.raises(relocate.MoveError, match="not empty"):
        relocate.check_target(target, relocate.target_for(tmp_path / "full"))

    back = relocate.Mover()
    back.start(target, str(base))           # back to the usual place: the pointer goes
    for _ in range(200):
        if not back.busy:
            break
        time.sleep(0.05)
    assert back.snapshot()["phase"] == "done", back.snapshot()
    assert not (base / paths.INDEX_POINTER).exists() and paths.default_data_dir() == base


def test_unreachable_moved_index_is_not_replaced(base, tmp_path):
    (base / paths.INDEX_POINTER).write_text(str(tmp_path / "unplugged" / "ImageSorter"))
    assert paths.default_data_dir() == base                     # falls back...
    assert paths.moved_index() == tmp_path / "unplugged" / "ImageSorter"   # ...but the app knows and says so


# -- updating in one click -----------------------------------------------------------------------

class _Body(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def test_setup_asset_and_download(tmp_path):
    payload = b"MZ fake setup"
    sha = hashlib.sha256(payload).hexdigest()
    release = {"assets": [
        {"name": "ImageSorter-0.7.0-setup.exe", "browser_download_url": "https://evil.example/x.exe", "size": 1},
        {"name": "ImageSorter-0.7.0-setup.exe", "size": len(payload), "digest": "sha256:" + sha,
         "browser_download_url": updates.DOWNLOADS + "v0.7.0/ImageSorter-0.7.0-setup.exe"},
    ]}
    setup = updates.setup_asset(release, "0.7.0")
    assert setup["sha256"] == sha and setup["url"].startswith(updates.DOWNLOADS)
    assert updates.setup_asset(release, "0.8.0") is None

    inst = updates.Installer(tmp_path, opener=lambda req, timeout: _Body(payload))
    with pytest.raises(updates.UpdateError, match="not signed"):     # no signed list of sums (test_updates.py)
        inst.download(setup)
    assert not list(tmp_path.glob("updates/*"))
    with pytest.raises(updates.UpdateError):
        inst.download({**setup, "url": "https://evil.example/ImageSorter-0.7.0-setup.exe"})
    assert updates.due(None) and not updates.due(str(time.time() - 3600))


def test_update_install_needs_the_installed_app(server, monkeypatch):
    monkeypatch.setattr(updates, "check", lambda: {"current": "0.6.0", "latest": "0.7.0", "newer": True, "url": "",
                                                   "notes": "", "setup": {"name": "x"}})
    status, body, _ = call(server, "POST", "/api/update/install")
    assert status == 400 and "cannot update itself" in body["error"]
    state = call(server, "GET", "/api/state")[1]
    assert state["update"]["latest"] == "0.7.0" and not state["update"]["can_install"]
    call(server, "POST", "/api/update/dismiss", {"version": "0.7.0"})
    assert call(server, "GET", "/api/state")[1]["update"]["latest"] is None


def test_settings_defaults_and_start_with_windows(server):
    s = call(server, "GET", "/api/settings")[1]
    assert s["check_hourly"] is True and s["update_weekly"] is False
    assert s["start_with_windows"] is False and s["start_with_windows_available"] is False
    status, body, _ = call(server, "POST", "/api/settings", {"key": "start_with_windows", "value": True})
    assert status == 400 and "Windows" in body["error"]


def _receipt(path, seed, size=(800, 1040)):
    from PIL import ImageDraw, ImageFont

    rng = np.random.default_rng(seed)
    img = Image.new("RGB", size, "white")
    d = ImageDraw.Draw(img)
    font = ImageFont.load_default(size=30)
    d.text((260, 70), ["MARKT", "TANKSTELLE", "CAFE", "APOTHEKE"][seed % 4], fill="black", font=font)
    y = 180
    for _ in range(int(rng.integers(3, 13))):
        d.text((70, y), "abcdefghij klmnop"[: int(rng.integers(4, 17))], fill="black", font=font)
        d.text((630, y), f"{rng.random() * 50:.2f}", fill="black", font=font)
        y += 46
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, quality=90)


def test_different_receipts_do_not_look_the_same(tmp_path, resolver, conn):
    """dHash alone pairs nearly every white page with the next one."""
    jobs.set_stages([thumbs.STAGE, dupes.STAGE])
    lib = tmp_path / "lib"
    for i in range(16):
        _receipt(lib / f"r{i:02}.jpg", i)
    Image.open(lib / "r03.jpg").resize((400, 520)).save(lib / "sent.jpg", quality=60)
    resolver.plug("vol", lib)
    add_root(conn, resolver, str(lib))
    scan_all(conn, resolver)
    jobs.run_stage(conn, thumbs.STAGE)
    jobs.run_stage(conn, dupes.STAGE)
    hashes = np.array([dupes.to_unsigned(r[0]) for r in conn.execute("SELECT dhash FROM media_hash")], dtype=np.uint64)
    assert len(dupes.close_pairs(hashes)) > 10                  # what the hash says
    names = {r[0]: r[1] for r in conn.execute("SELECT content_id, name FROM files")}
    similar = [sorted(names["c1:" + x] for x in g["items"]) for g in dupes.find_groups(conn)["similar"]]
    assert similar == [["r03.jpg", "sent.jpg"]]
    # The same page with other numbers on it (two monthly bills) is another page.
    for name, text in (("r03.jpg", "Summe 12,50 4711 03.05.2024"), ("sent.jpg", "Summe 99,10 4712 07.06.2024")):
        cid = next(c for c, n in names.items() if n == name)
        conn.execute("INSERT INTO media_text(content_id, text) VALUES (?, ?)", (cid, text))
    assert dupes.find_groups(conn)["similar"] == []


def test_close_pairs_in_a_big_library_is_quick():
    import time

    rng = np.random.default_rng(1)
    some = rng.integers(0, 2**63, 3000, dtype=np.uint64)
    near = some[:50] ^ np.uint64(0b111)
    alike = np.full(3000, 42, dtype=np.uint64)                  # thousands of black pictures
    t = time.perf_counter()
    pairs = dupes.close_pairs(np.concatenate([some, near, alike]))
    assert time.perf_counter() - t < 15
    assert {(i, 3000 + i) for i in range(50)} <= set(pairs)
