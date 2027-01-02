"""A damaged index: recognised, put aside, and a new one with the newest backup in it."""

import json
import sqlite3

import pytest

from imagesorter import app, backup, damaged
from imagesorter.db import connect


def _old_index(data):
    conn = connect(data / "index.sqlite")
    conn.execute("INSERT INTO favorites(content_id, added_at) VALUES (?, 0)", ("c1:" + "a" * 32,))
    (data / "backups").mkdir()
    (data / "backups" / "imagesorter-backup-2027-01-01.json").write_text(json.dumps(backup.export(conn)))
    (data / "backups" / "imagesorter-backup-2027-01-02.json").write_text("{ half")      # not readable: the one before
    conn.close()


@pytest.mark.parametrize("damage", ["header", "middle"])
def test_start_again_keeps_the_damaged_index_and_restores_the_backup(tmp_path, damage):
    _old_index(tmp_path)
    raw = bytearray((tmp_path / "index.sqlite").read_bytes())
    if damage == "header":
        raw[:200] = b"x" * 200
    else:
        raw[100:4096] = b"\xff" * 3996
    (tmp_path / "index.sqlite").write_bytes(raw)
    with pytest.raises(sqlite3.DatabaseError) as e:
        connect(tmp_path / "index.sqlite")
    assert damaged.is_damage(e.value)
    assert "not affected" in damaged.question(tmp_path) and "backup of" in damaged.question(tmp_path)
    kept = damaged.start_again(tmp_path)
    assert kept.read_bytes() == bytes(raw)
    conn = connect(tmp_path / "index.sqlite")
    assert conn.execute("SELECT COUNT(*) FROM favorites").fetchone()[0] == 1
    conn.close()


def test_other_errors_are_not_damage():
    for text in ("database is locked", "database or disk is full", "unable to open database file"):
        assert not damaged.is_damage(sqlite3.OperationalError(text))


def test_the_app_asks_and_leaves_everything_on_no(tmp_path, monkeypatch):
    (tmp_path / "index.sqlite").write_bytes(b"not a database at all " * 100)
    asked = []
    monkeypatch.setattr(app, "_ask", lambda text: asked.append(text) or False)
    assert app.main(["--data-dir", str(tmp_path), "--browser", "--background"]) == 1
    assert len(asked) == 1 and "no backup" in asked[0]
    assert (tmp_path / "index.sqlite").read_bytes().startswith(b"not a database")


@pytest.mark.parametrize("area, size", [
    ((0, 0, 1920, 1040), (1360, 860)),
    ((0, 0, 1366, 728), (1360, 728)),
    ((0, 0, 1280, 680), (1280, 680)),
    ((0, 0, 853, 440), (853, 440)),       # 1280x720 at 150 %
    ((60, 0, 1306, 768), (1306, 768)),    # taskbar on the left
])
def test_the_window_fits_the_screen(area, size):
    p = app._window_place(area)
    assert (p["width"], p["height"]) == size
    assert p["x"] >= area[0] and p["y"] >= area[1]
    assert p["x"] + p["width"] <= area[0] + area[2] and p["y"] + p["height"] <= area[1] + area[3]
    assert p["min_size"][0] <= p["width"] and p["min_size"][1] <= p["height"]
