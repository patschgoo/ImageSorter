"""Edited photos and videos: pairs with their originals, stacked in the library, kept out of
Clean up's duplicates, and stars, albums and hand-set kinds carried over."""

from __future__ import annotations

import json
import time

import numpy as np
from PIL import Image, ImageDraw
from test_app import call, server, wait_idle  # noqa: F401 - the server fixture

from imagesorter import albums, dupes, edits, jobs, kinds, library
from imagesorter.db import transaction
from imagesorter.scanner import add_root, scan_all
from imagesorter.stages import thumbs


def _scene(path, seed, size=(640, 480)):
    rng = np.random.default_rng(seed)
    img = Image.new("RGB", size, (30, 30, 30))
    d = ImageDraw.Draw(img)
    for _ in range(14):
        x, y = rng.integers(0, size[0] - 90), rng.integers(0, size[1] - 70)
        d.rectangle([x, y, x + 80, y + 60], fill=tuple(int(v) for v in rng.integers(60, 255, 3)))
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, quality=92)
    return img


def _edit(src, dst, brighter=1.15):
    img = Image.open(src).convert("RGB")
    img = img.point(lambda v: min(255, int(v * brighter)))
    dst.parent.mkdir(parents=True, exist_ok=True)
    img.save(dst, quality=85)


def _cid(conn, name):
    return conn.execute("SELECT content_id FROM files WHERE name=?", (name,)).fetchone()[0]


def _set(conn, name, **cols):
    sets = ", ".join(f"{k}=?" for k in cols)
    conn.execute(f"UPDATE media SET {sets} WHERE content_id=?", (*cols.values(), _cid(conn, name)))
    conn.commit()


def test_edit_names():
    assert edits.edit_base("IMG_E1234") == "IMG_1234"
    assert edits.edit_base("IMG_1234") is None
    assert edits.edit_base("PXL_20240501_101010123-edited") == "PXL_20240501_101010123"
    assert edits.edit_base("IMG_20240501_101010-bearbeitet") == "IMG_20240501_101010"
    assert edits.edit_base("IMG_20240501_101010-edited(1)") == "IMG_20240501_101010"
    assert edits.edit_base("Beach (edited)") == "Beach"
    assert edits.edit_base("IMG_20240501_101010~2") == "IMG_20240501_101010"
    assert edits.edit_base("DSC_0042-Edit") == "DSC_0042"
    assert edits.edit_base("DSC_0042-Edit-2") == "DSC_0042"
    assert edits.edit_base("Edited photos") is None


def test_signs_of_editing():
    assert edits.edit_sign(json.dumps({"EXIF:Software": "Adobe Photoshop Lightroom Classic 13.0 (Windows)"})).startswith("Adobe")
    assert edits.edit_sign(json.dumps({"XMP:CreatorTool": "Snapseed 2.0"})) == "Snapseed 2.0"
    assert edits.edit_sign(json.dumps({"EXIF:Software": "Ver.1.00", "EXIF:DateTimeOriginal": "2024:05:01 10:00:00",
                                       "EXIF:ModifyDate": "2024:05:01 10:00:00"})) is None         # camera firmware
    assert edits.edit_sign(json.dumps({"EXIF:DateTimeOriginal": "2024:05:01 10:00:00",
                                       "EXIF:ModifyDate": "2024:06:11 18:30:00"})) == "changed later"
    assert edits.edit_sign(None) is None and edits.edit_sign("not json") is None


