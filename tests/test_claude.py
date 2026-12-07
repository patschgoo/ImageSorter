"""Claude's access: the tools, the privacy switches, the sharing log, Claude Desktop's
settings file, and the MCP server (imagesorter.mcp) as Claude Desktop runs it."""

from __future__ import annotations

import base64
import io
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from imagesorter import claude, jobs, mcp
from imagesorter.db import set_setting, transaction
from imagesorter.scanner import add_root, scan_all
from imagesorter.server import AppServer
from imagesorter.stages import understand as us

from conftest import HAS_FFMPEG, ffmpeg, write


def _people_and_places(c, cid):
    t = time.time()
    with transaction(c):
        c.execute("INSERT INTO persons(person_id, name, hidden, created_at) VALUES (1,'Anna',0,?), (2,'Bob',1,?),"
                  " (3,NULL,0,?)", (t, t, t))
        vec = np.zeros(4, np.float16).tobytes()
        for n, (item, pid) in enumerate([("lake.mp4", 1), ("lake.mp4", 2), ("cake.jpg", 1), ("party.mp4", 3)]):
            c.execute("INSERT INTO faces(face_id, content_id, t, x, y, w, h, score, vec, person_id, created_at)"
                      " VALUES (?,?,?,0.1,0.1,0.2,0.2,0.9,?,?,?)", (n + 1, cid[item], 1.0, vec, pid, t))
        c.execute("INSERT INTO media_place(content_id, lat, lon, how, place_id, city, region, country, cc)"
                  " VALUES (?, 47.37, 8.54, 'gps', 2657896, 'Zurich', 'Zurich', 'Switzerland', 'CH')", (cid["lake.mp4"],))
        c.execute("INSERT INTO speech(content_id, t0, t1, text, lang) VALUES (?, 3, 5, 'Look at the boat!', 'en')",
                  (cid["lake.mp4"],))
        c.execute("UPDATE media SET taken_sort='2024-08-03T14:00:00', taken_local='2024-08-03T14:00:00', time_source='exif',"
                  " duration_s=45 WHERE content_id=?", (cid["lake.mp4"],))
        c.execute("UPDATE media SET taken_sort='2023-12-24T18:30:00', taken_local='2023-12-24T18:30:00', time_source='exif'"
                  " WHERE content_id=?", (cid["party.mp4"],))
        c.execute("UPDATE media SET taken_sort='2024-05-01T09:00:00', time_source='exif' WHERE content_id=?", (cid["cake.jpg"],))


@pytest.fixture
def server(tmp_path, resolver, monkeypatch):
    # Never touch the real Claude Desktop: its settings file goes under tmp_path.
    for var in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "XDG_CONFIG_HOME"):
        monkeypatch.setenv(var, str(tmp_path / "home" / var.lower()))
    lib = tmp_path / "lib"
    write(lib / "trips" / "lake.mp4", b"lake")
    write(lib / "party.mp4", b"party")
    lib.mkdir(exist_ok=True)
    Image.new("RGB", (800, 600), (250, 200, 200)).save(lib / "cake.jpg")
    jobs.set_stages([])
    srv = AppServer(tmp_path / "data", resolver_factory=lambda: resolver)
    resolver.plug("vol", lib)
    with srv.db() as c:
        add_root(c, resolver, str(lib))
        scan_all(c, resolver)
        cid = {r[1]: r[0] for r in c.execute("SELECT content_id, name FROM files")}
        us.save(c, cid["lake.mp4"], [
            us.Described("A boat trip and a picnic.", ["boat", "lake", "picnic"]),
            us.Described("A boat on a lake.", ["boat", "lake"], 0, 20),
            us.Described("A family has a picnic on the grass.", ["picnic", "lake"], 20, 45),
        ], "m")
        us.save(c, cid["party.mp4"], [us.Described("Children blow out candles on a cake.", ["birthday", "cake"])], "m")
        _people_and_places(c, cid)
    srv.start()
    srv.cid = cid
    srv.lib = lib
    yield srv
    srv.stop()


