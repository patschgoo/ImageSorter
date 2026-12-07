"""What happens in videos and photos: descriptions and tags.

Most tests need no model: how a video is cut into parts, how the model's answers
are cleaned up, the step with a fake model, and search and the API with
descriptions put in by hand. The real models (Qwen3-VL 2B, Qwen3.5 2B) run in the test
marked real_model, each skipped unless it is downloaded (IMAGESORTER_MODELS).
"""

from __future__ import annotations

import dataclasses
import json
import os
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from imagesorter import jobs
from imagesorter.ai import models as ai_models
from imagesorter.ai import vlm as ai_vlm
from imagesorter.db import set_setting, transaction
from imagesorter.jobs import StepOff
from imagesorter.scanner import add_root, scan_all
from imagesorter.server import AppServer
from imagesorter.stages import understand as us
from imagesorter.stages.visual import active_model, to_blob

from conftest import HAS_FFMPEG, ffmpeg, write


# --- parts of a video ------------------------------------------------------------------------

def _unit(k: int, dim: int = 8) -> np.ndarray:
    v = np.zeros(dim, np.float32)
    v[k] = 1
    return v


def test_a_video_is_cut_where_the_picture_changes():
    times = [float(t) for t in range(0, 40, 2)]
    vecs = np.stack([_unit(0) if t < 20 else _unit(1) for t in times])
    parts = us.parts_from_vectors(times, vecs, 40)
    assert [(p.t0, p.t1) for p in parts] == [(0, 20), (20, 40)]
    # The same picture all along: one part, cut only at PART_MAX_S.
    same = us.parts_from_vectors(times, np.stack([_unit(0)] * len(times)), 40)
    assert [(p.t0, p.t1) for p in same] == [(0, 40)]
    long = [float(t) for t in range(0, 130, 2)]
    assert len(us.parts_from_vectors(long, np.stack([_unit(0)] * len(long)), 130)) == 3


def test_short_parts_are_joined():
    # A change at 2 s is too early for a part; a change 3 s before the end makes no part of its own.
    times = [0.0, 2.0, 4.0, 6.0, 8.0, 10.0, 12.0, 14.0, 16.0, 18.0]
    vecs = np.stack([_unit(0), _unit(1), _unit(1), _unit(1), _unit(1), _unit(1), _unit(1), _unit(1), _unit(2), _unit(2)])
    parts = us.parts_from_vectors(times, vecs, 19)
    assert parts[0].t0 == 0 and parts[-1].t1 == 19
    assert all(p.t1 - p.t0 >= us.PART_MIN_S for p in parts)


