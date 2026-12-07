"""Camera clocks that were off, found with pictures of the same moment from the phone."""

from __future__ import annotations

import numpy as np

from imagesorter import clock, places
from imagesorter.db import now

from test_places import BCN, add


def vec(conn, cid, v):
    v = (v / np.linalg.norm(v)).astype(np.float16)
    conn.execute("INSERT INTO vectors(content_id, model, t, vec) VALUES (?, 'siglip', -1, ?)", (cid, v.tobytes()))


def test_a_camera_on_home_time_is_moved_to_the_phones_time(conn):
    rng = np.random.default_rng(7)
    # The phone in Barcelona (UTC+2); the camera still on UTC: its clock says 2 hours earlier.
    for i in range(4):
        scene = rng.normal(size=64)
        t = f"2024-06-03T1{i}:00:00"
        add(conn, f"c1:ph{i}", t, at=BCN, offset=120, utc=f"2024-06-03T{8 + i:02d}:00:00Z", source=None)
        conn.execute("UPDATE media SET make='Apple', model='iPhone 15' WHERE content_id=?", (f"c1:ph{i}",))
        vec(conn, f"c1:ph{i}", scene)
        add(conn, f"c1:cam{i}", f"2024-06-03T{8 + i:02d}:01:00")
        vec(conn, f"c1:cam{i}", scene + rng.normal(scale=0.1, size=64))     # the same view, a little different
    add(conn, "c1:cam_other", "2024-06-03T12:30:00")                         # the same camera, no pair: moved too
    add(conn, "c1:cam_later", "2024-06-20T12:30:00")                         # another session: no pairs, not moved
    vec(conn, "c1:unrelated", rng.normal(size=64))
    conn.execute("UPDATE media SET make='Canon', model='EOS R6' WHERE content_id LIKE 'c1:cam%'")
    r = clock.update(conn)
    assert r["corrected"] == 5
    cam = conn.execute("SELECT * FROM media WHERE content_id='c1:cam0'").fetchone()
    assert cam["taken_local"] == "2024-06-03T10:00:00" and cam["tz_offset_min"] == 120
    assert cam["taken_utc"] == "2024-06-03T08:00:00Z" and cam["time_source"] == "exif"
    assert conn.execute("SELECT taken_local FROM media WHERE content_id='c1:cam_other'").fetchone()[0] == "2024-06-03T14:29:00"
    assert conn.execute("SELECT taken_local FROM media WHERE content_id='c1:cam_later'").fetchone()[0] == "2024-06-20T12:30:00"
    assert clock.fix_of(conn, "c1:cam0") == {"kind": "clock", "shift_min": 119, "pairs": 4}
    assert not clock.update(conn)["changed"]

    # With the times right, the camera photos borrow the phone's place.
    places.update(conn)
    assert places.place_of(conn, "c1:cam_other")["city"] == "Barcelona"

    # The pairs go (smart search turned off): the camera's own times come back.
    conn.execute("DELETE FROM vectors")
    clock.update(conn)
    assert conn.execute("SELECT taken_local, tz_offset_min FROM media WHERE content_id='c1:cam0'").fetchone()[:] == \
        ("2024-06-03T08:01:00", None)
    assert conn.execute("SELECT COUNT(*) FROM time_fix").fetchone()[0] == 0


def test_a_right_clock_and_too_few_pairs_change_nothing(conn):
    rng = np.random.default_rng(3)
    for i in range(4):
        scene = rng.normal(size=64)
        add(conn, f"c1:ph{i}", f"2024-06-03T1{i}:00:00", offset=120, utc=f"2024-06-03T{8 + i:02d}:00:00Z")
        conn.execute("UPDATE media SET make='Apple', model='iPhone' WHERE content_id=?", (f"c1:ph{i}",))
        vec(conn, f"c1:ph{i}", scene)
        add(conn, f"c1:cam{i}", f"2024-06-03T1{i}:02:00")                   # 2 minutes off: fine as it is
        vec(conn, f"c1:cam{i}", scene)
    conn.execute("UPDATE media SET make='Sony', model='A7' WHERE content_id LIKE 'c1:cam%'")
    assert clock.update(conn)["corrected"] == 0
    conn.execute("UPDATE media SET taken_local='2024-06-03T08:00:00' WHERE content_id='c1:cam0'")
    conn.execute("UPDATE media SET taken_local='2024-06-03T09:00:00' WHERE content_id='c1:cam1'")
    conn.execute("DELETE FROM vectors WHERE content_id IN ('c1:cam2', 'c1:cam3')")
    assert clock.update(conn, force=True)["corrected"] == 0                 # two pairs are not enough
    assert now() > 0
