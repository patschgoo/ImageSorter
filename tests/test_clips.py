"""Send a video moment to a video editor: the clip bin, the edit lists (FCP7 XML, FCPXML, EDL)
and trimmed copies, exact and fast."""

from __future__ import annotations

import shutil
import subprocess
import time
import xml.etree.ElementTree as ET
from fractions import Fraction

import pytest

from imagesorter import clips
from imagesorter.scanner import add_root, scan_all

from test_app import call, server  # noqa: F401 - the server fixture

FFMPEG = shutil.which("ffmpeg")
needs_ffmpeg = pytest.mark.skipif(FFMPEG is None, reason="needs ffmpeg")


def _video(path, seconds=30, rate="30000/1001"):
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc=size=320x240:rate={rate}",
                    "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000", "-t", str(seconds),
                    "-c:v", "mpeg4", "-g", "60", "-c:a", "aac", "-shortest", str(path)], check=True)
    return path


def _wait(srv):
    for _ in range(600):
        st = call(srv, "GET", "/api/clips")[1]["export"]
        if st["phase"] != "running":
            return st
        time.sleep(0.05)
    raise AssertionError("export did not finish")


def test_moment_rules():
    assert clips.around(12, 5) == (0.0, 12.0)                 # a short video: all of it
    assert clips.around(134, 36) == (29.0, 46.0)              # 7 s before, 10 s after
    assert clips.around(134, 130) == (117.0, 134.0)           # near the end: still 17 s
    assert clips.check_moment(60, -3, 10) == (0.0, 10.0)
    assert clips.check_moment(60, 50, 90) == (50.0, 60.0)
    with pytest.raises(clips.ClipError):
        clips.check_moment(60, 20, 20)
    with pytest.raises(clips.ClipError):
        clips.check_moment(60, float("nan"), 3)
    assert clips.snap_rate(29.98) == Fraction(30000, 1001) and clips.snap_rate(25.0) == 25
    assert clips.file_url("D:\\Videos\\Mia 7\\a.mov") == "file://localhost/D%3A/Videos/Mia%207/a.mov"
    assert clips.file_url("\\\\nas\\photos\\a.mov") == "file://nas/photos/a.mov"


def _clip(name, start, length, rate=Fraction(30000, 1001)):
    p = clips.Probe(rate=rate, width=1920, height=1080, duration=120.0)
    return clips.Clip(name, f"D:\\Videos\\{name}", p, start, length, "“Happy birthday”", 120.0)


def test_edit_lists():
    cs = [_clip("IMG_4521.MOV", 29.0, 17.0), _clip("IMG_4530.MOV", 3.0, 10.0, Fraction(25))]
    root = ET.fromstring(clips.fcp7_xml("Mia 7", cs).split("\n", 2)[2])
    seq = root.find("sequence")
    assert seq.findtext("name") == "Mia 7" and seq.findtext("rate/timebase") == "30" and seq.findtext("rate/ntsc") == "TRUE"
    v = seq.findall("media/video/track/clipitem")
    a = seq.findall("media/audio/track/clipitem")
    assert len(v) == 2 and len(a) == 2
    assert (v[0].findtext("in"), v[0].findtext("out"), v[0].findtext("start"), v[0].findtext("end")) == ("869", "1378", "0", "509")
    assert v[0].find("file").findtext("pathurl") == "file://localhost/D%3A/Videos/IMG_4521.MOV"
    assert (v[1].findtext("in"), v[1].findtext("out"), v[1].findtext("start")) == ("75", "325", "509")   # its own rate (25)
    assert v[1].findtext("rate/timebase") == "25" and a[1].find("file").get("id") == v[1].find("file").get("id")
    assert int(seq.findtext("duration")) == 509 + 300

    fx = ET.fromstring(clips.fcpxml("Mia 7", cs).split("\n", 2)[2])
    spine = fx.findall(".//spine/asset-clip")
    assert [c.get("offset") for c in spine] == ["0s", "509509/30000s"]
    assert spine[0].get("start") == "869869/30000s" and spine[1].get("start") == "3s"
    assert fx.find(".//asset/media-rep").get("src") == "file:///D%3A/Videos/IMG_4521.MOV"

    text = clips.edl("Mia 7", cs)
    lines = text.split("\r\n")
    assert lines[0] == "TITLE: Mia 7" and lines[1] == "FCM: NON-DROP FRAME"
    assert lines[3].startswith("001  IMG4521  AA/V  C        00:00:28:29 00:00:45:28 01:00:00:00 01:00:16:29")
    assert "* FROM CLIP NAME: IMG_4521.MOV" in lines and "* SOURCE FILE: D:\\Videos\\IMG_4521.MOV" in lines