def _try(server, tool, **args):
    from test_app import call

    status, res, _ = call(server, "POST", "/api/claude/try", {"tool": tool, "arguments": args})
    assert status == 200
    return res


def _json(res):
    assert not res["isError"], res
    return json.loads(res["content"][0]["text"])


def _on(server, **kw):
    from test_app import call

    assert call(server, "POST", "/api/claude/settings", {"enabled": True, **kw})[0] == 200


def test_everything_is_refused_until_turned_on(server):
    res = _try(server, "search", query="boat")
    assert res["isError"] and "turned off" in res["content"][0]["text"]
    _on(server)
    assert not _try(server, "search", query="boat")["isError"]


def test_overview_people_and_places(server):
    _on(server)
    o = _json(_try(server, "library_overview"))
    assert (o["photos"], o["videos"]) == (1, 2)
    assert o["first_date"] == "2023-12-24" and o["per_year"] == {"2023": 1, "2024": 2}
    assert o["indexed"]["named_people"] == 1 and o["indexed"]["described"] == 2 and not o["pictures_allowed"]
    people = _json(_try(server, "list_people"))
    assert people["people"] == [{"name": "Anna", "items": 2}]       # Bob is hidden, the third has no name
    assert people["unnamed_groups"] == 1
    places = _json(_try(server, "list_places"))["countries"]
    assert places[0]["country"] == "Switzerland" and places[0]["towns"][0]["town"] == "Zurich"
    assert places[0]["towns"][0]["first"] == "2024-08-03"


def test_search(server):
    _on(server)
    found = _json(_try(server, "search", query="picnic on the grass"))
    assert found["total"] == 1
    lake = found["items"][0]
    assert "c1:" + lake["id"] == server.cid["lake.mp4"]
    assert lake["match"]["seen"] == "A family has a picnic on the grass." and lake["match"]["at_s"] == 20
    assert lake["people"] == ["Anna"]                                # never the hidden Bob
    assert lake["place"] == "Zurich, Switzerland" and lake["taken"] == "2024-08-03 14:00"
    assert lake["summary"] == "A boat trip and a picnic." and lake["file"] == "lake.mp4"   # no folder
    assert lake["drive_connected"] and lake["length_s"] == 45

    # Filters: dates, people, places, kinds, tags; and plain lists without a query.
    ids = lambda **a: {i["id"] for i in _json(_try(server, "search", **a))["items"]}  # noqa: E731
    hexid = {k: v.split(":")[1] for k, v in server.cid.items()}
    assert ids(**{"from": "2024"}) == {hexid["lake.mp4"], hexid["cake.jpg"]}
    assert ids(**{"from": "2024-01", "to": "2024-05-01"}) == {hexid["cake.jpg"]}
    assert ids(to="2023") == {hexid["party.mp4"]}
    assert ids(person="anna") == {hexid["lake.mp4"], hexid["cake.jpg"]}
    assert ids(person="Anna", kind="photo") == {hexid["cake.jpg"]}
    assert ids(place="Zurich") == {hexid["lake.mp4"]}
    assert ids(tag="Birthday") == {hexid["party.mp4"]}
    newest = _json(_try(server, "search", sort="oldest", limit=2))["items"]
    assert [i["id"] for i in newest] == [hexid["party.mp4"], hexid["cake.jpg"]]
    assert ids(query="candles", person="Anna") == set()

    # Mistakes come back as answers Claude can act on.
    res = _try(server, "search", person="Bob")
    assert res["isError"] and "Anna" in res["content"][0]["text"] and "Bob'" in res["content"][0]["text"]
    assert "Bob," not in res["content"][0]["text"]
    assert _try(server, "search", **{"from": "last week"})["isError"]
    assert _try(server, "search", place="Atlantis")["isError"]