def _library(tmp_path, resolver, conn):
    jobs.set_stages([thumbs.STAGE, dupes.STAGE])
    lib = tmp_path / "lib"
    _scene(lib / "iphone/IMG_1234.JPG", 1)
    _edit(lib / "iphone/IMG_1234.JPG", lib / "iphone/IMG_E1234.JPG")                # iPhone's edit
    _scene(lib / "camera/DSC_0042.jpg", 2)
    _edit(lib / "camera/DSC_0042.jpg", lib / "exports/holiday-best.jpg", 1.25)      # exported from Lightroom
    _edit(lib / "camera/DSC_0042.jpg", lib / "camera/DSC_0043.jpg", 1.03)          # a burst: same second, no editor
    _scene(lib / "camera/DSC_0050.jpg", 9)                                          # nothing to do with them
    resolver.plug("vol", lib)
    add_root(conn, resolver, str(lib))
    scan_all(conn, resolver)
    cam = dict(make="Nikon", model="Z6", time_source="exif", taken_local="2024-05-01T10:00:00.120",
               taken_sort="2024-05-01T10:00:00.120")
    _set(conn, "DSC_0042.jpg", **cam)
    _set(conn, "DSC_0043.jpg", **{**cam, "taken_local": "2024-05-01T10:00:00.480"})
    _set(conn, "holiday-best.jpg", **cam, exif_json=json.dumps({"EXIF:Software": "Adobe Photoshop Lightroom Classic 13.0"}))
    _set(conn, "DSC_0050.jpg", **{**cam, "taken_local": "2024-05-01T11:00:00", "taken_sort": "2024-05-01T11:00:00"})
    for name in ("IMG_1234.JPG", "IMG_E1234.JPG"):
        _set(conn, name, make="Apple", model="iPhone 15", time_source="exif",
             taken_local="2024-04-01T09:00:00", taken_sort="2024-04-01T09:00:00")
    return lib


def test_pairs_stack_and_carry_over(tmp_path, resolver, conn):
    _library(tmp_path, resolver, conn)
    albums.set_favorite(conn, [_cid(conn, "IMG_1234.JPG")], True)
    aid = albums.create(conn, "Holiday")
    albums.add(conn, aid, [_cid(conn, "DSC_0042.jpg")])
    kinds.set_by_hand(conn, [_cid(conn, "DSC_0042.jpg")], "camera", time.time())
    jobs.run_stage(conn, thumbs.STAGE)
    jobs.run_stage(conn, dupes.STAGE)
    dupes.STAGE.after(conn)                       # works the edits out, then kinds and places

    pairs = {(o, e): how for o, e, how in conn.execute("SELECT original, edited, how FROM edit_pairs")}
    assert pairs == {(_cid(conn, "IMG_1234.JPG"), _cid(conn, "IMG_E1234.JPG")): "name",
                     (_cid(conn, "DSC_0042.jpg"), _cid(conn, "holiday-best.jpg")): "camera"}

    # The library shows the edits, with the originals behind them.
    where, args = library.filter_sql({})
    shown = {r[0] for r in conn.execute(
        f"SELECT f.name FROM media m JOIN files f USING (content_id) WHERE {where}", args)}
    assert shown == {"IMG_E1234.JPG", "holiday-best.jpg", "DSC_0043.jpg", "DSC_0050.jpg"}
    where, args = library.filter_sql({"originals": "1"})
    assert conn.execute(f"SELECT COUNT(*) FROM media m WHERE {where}", args).fetchone()[0] == 6
    tiles = library.tiles_for(conn, [_cid(conn, "IMG_E1234.JPG"), _cid(conn, "DSC_0050.jpg")])
    assert tiles[_cid(conn, "IMG_E1234.JPG")]["stacked"] and not tiles[_cid(conn, "DSC_0050.jpg")]["stacked"]

    # The star, the album and the kind went to the edits.
    assert albums.is_favorite(conn, _cid(conn, "IMG_E1234.JPG"))
    assert albums.albums_of(conn, _cid(conn, "holiday-best.jpg")) == [{"id": aid, "name": "Holiday"}]
    assert conn.execute("SELECT origin FROM origin_hand WHERE content_id=?", (_cid(conn, "holiday-best.jpg"),)).fetchone()[0] == "camera"
    # Only once: a star taken off the edit stays off.
    albums.set_favorite(conn, [_cid(conn, "IMG_E1234.JPG")], False)
    edits.update(conn, force=True)
    assert not albums.is_favorite(conn, _cid(conn, "IMG_E1234.JPG"))

    # Clean up: no series or look-alike of an original and its edit, and the Edited list.
    groups = dupes.find_groups(conn)
    for g in groups["series"] + groups["similar"]:
        assert not {_cid(conn, "IMG_1234.JPG")[3:], _cid(conn, "DSC_0042.jpg")[3:]} & set(g["items"])
    stacks = dupes._edited(conn)
    assert len(stacks) == 2
    for st in stacks:
        assert st["best"] == st["edits"][0] and len(st["originals"]) == 1

    # The viewer's switch.
    v = edits.versions(conn, _cid(conn, "IMG_E1234.JPG"))
    assert [x["role"] for x in v] == ["edited", "original"] and v[0]["label"] == "Edited"
    assert edits.versions(conn, _cid(conn, "DSC_0050.jpg")) is None

    # Once the edit is gone, the original is back in the library.
    conn.execute("UPDATE files SET status='missing' WHERE name='IMG_E1234.JPG'")
    conn.commit()
    where, args = library.filter_sql({})
    assert conn.execute(f"SELECT COUNT(*) FROM media m JOIN files f USING (content_id) WHERE f.name='IMG_1234.JPG' AND {where}",
                        args).fetchone()[0] == 1