@needs_ffmpeg
def test_probe_and_trim(tmp_path):
    src = _video(tmp_path / "in.mp4", 20)
    p = clips.probe(FFMPEG, str(src))
    assert p.rate == Fraction(30000, 1001) and (p.width, p.height) == (320, 240) and p.audio and 19.5 < p.duration < 20.5
    exact = tmp_path / "exact.mp4"
    clips.trim(FFMPEG, str(src), exact, 5.3, 4.0, "exact")
    assert abs(clips.probe(FFMPEG, str(exact)).duration - 4.0) < 0.15
    fast = tmp_path / "fast.mp4"
    clips.trim(FFMPEG, str(src), fast, 5.3, 4.0, "fast")
    d = clips.probe(FFMPEG, str(fast)).duration
    assert 3.9 < d < 6.5                 # starts at the keyframe before (every 2 s here)


@needs_ffmpeg
def test_clip_bin_and_export(server, tmp_path):
    _video(server.lib / "Videos" / "Mia 7.mp4", 30)
    _video(server.lib / "Videos" / "cake.mp4", 12, rate="25")
    with server.db() as c:
        add_root(c, server.resolver_factory(), str(server.lib))
        scan_all(c, server.resolver_factory())
        ids = {}
        for name, dur in (("Mia 7.mp4", 30.0), ("cake.mp4", 12.0)):
            cid = c.execute("SELECT content_id FROM files WHERE name=?", (name,)).fetchone()[0]
            c.execute("UPDATE media SET duration_s=? WHERE content_id=?", (dur, cid))
            ids[name] = cid
        c.execute("INSERT INTO speech(content_id, t0, t1, text) VALUES (?, 8.0, 9.5, 'Happy birthday, Mia!')", (ids["Mia 7.mp4"],))
        photo = c.execute("SELECT content_id FROM media WHERE kind='photo'").fetchone()[0]
    mia, cake = ids["Mia 7.mp4"][3:], ids["cake.mp4"][3:]

    bad = call(server, "POST", "/api/clips", {"id": photo[3:], "at": 1})
    assert bad[0] == 400, bad[1]       # photos cannot
    r = call(server, "POST", "/api/clips", {"id": mia, "at": 9})[1]
    assert (r["start"], r["end"], r["bin"]) == (2.0, 19.0, 1)
    assert call(server, "POST", "/api/clips", {"id": mia, "at": 9})[1]["bin"] == 1         # the same moment once
    r2 = call(server, "POST", "/api/clips", {"id": cake, "start": 1, "end": 4})[1]
    b = call(server, "GET", "/api/clips")[1]
    assert [x["name"] for x in b["bin"]] == ["Mia 7.mp4", "cake.mp4"]
    assert b["bin"][0]["label"] == "“Happy birthday, Mia!”" and b["bin"][0]["online"]
    assert call(server, "GET", "/api/state")[1]["clips"]["bin"] == 2
    call(server, "POST", "/api/clips/order", {"clips": [r2["clip"], r["clip"]]})
    call(server, "POST", f"/api/clips/{r['clip']}", {"start": 3, "end": 13})
    b = call(server, "GET", "/api/clips")[1]["bin"]
    assert [x["name"] for x in b] == ["cake.mp4", "Mia 7.mp4"] and (b[1]["start"], b[1]["end"]) == (3.0, 13.0)

    # The whole bin as one edit list for Resolve: points at the originals, nothing copied.
    out = tmp_path / "Edits"
    assert call(server, "POST", "/api/clips/export", {"bin": True, "how": "list", "editor": "resolve",
                                                     "name": "Mia 7", "folder": str(out)})[0] == 200
    st = _wait(server)
    assert st["phase"] == "done" and [f["name"] for f in st["files"]] == ["Mia 7.xml", "Mia 7.edl"]
    assert sorted(p.name for p in out.iterdir()) == ["Mia 7.edl", "Mia 7.xml"]
    seq = ET.fromstring((out / "Mia 7.xml").read_text(encoding="utf-8").split("\n", 2)[2]).find("sequence")
    items = seq.findall("media/video/track/clipitem")
    assert [i.findtext("name") for i in items] == ["cake.mp4", "“Happy birthday, Mia!”"]
    assert "Mia%207.mp4" in items[1].find("file").findtext("pathurl")
    assert call(server, "GET", "/api/clips")[1]["editor"] == "resolve"          # remembered for next time

    # One moment, as a trimmed copy with 2 s extra: the timeline still starts at the moment.
    assert call(server, "POST", "/api/clips/export", {"id": mia, "start": 8, "end": 12, "how": "exact", "extra": 2,
                                                     "editor": "premiere", "name": "Mia 7", "folder": str(out)})[0] == 200
    st = _wait(server)
    assert st["phase"] == "done", st
    names = [f["name"] for f in st["files"]]
    assert names == ["Mia 7 01 - Mia 7.mp4", "Mia 7 (2).xml", "Mia 7 (2).edl"]      # never overwrites
    copy = clips.probe(FFMPEG, str(out / names[0]))
    assert abs(copy.duration - 8.0) < 0.2
    item = ET.fromstring((out / "Mia 7 (2).xml").read_text(encoding="utf-8").split("\n", 2)[2]).find(
        "sequence/media/video/track/clipitem")
    assert (item.findtext("in"), item.findtext("out")) == ("60", "180")      # 2 s in, 4 s long at 29.97

    assert call(server, "POST", "/api/clips/export", {"id": mia, "start": 8, "end": 12, "how": "list",
                                                     "editor": "fcp", "name": "One", "folder": str(out)})[0] == 200
    assert [f["name"] for f in _wait(server)["files"]] == ["One.fcpxml", "One.edl"]
    assert call(server, "POST", "/api/clips/export", {"bin": True, "how": "list", "folder": "relative"})[0] == 400

    # No editor needed: the bin becomes one plain MP4 (a 25 fps and a 29.97 fps video joined).
    assert call(server, "POST", "/api/clips/export", {"bin": True, "editor": "video", "how": "list",
                                                     "name": "Mia 7", "folder": str(out)})[0] == 200
    st = _wait(server)
    assert st["phase"] == "done", st
    assert [f["name"] for f in st["files"]] == ["Mia 7.mp4"] and st["files"][0]["kind"] == "video"
    joined = clips.probe(FFMPEG, str(out / "Mia 7.mp4"))
    assert abs(joined.duration - 13.0) < 0.3 and joined.audio and (joined.width, joined.height) == (320, 240)
    assert not [p for p in out.iterdir() if p.name.startswith(".parts")]
    assert call(server, "POST", "/api/clips/export", {"id": cake, "start": 1, "end": 3, "editor": "video",
                                                     "name": "Cake", "folder": str(out)})[0] == 200
    st = _wait(server)
    assert [f["name"] for f in st["files"]] == ["Cake.mp4"]
    assert abs(clips.probe(FFMPEG, str(out / "Cake.mp4")).duration - 2.0) < 0.15

    call(server, "DELETE", f"/api/clips/{r2['clip']}")
    assert len(call(server, "GET", "/api/clips")[1]["bin"]) == 1
    call(server, "POST", "/api/clips/clear", {})
    assert call(server, "GET", "/api/clips")[1]["bin"] == []


@needs_ffmpeg
def test_a_damaged_video_is_left_out_of_the_joined_one(tmp_path):
    good = [_video(tmp_path / f"v{i}.mp4", 4) for i in range(2)]
    bad = tmp_path / "sound only.mp4"
    subprocess.run([FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", "sine=d=4", str(bad)], check=True)

    def item(p):
        return {"src": str(p), "name": p.name, "start": 1, "end": 3, "label": None}

    sender = clips.Exporter()
    args = dict(ffmpeg=FFMPEG, title="T", how="exact", editor="video", extra=0.0)

    def done():
        while sender.snapshot()["phase"] == "running":
            time.sleep(0.05)
        return sender.snapshot()

    sender.start([item(good[0]), item(bad), item(good[1])], folder=tmp_path / "out", **args)
    st = done()
    assert (st["phase"], st["clips"], st["broken"], st["seconds"]) == ("done", 2, 1, 4.0)
    sender.start([item(bad), item(bad)], folder=tmp_path / "out2", **args)
    assert done()["phase"] == "failed"
