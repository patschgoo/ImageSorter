"""Dates worked out from the files taken just before and after, and items without a date shown last."""

from __future__ import annotations

from imagesorter import dates, library
from imagesorter.db import now


def add(conn, name, taken=None, source="exif", folder="DCIM/100CANON", make="Canon", model="EOS 80D", off=None,
        cid=None):
    cid = cid or "c1:" + name.lower().replace(".", "")
    if not conn.execute("SELECT 1 FROM volumes WHERE volume_id=1").fetchone():
        conn.execute("INSERT INTO volumes(volume_id, guid, is_online) VALUES (1, 'posix:/x', 1)")
    if not conn.execute("SELECT 1 FROM media WHERE content_id=?", (cid,)).fetchone():
        conn.execute(
            "INSERT INTO media(content_id, kind, size, created_at, taken_local, taken_sort, tz_offset_min, time_source,"
            " make, model) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (cid, "photo", 1, now(), taken, taken, off, source if taken else None, make, model))
    rel = f"{folder}/{name}"
    conn.execute(
        "INSERT INTO files(volume_id, rel_path, rel_key, name, size, mtime_ns, kind, content_id, first_seen_at, updated_at)"
        " VALUES (1,?,?,?,1,0,'photo',?,?,?)", (rel, rel.lower(), name, cid, now(), now()))
    return cid


def row(conn, cid):
    return conn.execute("SELECT taken_local, time_source, tz_offset_min, taken_utc FROM media WHERE content_id=?",
                        (cid,)).fetchone()


def test_series_of_a_name():
    assert dates.series("IMG_0412.JPG") == ("IMG", 412)
    assert dates.series("MVI_0413.MOV") == ("IMG", 413)          # Canon counts photos and videos together
    assert dates.series("_DSC1234.NEF") == ("DSC", 1234)
    assert dates.series("IMG_0412 (1).JPG") == ("IMG", 412)       # a copy keeps its place
    assert dates.series("P1010001.JPG") == ("P", 1010001)
    assert dates.series("beach.jpg") is None                      # no number: the order says nothing
    assert dates.series("IMG_20240501_101500.jpg") is None        # a date in the name, not a counter


def test_a_file_between_two_dated_ones_gets_a_date_between_them(conn):
    add(conn, "IMG_0410.JPG", "2024-05-04T14:00:00", off=120)
    lost = add(conn, "IMG_0411.JPG", "2024-06-30T09:00:00", source="mtime")     # copied in June
    add(conn, "IMG_0413.JPG", "2024-05-04T14:30:00", off=120)
    r = dates.update(conn)
    assert r == {"guessed": 1, "changed": 1}
    m = row(conn, lost)
    assert m["time_source"] == "nearby" and m["taken_local"] == "2024-05-04T14:10:00"   # a third of the way
    assert m["tz_offset_min"] == 120 and m["taken_utc"] == "2024-05-04T12:10:00Z"
    assert dates.guess_of(conn, lost) == {"before": "IMG_0410.JPG", "after": "IMG_0413.JPG"}
    assert dates.update(conn) == {"guessed": 1, "changed": 0}    # nothing to write the second time


def test_the_file_date_is_kept_when_it_fits_between(conn):
    add(conn, "IMG_0410.JPG", "2024-05-04T14:00:00")
    lost = add(conn, "IMG_0411.JPG", "2024-05-04T14:21:13", source="mtime")
    add(conn, "IMG_0412.JPG", "2024-05-04T14:30:00")
    dates.update(conn)
    assert tuple(row(conn, lost))[:2] == ("2024-05-04T14:21:13", "nearby")


def test_canon_videos_count_with_the_photos(conn):
    add(conn, "IMG_0410.JPG", "2024-05-04T14:00:00")
    clip = add(conn, "MVI_0411.MOV", None)
    add(conn, "IMG_0412.JPG", "2024-05-04T15:00:00")
    dates.update(conn)
    assert tuple(row(conn, clip))[:2] == ("2024-05-04T14:30:00", "nearby")


def test_no_guess_when_it_is_not_safe(conn):
    # far apart in time
    add(conn, "IMG_0100.JPG", "2024-05-01T10:00:00", folder="a")
    a = add(conn, "IMG_0101.JPG", None, folder="a")
    add(conn, "IMG_0102.JPG", "2024-05-09T10:00:00", folder="a")
    # out of order (the counter was reset, or the clock was wrong)
    add(conn, "IMG_0100.JPG", "2024-05-02T10:00:00", folder="b", cid="c1:b100")
    b = add(conn, "IMG_0101.JPG", None, folder="b", cid="c1:b101")
    add(conn, "IMG_0102.JPG", "2024-05-01T10:00:00", folder="b", cid="c1:b102")
    # only one side
    add(conn, "IMG_0100.JPG", "2024-05-02T10:00:00", folder="c", cid="c1:c100")
    c = add(conn, "IMG_0101.JPG", None, folder="c", cid="c1:c101")
    # a different camera between them
    add(conn, "IMG_0100.JPG", "2024-05-02T10:00:00", folder="d", cid="c1:d100")
    d = add(conn, "IMG_0101.JPG", None, folder="d", cid="c1:d101", make="Apple", model="iPhone 15")
    add(conn, "IMG_0102.JPG", "2024-05-02T11:00:00", folder="d", cid="c1:d102")
    # too many numbers away
    add(conn, "IMG_0100.JPG", "2024-05-02T10:00:00", folder="e", cid="c1:e100")
    e = add(conn, "IMG_0300.JPG", None, folder="e", cid="c1:e300")
    add(conn, "IMG_0500.JPG", "2024-05-02T11:00:00", folder="e", cid="c1:e500")
    # names without a number, and another folder
    add(conn, "beach.jpg", "2024-05-02T10:00:00", folder="f")
    f = add(conn, "dunes.jpg", None, folder="f")
    add(conn, "sunset.jpg", "2024-05-02T11:00:00", folder="f")
    add(conn, "IMG_0100.JPG", "2024-05-02T10:00:00", folder="g", cid="c1:g100")
    g = add(conn, "IMG_0101.JPG", None, folder="h", cid="c1:h101")
    add(conn, "IMG_0102.JPG", "2024-05-02T11:00:00", folder="g", cid="c1:g102")
    assert dates.update(conn)["guessed"] == 0
    for cid in (a, b, c, d, e, f, g):
        assert row(conn, cid)["time_source"] is None


def test_the_guess_goes_when_the_neighbours_do(conn):
    add(conn, "IMG_0410.JPG", "2024-05-04T14:00:00")
    lost = add(conn, "IMG_0411.JPG", "2024-06-30T09:00:00", source="mtime")
    add(conn, "IMG_0412.JPG", "2024-05-04T14:30:00")
    dates.update(conn)
    assert row(conn, lost)["time_source"] == "nearby"
    conn.execute("UPDATE files SET status='missing' WHERE name='IMG_0412.JPG'")
    assert dates.update(conn) == {"guessed": 0, "changed": 1}
    assert tuple(row(conn, lost))[:2] == ("2024-06-30T09:00:00", "mtime")        # its own value is back
    assert dates.guess_of(conn, lost) is None


def test_items_without_a_date_come_last_and_are_left_out_of_dates(conn):
    add(conn, "a.jpg", "2020-01-01T10:00:00", folder="x")
    copied = add(conn, "b.jpg", "2025-03-01T10:00:00", source="mtime", folder="x")
    add(conn, "c.jpg", "2024-01-01T10:00:00", folder="x")
    order = [r[0] for r in conn.execute(f"SELECT content_id FROM media m ORDER BY {library.NEWEST_FIRST}")]
    assert order[-1] == copied and order[0] == "c1:cjpg"
    where, args = library.filter_sql({"year": "2025"})
    assert conn.execute(f"SELECT COUNT(*) FROM media m WHERE {where}", args).fetchone()[0] == 0
    where, args = library.filter_sql({"year": "unknown"})
    assert [r[0] for r in conn.execute(f"SELECT content_id FROM media m WHERE {where}", args)] == [copied]
    where, args = library.filter_sql({"from": "2025-01-01", "to": "2025-12-31"})
    assert conn.execute(f"SELECT COUNT(*) FROM media m WHERE {where}", args).fetchone()[0] == 0