def test_an_edit_takes_the_kind_of_its_original(tmp_path, resolver, conn):
    _library(tmp_path, resolver, conn)
    with transaction(conn):
        conn.execute("INSERT INTO media_origin(content_id, origin, why) VALUES (?, 'camera', 'test')",
                     (_cid(conn, "IMG_1234.JPG"),))
        conn.execute("INSERT INTO edit_pairs(original, edited, how) VALUES (?, ?, 'name')",
                     (_cid(conn, "IMG_1234.JPG"), _cid(conn, "IMG_E1234.JPG")))
    out = kinds.from_twins(conn, {_cid(conn, "IMG_E1234.JPG")})
    assert out[_cid(conn, "IMG_E1234.JPG")][0] == "camera"
    assert "IMG_1234.JPG" in out[_cid(conn, "IMG_E1234.JPG")][1]


def test_saved_over_itself_keeps_star_and_album(tmp_path, resolver, conn):
    jobs.set_stages([thumbs.STAGE, dupes.STAGE])
    lib = tmp_path / "lib"
    _scene(lib / "a/beach.jpg", 3)
    _scene(lib / "a/card/IMG_0001.jpg", 4)
    resolver.plug("vol", lib)
    add_root(conn, resolver, str(lib))
    scan_all(conn, resolver)
    jobs.run_stage(conn, thumbs.STAGE)
    jobs.run_stage(conn, dupes.STAGE)
    old, card = _cid(conn, "beach.jpg"), _cid(conn, "IMG_0001.jpg")
    albums.set_favorite(conn, [old, card], True)
    aid = albums.create(conn, "Sea")
    albums.add(conn, aid, [old])

    _edit(lib / "a/beach.jpg", lib / "a/beach.jpg", 1.1)          # edited and saved over itself
    _scene(lib / "a/card/IMG_0001.jpg", 77)                        # a new photo with an old name
    t = time.time() + 5
    import os
    os.utime(lib / "a/beach.jpg", (t, t))
    os.utime(lib / "a/card/IMG_0001.jpg", (t, t))
    scan_all(conn, resolver)
    new, card2 = _cid(conn, "beach.jpg"), _cid(conn, "IMG_0001.jpg")
    assert new != old and card2 != card
    assert conn.execute("SELECT COUNT(*) FROM edit_replaced").fetchone()[0] == 2
    edits.update(conn)
    assert conn.execute("SELECT COUNT(*) FROM edit_replaced").fetchone()[0] == 2     # not read yet: waits
    jobs.run_stage(conn, thumbs.STAGE)
    jobs.run_stage(conn, dupes.STAGE)
    edits.update(conn)
    assert albums.is_favorite(conn, new) and albums.albums_of(conn, new) == [{"id": aid, "name": "Sea"}]
    assert not albums.is_favorite(conn, card2)                     # a different picture: nothing carried
    assert conn.execute("SELECT COUNT(*) FROM edit_replaced").fetchone()[0] == 0


# -- videos ------------------------------------------------------------------------------------

def _frames(rng, n, d=64):
    v = rng.normal(size=(n, d)).astype(np.float32)
    return v / np.linalg.norm(v, axis=1, keepdims=True)


def _add_video(conn, cid, duration, times, vecs, source=None):
    with transaction(conn):
        conn.execute("INSERT INTO media(content_id, kind, size, created_at, duration_s, width, height, source_app)"
                     " VALUES (?, 'video', 1000, 0, ?, 1920, 1080, ?)", (cid, duration, source))
        conn.execute("INSERT INTO files(volume_id, rel_path, rel_key, name, size, mtime_ns, kind, content_id,"
                     " first_seen_at, updated_at) VALUES (1, ?, ?, ?, 1000, 0, 'video', ?, 0, 0)",
                     (cid, cid, cid, cid))
        conn.executemany("INSERT INTO vectors(content_id, model, t, vec) VALUES (?, 'm', ?, ?)",
                         [(cid, float(t), v.astype(np.float16).tobytes()) for t, v in zip(times, vecs)])


