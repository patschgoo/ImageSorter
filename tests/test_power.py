"""This PC: AI steps wait while a game runs (and not otherwise), the PC is kept awake while indexing,
and the magic packet for waking the PC from the phone."""

from __future__ import annotations

import time

import pytest

from imagesorter import jobs, power
from imagesorter.db import set_setting
from imagesorter.indexer import Indexer
from imagesorter.scanner import add_root

from test_app import make_photo, wait_idle


def test_magic_packet():
    p = power.magic_packet("AA:BB:CC:DD:EE:0F")
    assert len(p) == 102 and p[:6] == b"\xff" * 6 and p[6:12] == bytes.fromhex("aabbccddee0f") and p[-6:] == p[6:12]
    with pytest.raises(ValueError):
        power.magic_packet("AA:BB")


def _lib(tmp_path, resolver, conn, n=3):
    lib = tmp_path / "lib"
    for i in range(n):
        make_photo(lib / f"{i}.jpg", (8, 8), (i, i, i))
    resolver.plug("vol", lib)
    add_root(conn, resolver, str(lib))


def test_gpu_steps_wait_for_a_game(tmp_path, resolver, conn, monkeypatch):
    seen = []
    jobs.set_stages([
        jobs.Stage("cpu", 1, lambda c, items: seen.append("cpu") or {i.content_id: None for i in items}),
        jobs.Stage("gpu", 1, lambda c, items: seen.append("gpu") or {i.content_id: None for i in items}, lane="gpu"),
    ])
    _lib(tmp_path, resolver, conn)
    answers = ["fullscreen", "fullscreen", None]
    monkeypatch.setattr(power, "game_running", lambda **kw: answers.pop(0) if answers else None)
    monkeypatch.setattr(power, "GAME_CHECK_EVERY_S", 0.05)
    ix = Indexer(tmp_path / "data" / "index.sqlite", lambda: resolver)
    ix.start()
    saw_game = False
    end = time.time() + 10
    while ix.is_running() and time.time() < end:
        saw_game = saw_game or ix.snapshot()["game"] == "fullscreen"
        time.sleep(0.005)
    snap = wait_idle(ix)
    assert seen == ["cpu", "gpu"] and not answers           # the CPU step never asked; the GPU step waited
    assert snap["summary"]["gpu"]["done"] == 3 and snap["game"] is None
    assert saw_game


def test_pause_for_games_off(tmp_path, resolver, conn, monkeypatch):
    jobs.set_stages([jobs.Stage("gpu", 1, lambda c, items: {i.content_id: None for i in items}, lane="gpu")])
    _lib(tmp_path, resolver, conn)
    set_setting(conn, "pause_for_games", "no")
    conn.commit()
    monkeypatch.setattr(power, "game_running", lambda **kw: pytest.fail("asked although it is off"))
    ix = Indexer(tmp_path / "data" / "index.sqlite", lambda: resolver)
    ix.start()
    assert wait_idle(ix)["summary"]["gpu"]["done"] == 3


def test_kept_awake_while_indexing(tmp_path, resolver, conn, monkeypatch):
    during = []
    jobs.set_stages([jobs.Stage("s", 1, lambda c, items: during.append(power.awake_now()) or {i.content_id: None for i in items})])
    _lib(tmp_path, resolver, conn, 1)
    monkeypatch.setattr(power, "IS_WINDOWS", True)
    monkeypatch.setattr(power, "_set_state", lambda flags: True)
    monkeypatch.setattr(power, "on_battery", lambda: False)
    ix = Indexer(tmp_path / "data" / "index.sqlite", lambda: resolver)
    ix.start()
    wait_idle(ix)
    assert during == [True] and not power.awake_now()