def test_at_most_max_parts():
    times = [float(t) for t in range(0, 600, 2)]
    vecs = np.stack([_unit((int(t) // 10) % 8) for t in times])     # a new picture every 10 s
    parts = us.parts_from_vectors(times, vecs, 600)
    assert len(parts) == us.MAX_PARTS
    assert parts[0].t0 == 0 and parts[-1].t1 == 600
    assert all(a.t1 == b.t0 for a, b in zip(parts, parts[1:]))


def test_fixed_parts_and_frame_times():
    assert [(p.t0, p.t1) for p in us.fixed_parts(10)] == [(0, 10)]
    assert len(us.fixed_parts(95)) == 3
    assert len(us.fixed_parts(3 * 3600)) == us.MAX_PARTS
    assert us.frame_times(us.Part(0, 60)) == [5.0, 15.0, 25.0, 35.0, 45.0, 55.0]
    assert us.frame_times(us.Part(10, 13)) == [10.75, 12.25]     # a short part gets two frames
    assert us.clock(75) == "1:15" and us.clock(3725) == "1:02:05"


def test_parts_come_from_the_smart_search_vectors(conn):
    with transaction(conn):
        conn.execute("INSERT INTO vectors(content_id, model, t, vec) VALUES ('v', ?, -1, ?)",
                     (active_model(conn).id, to_blob(_unit(0))))
        for t in range(0, 30, 2):
            conn.execute("INSERT INTO vectors(content_id, model, t, vec) VALUES ('v', ?, ?, ?)",
                         (active_model(conn).id, float(t), to_blob(_unit(0 if t < 14 else 3))))
    assert [(p.t0, p.t1) for p in us.video_parts(conn, "v", 30)] == [(0, 14), (14, 30)]
    assert [(p.t0, p.t1) for p in us.video_parts(conn, "other", 70)] == [(0, 35), (35, 70)]


# --- the model's answers -----------------------------------------------------------------------

def test_answers_are_read_even_when_wrapped_or_cut_off():
    fenced = '```json\n{"summary": "A dog runs.", "tags": ["dog", "park"]}\n```'
    assert ai_vlm.parse_json(fenced) == {"summary": "A dog runs.", "tags": ["dog", "park"]}
    cut = '{"summary": "Kids open presents.", "tags": ["gift", "christ'
    assert ai_vlm.parse_json(cut)["summary"] == "Kids open presents."
    assert ai_vlm.parse_json('{"summary": "A cake with cand') == {"summary": "A cake with cand"}
    assert ai_vlm.parse_json("I cannot see anything.") is None


def test_tags_are_cleaned():
    tags = ["Dog", "dogs", "person", "Beach!", "red", "a very long tag with many words", 3, "kids",
            "birthday party", "outdoor scene", "Birthday Party", "place", "activities"]
    assert ai_vlm.clean_tags(tags) == ["dog", "beach", "child", "birthday party"]
    assert ai_vlm.clean_tags("dog, cat") == []
    assert len(ai_vlm.clean_tags([f"tag{i}" for i in range(30)])) == 10


def test_summaries_are_cleaned():
    assert ai_vlm.clean_summary("  The video shows  a man   fishing. ") == "A man fishing."
    assert ai_vlm.clean_summary(None) == ""
    assert us.top_tags([["beach", "dog"], ["dog", "ball"], ["sea", "dog", "ball"]]) == ["dog", "ball", "beach", "sea"]


def test_looping_answers_are_stopped():
    assert not ai_vlm._looping(list(range(40)))
    assert ai_vlm._looping([1, 2, 3] * 20, span=3, times=3)


def test_picture_patches_match_the_qwen_processor():
    img = Image.new("RGB", (640, 360), (200, 100, 50))
    x, grid = ai_vlm.patches(img, us.VIDEO_PIXELS)
    _, gh, gw = grid
    assert gh % 2 == 0 and gw % 2 == 0 and gh * gw * 256 <= us.VIDEO_PIXELS
    assert x.shape == (gh * gw, 3 * 2 * 16 * 16)
    assert abs(float(x[0, 0]) - (200 / 255 * 2 - 1)) < 1e-5     # red channel first, scaled to [-1, 1]
    assert ai_vlm.smart_resize(1080, 1920, 448 * 448)[0] % 32 == 0


# --- the step, with a fake model ------------------------------------------------------------

class FakeVlm:
    def __init__(self) -> None:
        self.calls: list[tuple[int, str]] = []
        self.systems: list[str] = []

    def generate(self, pictures, prompt, system=None, max_pixels=0, max_new=0, should_stop=None):
        self.calls.append((len(pictures), prompt))
        self.systems.append(system or "")
        if not pictures:
            js = {"summary": "A day at the lake: a boat trip, then a picnic."}
        elif "part 1" in prompt:
            js = {"summary": "the video shows a boat on a lake.", "tags": ["boat", "lake", "person"]}
        elif "part 2" in prompt:
            js = {"summary": "A family has a picnic.", "tags": ["picnic", "lake", "Food"]}
        elif "photo" in prompt:
            js = {"summary": "A birthday cake with candles.", "tags": ["cake", "candles", "birthday"]}
        else:
            js = {"summary": "A dog plays in the snow.", "tags": ["dog", "snow"]}
        return ai_vlm.Result("```json\n" + json.dumps(js) + "\n```", 100, 20)


@pytest.fixture
def library(tmp_path, resolver, conn, monkeypatch):
    lib = tmp_path / "lib"
    write(lib / "lake.mp4", b"lake")
    write(lib / "dog.mp4", b"dog")
    lib.mkdir(exist_ok=True)
    Image.new("RGB", (300, 200), (250, 200, 200)).save(lib / "cake.jpg")
    resolver.plug("vol", lib)
    add_root(conn, resolver, str(lib))
    scan_all(conn, resolver)
    fake = FakeVlm()
    monkeypatch.setattr(us, "get_model", lambda folder, spec, gpu: fake)
    monkeypatch.setattr(us.ai_models, "is_ready", lambda data_dir, spec: True)
    monkeypatch.setattr(us.tools, "find_ffmpeg", lambda configured=None: "ffmpeg")
    monkeypatch.setattr(us, "grab", lambda ffmpeg, path, t, width=0: Image.new("RGB", (64, 36)))
    lake = conn.execute("SELECT content_id FROM files WHERE name='lake.mp4'").fetchone()[0]
    real_parts = us.video_parts
    monkeypatch.setattr(us, "video_parts", lambda c, cid, d: [us.Part(0, 20), us.Part(20, 45)] if cid == lake
                        else real_parts(c, cid, d))
    set_setting(conn, "understand", "yes")
    stage = dataclasses.replace(us.STAGE, requires=())
    jobs.set_stages([stage])
    jobs.sync_versions(conn)
    fake.stage = stage
    fake.cid = {r[1]: r[0] for r in conn.execute("SELECT content_id, name FROM files")}
    return fake


def test_step_is_off_until_turned_on_and_downloaded(conn):
    with pytest.raises(StepOff, match="off"):
        us.check(conn)
    set_setting(conn, "understand", "yes")
    with pytest.raises(StepOff, match="not downloaded"):
        us.check(conn)


def test_model_choice(conn, monkeypatch):
    monkeypatch.setattr(us, "gpu_available", lambda: False)
    assert us.model(conn) is ai_vlm.QWEN35_2B
    monkeypatch.setattr(us, "gpu_available", lambda: True)
    assert us.model(conn) is ai_vlm.QWEN3_VL_2B
    set_setting(conn, "search_gpu", "no")
    assert us.model(conn) is ai_vlm.QWEN35_2B
    set_setting(conn, "understand_model", ai_vlm.QWEN3_VL_2B.id)
    assert us.model(conn) is ai_vlm.QWEN3_VL_2B


def test_videos_are_described_part_by_part(conn, library):
    set_setting(conn, "understand_photos", "no")
    us.check(conn)
    assert jobs.run_stage(conn, library.stage).failed == 0
    lake = us.of(conn, library.cid["lake.mp4"])
    assert lake["summary"] == "A day at the lake: a boat trip, then a picnic."
    assert lake["parts"] == [{"t0": 0, "t1": 20, "text": "A boat on a lake."},
                             {"t0": 20, "t1": 45, "text": "A family has a picnic."}]
    assert lake["tags"] == ["lake", "boat", "picnic", "food"]
    dog = us.of(conn, library.cid["dog.mp4"])
    assert dog == {"summary": "A dog plays in the snow.", "parts": [], "tags": ["dog", "snow"]}
    # The photo is left without a description while "photos too" is off.
    assert us.of(conn, library.cid["cake.jpg"]) is None
    # Six frames per part; the dog video's length is not known (no metadata step here): two frames.
    assert sorted(n for n, _ in library.calls) == [0, 2, 6, 6]

    set_setting(conn, "understand_photos", "yes")
    assert us.requeue(conn, "photo") == 1
    assert jobs.run_stage(conn, library.stage).done == 1
    assert us.of(conn, library.cid["cake.jpg"])["tags"] == ["cake", "candles", "birthday"]


def test_a_video_without_frames_fails_alone(conn, library, monkeypatch):
    def grab(ffmpeg, path, t, width=0):
        if "dog" in path:
            raise RuntimeError("broken")
        return Image.new("RGB", (64, 36))

    monkeypatch.setattr(us, "grab", grab)
    set_setting(conn, "understand_photos", "no")
    r = jobs.run_stage(conn, library.stage)
    assert r.failed == 1
    err = conn.execute("SELECT error FROM stage_state WHERE stage='understand' AND content_id=?",
                       (library.cid["dog.mp4"],)).fetchone()[0]
    assert "no description" in err
    assert us.of(conn, library.cid["lake.mp4"])


def test_descriptions_are_searchable(conn, library):
    from imagesorter.search import seen

    set_setting(conn, "understand_photos", "yes")
    jobs.run_stage(conn, library.stage)
    found = seen(conn, "picnic at the lake")
    assert set(found) == {library.cid["lake.mp4"]}
    assert found[library.cid["lake.mp4"]].text == "A family has a picnic."
    # Word forms: "candle" finds "candles", "birthdays" finds "birthday".
    assert set(seen(conn, "birthday candle")) == {library.cid["cake.jpg"]}
    assert set(seen(conn, "birthdays")) == {library.cid["cake.jpg"]}
    assert seen(conn, "the a of") == {}
    us.forget(conn)
    assert seen(conn, "picnic") == {} and conn.execute("SELECT COUNT(*) FROM media_tags").fetchone()[0] == 0


# --- the API ---------------------------------------------------------------------------------

@pytest.fixture
def server(tmp_path, resolver):
    lib = tmp_path / "lib"
    write(lib / "lake.mp4", b"lake")
    write(lib / "party.mp4", b"party")
    write(lib / "street.mp4", b"street")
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
        us.save(c, cid["party.mp4"], [us.Described("Children blow out candles on a cake.", ["birthday", "cake", "lake"])], "m")
    srv.start()
    srv.cid = cid
    yield srv
    srv.stop()


def test_api_search_finds_what_is_seen(server):
    from test_app import call

    data = call(server, "GET", "/api/media?q=picnic+on+the+grass")[1]
    assert data["mode"] == "ranked" and data["total"] == 1
    hit = data["items"][0]
    assert "c1:" + hit["id"] == server.cid["lake.mp4"]
    assert "seen" in hit["why"] and hit["seen"] == "A family has a picnic on the grass." and hit["at"] == 20

    detail = call(server, "GET", f"/api/media/{hit['id']}")[1]
    assert detail["understood"]["summary"] == "A boat trip and a picnic."
    assert [p["t0"] for p in detail["understood"]["parts"]] == [0, 20]
    assert detail["understood"]["tags"] == ["boat", "lake", "picnic"]

    # Tags: in the facets (used by at least two), and as a filter.
    tags = {t["key"]: t["count"] for t in call(server, "GET", "/api/facets")[1]["tags"]}
    assert tags == {"lake": 2}
    assert call(server, "GET", "/api/media?tag=lake")[1]["total"] == 2
    assert call(server, "GET", "/api/media?tag=birthday")[1]["total"] == 1
    assert call(server, "GET", "/api/media?tag=nothing")[1]["total"] == 0
    # The plain word search finds the description too.
    assert call(server, "GET", "/api/media?q=candles")[1]["total"] == 1


def test_api_understand_settings(server, monkeypatch):
    from test_app import call

    monkeypatch.setattr(us, "gpu_available", lambda: False)
    started = []
    monkeypatch.setattr(server.understand_downloader, "start", lambda *specs: started.append([s.id for s in specs]) or True)
    monkeypatch.setattr(server.understand_downloader, "is_running", lambda: False)
    st = call(server, "GET", "/api/state")[1]["understand"]
    assert not st["enabled"] and not st["ready"] and st["described"] == 2 and st["tags"] == 5
    assert st["model"] == ai_vlm.QWEN35_2B.id and st["bytes"] == ai_vlm.QWEN35_2B.download_bytes
    assert {m["id"] for m in st["models"]} == set(ai_vlm.MODELS)

    assert call(server, "POST", "/api/understand/enable", {"on": True})[1]["status"] == "downloading"
    assert started == [[ai_vlm.QWEN35_2B.id]]
    assert call(server, "POST", "/api/understand/model", {"model": "nope"})[0] == 400
    assert call(server, "POST", "/api/understand/model", {"model": ai_vlm.QWEN3_VL_2B.id})[1]["status"] == "downloading"
    assert started[-1] == [ai_vlm.QWEN3_VL_2B.id]
    assert call(server, "POST", "/api/understand/photos", {"on": False})[1]["ok"]
    st = call(server, "GET", "/api/state")[1]["understand"]
    assert st["enabled"] and not st["photos"] and st["model"] == ai_vlm.QWEN3_VL_2B.id

    # Another language: everything is described again.
    assert call(server, "POST", "/api/understand/language", {"language": "fr"})[0] == 400
    assert call(server, "POST", "/api/understand/language", {"language": "de"})[1]["status"] == "downloading"
    st = call(server, "GET", "/api/state")[1]["understand"]
    assert st["language"] == "de" and st["languages"]["de"] == "Deutsch" and st["done"] == 0
    assert call(server, "POST", "/api/understand/language", {"language": "de"})[1]["status"] == "same"

    call(server, "POST", "/api/understand/cancel", {})
    assert not call(server, "GET", "/api/state")[1]["understand"]["enabled"]
    call(server, "POST", "/api/understand/forget", {})
    st = call(server, "GET", "/api/state")[1]["understand"]
    assert st["described"] == 0 and st["tags"] == 0
    assert call(server, "GET", "/api/media?q=picnic")[1]["total"] == 0


# --- the real model --------------------------------------------------------------------------

def _model_ready(spec) -> bool:
    folder = os.environ.get("IMAGESORTER_MODELS")
    return bool(folder) and ai_models.is_ready(folder, spec)


@pytest.mark.real_model
@pytest.mark.skipif(not HAS_FFMPEG, reason="needs ffmpeg")
@pytest.mark.parametrize("spec", [
    pytest.param(s, id=s.id, marks=pytest.mark.skipif(not _model_ready(s), reason=f"set IMAGESORTER_MODELS to a folder with {s.id}"))
    for s in ai_vlm.MODELS.values()])
def test_real_model_describes_a_picture(tmp_path, spec):
    # Bars of colour (FFmpeg's test picture): safe to make anywhere, and easy to describe.
    path = tmp_path / "bars.png"
    ffmpeg("-f", "lavfi", "-i", "smptebars=size=640x360", "-frames:v", "1", str(path))
    folder = ai_models.model_dir(Path(os.environ["IMAGESORTER_MODELS"]), spec)
    m = ai_vlm.Vlm(spec, folder, gpu=False)
    with Image.open(path) as img:
        d = us.describe_photo(m, img.convert("RGB"))
    words = (d.text + " " + " ".join(d.tags)).lower()
    assert any(w in words for w in ("bar", "stripe", "color", "colour", "test pattern")), d


# --- what is said ---------------------------------------------------------------------------

def test_what_is_said_goes_into_the_description(conn, library):
    lake = library.cid["lake.mp4"]
    with transaction(conn):
        conn.executemany("INSERT INTO speech(content_id, t0, t1, text, lang) VALUES (?,?,?,?,'en')", [
            (lake, 3, 5, "Look, a duck on the water!"),
            (lake, 25, 28, "Who wants a sandwich?"),
            (lake, 30, 31, "Me!"),
        ])
    set_setting(conn, "understand_photos", "no")
    jobs.run_stage(conn, library.stage)
    prompts = {p.split("part ")[1][:1]: p for n, p in library.calls if "part " in p}
    assert '"Look, a duck on the water!"' in prompts["1"] and "sandwich" not in prompts["1"]
    assert '"Who wants a sandwich? Me!"' in prompts["2"]
    dog = next(p for n, p in library.calls if "a video" in p and "part" not in p)
    assert "said" not in dog                                  # no speech, no mention
    models = dict(conn.execute("SELECT content_id, MIN(model) FROM descriptions GROUP BY content_id").fetchall())
    assert models[lake].endswith(us.SAID_MARK) and not models[library.cid["dog.mp4"]].endswith(us.SAID_MARK)


def test_said_is_cut_to_the_part_and_its_length():
    lines = [{"t0": 0, "t1": 2, "text": "before"}, {"t0": 9, "t1": 11, "text": "edge"},
             {"t0": 12, "t1": 14, "text": "word " * 200}]
    assert us.said_in(lines, us.Part(10, 20)).startswith("edge word word")
    assert len(us.said_in(lines, us.Part(10, 20))) <= us.SAID_MAX_CHARS + 2
    assert us.said_in(lines, us.Part(20, 30)) == ""


def test_a_video_is_described_again_once_its_speech_is_known(conn, library):
    from imagesorter.stages import speech

    set_setting(conn, "understand_photos", "no")
    jobs.run_stage(conn, library.stage)
    lake, dog = library.cid["lake.mp4"], library.cid["dog.mp4"]
    state = lambda cid: conn.execute(  # noqa: E731
        "SELECT status FROM stage_state WHERE stage='understand' AND content_id=?", (cid,)).fetchone()[0]
    assert state(lake) == "done"
    lines = [type("L", (), {"start": 1.0, "end": 3.0, "text": "Happy birthday to you, Anna!"})()]
    speech._save(conn, lake, True, lines, 2.0, "en", "whisper")
    speech._save(conn, dog, True, [type("L", (), {"start": 1.0, "end": 2.0, "text": "Hm."})()], 1.0, "en", "whisper")
    assert state(lake) == "pending" and state(dog) == "done"     # one word is not worth it
    jobs.run_stage(conn, library.stage)
    assert state(lake) == "done"
    # Described with it now: not again.
    speech._save(conn, lake, True, lines, 2.0, "en", "whisper")
    assert state(lake) == "done"


def test_descriptions_in_german(conn, library):
    set_setting(conn, "understand_photos", "no")
    set_setting(conn, "understand_lang", "de")
    jobs.run_stage(conn, library.stage)
    assert library.systems and all("Deutsch" in s for s in library.systems)
    assert all("Antworte nur mit JSON" in p for _, p in library.calls)
    assert us.language(conn) == "de"
    set_setting(conn, "understand_lang", "xx")
    assert us.language(conn) == "en" and us.system_prompt("en") == us.SYSTEM


def test_german_tags_and_summaries_are_cleaned():
    assert ai_vlm.clean_tags(["Strand", "Personen", "Draußen", "Geburtstag", "blau"]) == ["strand", "geburtstag"]
    assert ai_vlm.clean_tags(["tätigkeiten", "essen", "tiere", "iss"]) == ["iss"]
    assert ai_vlm.clean_tags(["Essen", "Teller"]) == ["essen", "teller"]
    assert ai_vlm.clean_tags(["Skateboard", "Holzbrett", "grün-grün", "grün-gr", "cake stand", "cake"]) == \
        ["skateboard", "holzbrett", "cake stand", "cake"]
    # German keeps "Das Video zeigt …": without it the case of the rest would be wrong.
    assert ai_vlm.clean_summary("Das Video zeigt einen Hund im Schnee.") == "Das Video zeigt einen Hund im Schnee."