def test_trimmed_and_reencoded_videos(conn):
    rng = np.random.default_rng(5)
    with transaction(conn):
        conn.execute("INSERT INTO volumes(volume_id, guid, label, is_online, last_seen_at) VALUES (1, 'g', 'D', 1, 0)")
    full = _frames(rng, 30)
    noise = lambda v: (v + rng.normal(scale=0.03, size=v.shape)).astype(np.float32)
    _add_video(conn, "c1:long", 60, np.arange(30) * 2, full)
    _add_video(conn, "c1:trim", 20, np.arange(10) * 2 + 0.5, noise(full[10:20]))      # 0:20 to 0:40 of it
    _add_video(conn, "c1:again", 60.3, np.arange(30) * 2 + 1, noise(full))            # the same, made smaller
    _add_video(conn, "c1:wa", 30, np.arange(15) * 2, noise(full[:15]), source="whatsapp")   # sent on, cut short
    _add_video(conn, "c1:other", 40, np.arange(20) * 2, _frames(rng, 20))
    rows = edits._present(conn)
    trims, twins = edits.by_frames(conn, rows, "m")
    assert {(o, e) for o, e, _ in trims} == {("c1:long", "c1:trim"), ("c1:again", "c1:trim")}
    assert {tuple(sorted(p)) for p in twins} == {("c1:again", "c1:long"), ("c1:long", "c1:wa"), ("c1:again", "c1:wa")}
    # Frames in another order (a different video of the same things) are not a trim.
    ts, vs = np.arange(10, dtype=np.float32) * 2, full[10:20]
    assert edits.frames_contained((ts, vs), (np.arange(30, dtype=np.float32) * 2, full))
    assert not edits.frames_contained((ts, vs[::-1].copy()), (np.arange(30, dtype=np.float32) * 2, full))


def test_viewer_and_clean_up_api(server):  # noqa: F811
    from test_app import make_photo

    make_photo(server.lib / "DCIM" / "Camera" / "IMG_1234.JPG", color=(120, 80, 40))
    img = Image.open(server.lib / "DCIM" / "Camera" / "IMG_1234.JPG").crop((0, 0, 700, 500))
    img.save(server.lib / "DCIM" / "Camera" / "IMG_E1234.JPG")
    call(server, "POST", "/api/roots", {"path": str(server.lib)})
    wait_idle(server.indexer)
    with server.db() as c:
        edits.update(c, force=True)
        orig = _cid(c, "IMG_1234.JPG")[3:]
        edit = _cid(c, "IMG_E1234.JPG")[3:]
    items = call(server, "GET", "/api/media?limit=50")[1]["items"]
    assert edit in [x["id"] for x in items] and orig not in [x["id"] for x in items]
    assert next(x for x in items if x["id"] == edit)["stacked"]
    d = call(server, "GET", f"/api/media/{edit}")[1]
    assert [(v["id"], v["role"]) for v in d["versions"]] == [(edit, "edited"), (orig, "original")]
    r = call(server, "GET", "/api/cleanup?kind=edited")[1]
    assert r["counts"]["edited"] == 1 and r["groups"][0]["edits"] == [edit] and r["groups"][0]["originals"] == [orig]
    # Settings → Edited photos: the originals in the library too.
    assert call(server, "GET", "/api/settings")[1]["show_originals"] is False
    assert call(server, "POST", "/api/settings", {"key": "show_originals", "value": True})[0] == 200
    ids = [x["id"] for x in call(server, "GET", "/api/media?limit=50")[1]["items"]]
    assert edit in ids and orig in ids
    assert call(server, "GET", "/api/state")[1]["library"]["media"] == len(ids)
    assert call(server, "POST", "/api/settings", {"key": "show_originals", "value": False})[0] == 200
    assert orig not in [x["id"] for x in call(server, "GET", "/api/media?limit=50")[1]["items"]]