def test_get_item_and_folders_switch(server):
    from test_app import call

    _on(server)
    hexid = server.cid["lake.mp4"].split(":")[1]
    item = _json(_try(server, "get_item", id=hexid))
    assert item["people"] == ["Anna"] and item["file"] == "lake.mp4"
    assert [p["from_s"] for p in item["parts"]] == [0, 20] and item["tags"] == ["boat", "lake", "picnic"]
    assert item["said"] == [{"at_s": 3, "text": "Look at the boat!"}]
    assert _try(server, "get_item", id="nope")["isError"]
    assert _try(server, "get_item", id="0" * 32)["isError"]

    call(server, "POST", "/api/claude/settings", {"paths": True})
    item = _json(_try(server, "get_item", id="c1:" + hexid))
    assert item["file"] == str(server.lib / "trips" / "lake.mp4")


def test_pictures_only_when_allowed(server):
    from test_app import call

    _on(server)
    hexid = server.cid["cake.jpg"].split(":")[1]
    res = _try(server, "get_picture", id=hexid)
    assert res["isError"] and "not allowed" in res["content"][0]["text"]
    assert call(server, "POST", "/api/claude/settings", {"pictures": True, "picture_px": 384})[0] == 200
    # Faces are blurred unless turned off, and that needs the face models (tests/test_people.py has the real ones).
    res = _try(server, "get_picture", id=hexid)
    assert res["isError"] and "face models" in res["content"][0]["text"]
    assert call(server, "POST", "/api/claude/settings", {"blur": False})[0] == 200
    assert call(server, "POST", "/api/claude/settings", {"picture_px": 999})[0] == 400
    res = _try(server, "get_picture", id=hexid)
    assert not res["isError"] and res["content"][1]["mimeType"] == "image/jpeg"
    img = Image.open(io.BytesIO(base64.b64decode(res["content"][1]["data"])))
    assert img.format == "JPEG" and max(img.size) == 384

    # The sharing log says what went out, and can be cleared.
    st = call(server, "GET", "/api/claude")[1]
    assert st["enabled"] and st["pictures"] and st["picture_px"] == 384
    assert st["log"][0]["tool"] == "get_picture" and st["log"][0]["pictures"] == 1 and st["log"][0]["bytes"] > 1000
    assert st["log"][1]["error"] and st["log"][2]["error"]          # the refused ones
    assert st["totals"]["pictures"] == 1
    call(server, "POST", "/api/claude/log/clear", {})
    assert call(server, "GET", "/api/claude")[1]["log"] == []


def test_claude_desktop_settings_file(server, tmp_path):
    from test_app import call

    st = call(server, "GET", "/api/claude")[1]["desktop"]
    assert not st["added"] and not st["installed"]
    assert json.loads(st["snippet"])["mcpServers"]["imagesorter"]["args"][:2] == ["-m", "imagesorter.mcp"]
    path = Path(st["configs"][0]["path"])
    assert str(tmp_path) in str(path)

    # Other servers and settings are kept, and the old file is backed up.
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"mcpServers": {"other": {"command": "x"}}, "theme": "dark"}), encoding="utf-8")
    status, data, _ = call(server, "POST", "/api/claude/desktop", {})
    assert status == 200 and data["changed"] == [str(path)] and data["desktop"]["added"]
    cfg = json.loads(path.read_text(encoding="utf-8"))
    assert cfg["theme"] == "dark" and set(cfg["mcpServers"]) == {"other", "imagesorter"}
    assert cfg["mcpServers"]["imagesorter"]["args"][-2:] == ["--data-dir", str(server.data_dir.resolve())]
    assert json.loads(path.with_name(path.name + ".before-imagesorter").read_text()) == \
        {"mcpServers": {"other": {"command": "x"}}, "theme": "dark"}

    call(server, "POST", "/api/claude/desktop", {"remove": True})
    assert json.loads(path.read_text(encoding="utf-8"))["mcpServers"] == {"other": {"command": "x"}}
    # The uninstaller does the same through the MCP program.
    call(server, "POST", "/api/claude/desktop", {})
    assert mcp.main(["--remove-from-claude-desktop"]) == 0
    assert json.loads(path.read_text(encoding="utf-8"))["mcpServers"] == {"other": {"command": "x"}}

    # A broken file is left alone.
    path.write_text("{ not json", encoding="utf-8")
    status, data, _ = call(server, "POST", "/api/claude/desktop", {})
    assert status == 400 and "not valid JSON" in data["error"]
    assert path.read_text(encoding="utf-8") == "{ not json"


def test_store_version_of_claude_desktop_is_found(tmp_path, monkeypatch):
    monkeypatch.setattr(claude, "SYSTEM", "windows")
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    store = write(tmp_path / "Local" / "Packages" / "Claude_abc123" / "LocalCache" / "Roaming" / "Claude"
                  / "claude_desktop_config.json", "{}")
    found = claude.desktop_configs()
    assert found == [store, tmp_path / "Roaming" / "Claude" / "claude_desktop_config.json"]
    assert claude.add_to_desktop(tmp_path / "data") == [str(store)]     # only the one in use
    assert "imagesorter" in json.loads(store.read_text())["mcpServers"]


# --- the MCP server --------------------------------------------------------------------------

def test_protocol_messages(tmp_path):
    srv = mcp.Server(tmp_path / "none")
    init = srv.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                       "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t"}}})
    assert init["result"]["protocolVersion"] == "2025-06-18"
    assert init["result"]["capabilities"] == {"tools": {"listChanged": False}}
    newer = srv.handle({"jsonrpc": "2.0", "id": 2, "method": "initialize", "params": {"protocolVersion": "2099-01-01"}})
    assert newer["result"]["protocolVersion"] == mcp.VERSIONS[0]
    assert srv.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    assert srv.handle({"jsonrpc": "2.0", "id": 3, "method": "ping"})["result"] == {}
    tools = srv.handle({"jsonrpc": "2.0", "id": 4, "method": "tools/list"})["result"]["tools"]
    assert {t["name"] for t in tools} == claude.TOOL_NAMES
    assert all(t["annotations"]["readOnlyHint"] and t["inputSchema"]["type"] == "object" for t in tools)
    assert srv.handle({"jsonrpc": "2.0", "id": 5, "method": "nope"})["error"]["code"] == mcp.METHOD_NOT_FOUND
    bad = srv.handle({"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "rm"}})
    assert bad["error"]["code"] == mcp.INVALID_PARAMS
    # No library yet: an answer for Claude, and no index is made.
    res = srv.handle({"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "search", "arguments": {}}})
    assert res["result"]["isError"] and "no library" in res["result"]["content"][0]["text"]
    assert not (tmp_path / "none" / "index.sqlite").exists()


def test_mcp_server_as_claude_desktop_runs_it(server):
    """The real process on stdin and stdout, reading the index while the app is open."""
    _on(server)
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)}
    entry = claude.bridge_command(server.data_dir)
    proc = subprocess.Popen([entry["command"], *entry["args"]], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, env=env)
    msgs = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize",
         "params": {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
         "params": {"name": "search", "arguments": {"query": "Look at the boat", "limit": 5}}},
        {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "get_picture",
                                                                       "arguments": {"id": "0" * 32}}},
    ]
    raw = "\n".join(json.dumps(m) for m in msgs) + "\nnot json\n"
    out, err = proc.communicate(raw.encode(), timeout=120)
    assert proc.returncode == 0, err.decode()
    replies = [json.loads(line) for line in out.decode().splitlines()]
    assert [r.get("id") for r in replies] == [1, 2, 3, 4, None]
    assert replies[0]["result"]["serverInfo"]["name"] == "imagesorter"
    assert len(replies[1]["result"]["tools"]) == len(claude.TOOLS)
    found = json.loads(replies[2]["result"]["content"][0]["text"])
    assert found["items"][0]["id"] == server.cid["lake.mp4"].split(":")[1]
    assert found["items"][0]["match"]["said"] == "Look at the boat!"
    assert "not allowed" in replies[3]["result"]["content"][0]["text"]
    assert replies[4]["error"]["code"] == mcp.PARSE_ERROR
    # The calls are in the app's sharing log.
    with server.db() as c:
        assert [r[0] for r in c.execute("SELECT tool FROM claude_log ORDER BY log_id")] == ["search", "get_picture"]
    # ... and in the server's own log, not on stdout.
    assert "tool search" in (server.data_dir / "logs" / "mcp.log").read_text(encoding="utf-8")


def test_turned_off_after_start(server, tmp_path):
    _on(server)
    srv = mcp.Server(server.data_dir)
    call = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "list_people", "arguments": {}}}
    assert not srv.handle(call)["result"]["isError"]
    with server.db() as c:
        with transaction(c):
            set_setting(c, "claude", "no")
    assert srv.handle(call)["result"]["isError"]


@pytest.mark.skipif(not HAS_FFMPEG, reason="needs FFmpeg")
def test_kept_frames_while_the_drive_is_unplugged(server, resolver):
    """With 'Keep video frames' on, Claude (and the viewer) still sees a video whose drive is unplugged."""
    from test_app import call, wait_idle

    from imagesorter.stages import frames

    assert frames.times_for(40) == [6.7, 20.0, 33.3] and frames.times_for(0) == [0.0]
    assert len(frames.times_for(3600)) == frames.MAX_FRAMES
    ffmpeg("-f", "lavfi", "-i", "testsrc=size=320x240:rate=5", "-t", "40", "-c:v", "mpeg4", str(server.lib / "clip.mp4"))
    jobs.set_stages([frames.STAGE])
    with server.db() as c:
        scan_all(c, server.resolver_factory())
        cid = c.execute("SELECT content_id FROM files WHERE name='clip.mp4'").fetchone()[0]
        c.execute("UPDATE media SET duration_s=40 WHERE content_id=?", (cid,))
        with pytest.raises(jobs.StepOff):
            frames.check(c)                  # off until turned on
    _on(server, pictures=True, blur=False, picture_px=1024)
    assert call(server, "GET", "/api/claude")[1]["frames_kept"] == {"videos": 0, "bytes": 0}
    assert call(server, "POST", "/api/claude/settings", {"frames": True})[1]["frames"]
    wait_idle(server.indexer)
    assert [t for t, _ in frames.kept(server.data_dir, cid)] == [6.7, 20.0, 33.3]
    kept = call(server, "GET", "/api/claude")[1]["frames_kept"]
    assert kept["videos"] == 1 and kept["bytes"] > 1000
    with Image.open(frames.kept(server.data_dir, cid)[0][1]) as img:
        assert img.size == (1024, 768)       # big enough for the biggest picture Claude can get

    resolver.unplug("vol")
    server.refresh_volumes_soon(force=True)
    for _ in range(50):
        with server.db() as c:
            if not c.execute("SELECT is_online FROM volumes").fetchone()[0]:
                break
        time.sleep(0.1)
    res = _try(server, "get_picture", id=cid, at=19)
    assert not res["isError"], res
    assert "kept on this PC" in res["content"][0]["text"] and "6.7, 20, 33.3" in res["content"][0]["text"]
    assert res["content"][0]["text"].startswith("video ") and "at 20.0 s" in res["content"][0]["text"]
    img = Image.open(io.BytesIO(base64.b64decode(res["content"][1]["data"])))
    assert max(img.size) == 1024             # not the small preview
    hexid = cid.split(":")[1]
    status, body, headers = call(server, "GET", f"/frame/{hexid}?at=30")    # the viewer, too
    assert status == 200 and headers.get("Content-Type") == "image/webp"

    # Deleting them (the switch stays as it is) and turning it off.
    assert call(server, "POST", "/api/claude/frames/forget", {})[1]["frames_kept"]["videos"] == 0
    assert frames.kept(server.data_dir, cid) == []
    assert "small preview" in _try(server, "get_picture", id=cid)["content"][0]["text"] or \
        _try(server, "get_picture", id=cid)["isError"]
    assert not call(server, "POST", "/api/claude/settings", {"frames": False})[1]["frames"]
