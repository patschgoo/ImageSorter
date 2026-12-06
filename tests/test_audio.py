"""Speech and sounds: what is said and heard in videos.

Most tests need no model: the sound features, how speech is cut into windows,
matching search words against transcript lines, and the API with lines put in
by hand. The real models (Whisper small, Silero VAD, CLAP) run in the tests
marked real_model on two short read-aloud clips (tests/data/audio, see
SOURCES.txt, and the app's own sample_speech.ogg) and generated beeps; they are skipped unless the models are
downloaded (IMAGESORTER_MODELS).
"""

from __future__ import annotations

import dataclasses
import os
import wave
from pathlib import Path

import imageio_ffmpeg
import numpy as np
import pytest

from imagesorter import audio, audiosearch, jobs
from imagesorter.ai import models as ai_models
from imagesorter.ai import sounds as ai_sounds
from imagesorter.ai import speech as ai_speech
from imagesorter.db import set_setting, transaction
from imagesorter.jobs import StepOff
from imagesorter.scanner import add_root, scan_all
from imagesorter.server import AppServer
from imagesorter.stages import sounds as sounds_stage
from imagesorter.stages import speech as speech_stage

from conftest import HAS_FFMPEG, ffmpeg

DATA = Path(__file__).parent / "data" / "audio"
# The FFmpeg the app ships (imageio-ffmpeg), not a package manager's wrapper around one.
FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
SAMPLE_SPEECH = Path(speech_stage.__file__).parent.parent / "data" / "sample_speech.ogg"   # shipped for the self-check
needs_ffmpeg = pytest.mark.skipif(not HAS_FFMPEG, reason="needs ffmpeg")


def write_wav(path: Path, samples: np.ndarray, rate: int) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes())
    return path


def video_with_sound(path: Path, wav: Path | None, seconds: float = 4) -> Path:
    """A grey video with the given sound (or none)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    picture = ["-f", "lavfi", "-i", f"color=c=gray:s=64x64:d={seconds}:r=5"]
    sound = ["-i", str(wav), "-c:a", "aac"] if wav else []
    # A fixed length; the picture is as long as asked.
    ffmpeg(*picture, *sound, "-t", str(seconds), "-c:v", "mpeg4", str(path))
    return path


def beeps(seconds: float, rate: int) -> np.ndarray:
    t = np.arange(int(seconds * rate)) / rate
    return (0.3 * np.sin(2 * np.pi * 1000 * t) * ((t % 1.0) < 0.3)).astype(np.float32)


# --- sound features ---------------------------------------------------------------------

def test_mel_filters_cover_the_range_in_order():
    f = ai_speech.mel_filters(16000, 400, 80)
    assert f.shape == (80, 201) and (f >= 0).all() and (f.sum(axis=1) > 0).all()
    peaks = f.argmax(axis=1)
    assert (np.diff(peaks) >= 0).all() and peaks[-1] > 190   # low to high, up to 8 kHz


def test_log_mel_is_whispers_input():
    t = np.arange(16000 * 3) / 16000
    m = ai_speech.log_mel(0.5 * np.sin(2 * np.pi * 440 * t).astype(np.float32))
    assert m.shape == (80, 3000) and m.dtype == np.float32
    # Whisper's scaling: at most 8 (log10) below the loudest, then (x + 4) / 4.
    assert m.max() - m.min() <= 2.0 + 1e-6
    # The tone is in the first 3 seconds; the rest of the 30 is padding.
    assert m[:, :290].mean() > m[:, 400:].mean()
    assert m[:, 10:290].mean(axis=1).argmax() in range(10, 25)   # 440 Hz is a low band


def test_clap_features_and_clips():
    assert ai_sounds.features(np.zeros(100, np.float32)).shape == (1, 1001, 64)
    a = np.ones(ai_sounds.RATE * 25, np.float32)
    pieces = ai_sounds.clips(a)
    assert [t for t, _ in pieces] == [0.0, 10.0, 20.0] and len(pieces[-1][1]) == ai_sounds.RATE * 5
    # A last bit under half a second does not get a clip of its own.
    assert len(ai_sounds.clips(np.ones(ai_sounds.RATE * 10 + 100, np.float32))) == 1


def test_speech_is_packed_into_windows():
    assert ai_speech.windows([]) == []
    # Stretches close together share a window, a long pause starts a new one.
    assert ai_speech.windows([(1, 5), (6, 10), (40, 45)]) == [(1, 10), (40, 45)]
    # A window holds at most 30 seconds; a longer stretch is cut.
    assert ai_speech.windows([(0, 20), (21, 35)]) == [(0, 20), (21, 35)]
    assert ai_speech.windows([(0, 70)]) == [(0, 30), (30, 60), (60, 70)]


def test_unsure_or_looping_lines_are_dropped():
    line = ai_speech.Line
    good = ai_speech.Result("en", 0.1, [line(0, 2, "Hello there, how are you?", -0.3)])
    assert ai_speech.keep(good) == good.lines
    # Silence Whisper filled in: it says there is no speech and is unsure of the words.
    assert ai_speech.keep(ai_speech.Result("en", 0.9, [line(0, 2, "Thank you.", -1.5)])) == []
    loop = "I'm going to go. " * 20
    assert ai_speech.compression_ratio(loop) > ai_speech.TOO_REPETITIVE
    kept = ai_speech.keep(ai_speech.Result("en", 0.1, [line(0, 2, loop, -0.2), line(2, 4, "Fine.", -0.2)]))
    assert [k.text for k in kept] == ["Fine."]


@needs_ffmpeg
def test_reading_sound_from_videos(tmp_path):
    rate, made_at = 16000, 48000   # FFmpeg 9.1 on Windows hung encoding 16 kHz sound into the video
    wav = write_wav(tmp_path / "s.wav", np.concatenate([np.zeros(made_at, np.float32), beeps(3, made_at)]), made_at)
    with_sound = video_with_sound(tmp_path / "with.mp4", wav)
    silent = video_with_sound(tmp_path / "without.mp4", None)
    a = audio.read(str(with_sound), FFMPEG, rate)
    assert abs(len(a) / rate - 4) < 0.2 and a.dtype == np.float32
    assert audio.loudness_db(a[: rate // 2]) < audio.SILENT_DB < audio.loudness_db(a[rate:])
    pieces = list(audio.blocks(str(with_sound), FFMPEG, rate, 1.5))
    assert [len(p) for p in pieces[:2]] == [int(1.5 * rate)] * 2 and abs(sum(map(len, pieces)) - len(a)) < rate // 10
    with pytest.raises(audio.NoAudio):
        audio.read(str(silent), FFMPEG, rate)
    with pytest.raises(audio.NoAudio):
        list(audio.blocks(str(silent), FFMPEG, rate, 10))


# --- searching what is said -----------------------------------------------------------------

def _lines(conn, cid, lines):
    with transaction(conn):
        conn.executemany("INSERT INTO speech(content_id, t0, t1, text, lang) VALUES (?,?,?,?,?)",
                         [(cid, t0, t0 + 3, text, "en") for t0, text in lines])


def test_said_finds_the_line_and_the_second(conn):
    _lines(conn, "a", [(1.0, "Hello everyone and welcome."), (5.5, "Let's sing happy birthday to Anna!"),
                       (9.0, "Blow out the candles.")])
    _lines(conn, "b", [(3.0, "Happy holidays, everybody."), (5.0, "Where are the presents?"),
                       (7.0, "Is it your birthday today?")])
    _lines(conn, "c", [(2.0, "Die Bäckerei hat schon zu."), (4.0, "Wir fahren mit dem")])
    _lines(conn, "c", [(6.0, "Zug nach Hamburg.")])

    found = audiosearch.said(conn, "happy birthday")
    assert set(found) == {"a"}                    # b has both words, but lines apart
    assert found["a"].at == 5.5 and found["a"].strength == 1.2 and "Anna" in found["a"].text
    # Accents do not matter, and a word may be the start of a longer one.
    assert set(audiosearch.said(conn, "backerei")) == {"c"}
    assert set(audiosearch.said(conn, "Bäcker")) == {"c"}
    # A sentence Whisper split into two lines is still found, at its start.
    zug = audiosearch.said(conn, "mit dem Zug nach Hamburg")
    assert zug["c"].at == 4.0
    # Longer searches need most of their words, not all.
    assert set(audiosearch.said(conn, "blow out all the candles")) == {"a"}
    assert audiosearch.said(conn, "candles cake presents balloons") == {}
    # Only what the filters allow.
    assert audiosearch.said(conn, "happy birthday", allowed={"b"}) == {}
    assert audiosearch.said(conn, "  ") == {}


def test_only_searches_that_name_a_sound_are_compared_with_sounds():
    for q in ("dog barking", "Dogs", "rain on the roof", "applause", "sirens", "dripping", "kids playing", "music"):
        assert audiosearch.sounds_like(q), q
    # Names and things that make no sound: CLAP would read them as "someone speaking".
    for q in ("Anna", "Owen", "Bella", "Hamburg", "receipt", "sunset", "Rechnung", "Anna am Strand", ""):
        assert not audiosearch.sounds_like(q), q


class FakeClap:
    """Text vectors from a table, so the reference check can be tested exactly."""

    def __init__(self, table: dict[str, np.ndarray]):
        self.table = table

    def embed_texts(self, texts):
        out = []
        for t in texts:
            key = t.removeprefix("the sound of ")
            out.append(self.table.get(key, np.eye(8, dtype=np.float32)[7]))
        return np.stack(out)


def test_a_clip_must_fit_the_search_better_than_other_everyday_sounds(monkeypatch):
    e = np.eye(8, dtype=np.float32)
    monkeypatch.setattr(audiosearch, "REFERENCE_SOUNDS", ("a dog", "music", "rain"))
    clap = FakeClap({"a dog": e[0], "music": e[1], "rain": e[2]})
    check = audiosearch.SoundCheck()
    barking = (e[0] + 0.1 * e[3]) / np.linalg.norm(e[0] + 0.1 * e[3])   # close to "a dog": means the same
    hum = e[4]                                                           # unlike anything listed
    clips = np.stack([
        e[0],                                         # a dog
        (0.6 * e[4] + 0.8 * e[1]),                    # mostly music, a little hum
        (0.8 * e[4] + 0.6 * e[1]),                    # mostly hum
        (0.25 * e[4] + np.sqrt(1 - 0.0625) * e[6]),   # faint hum: below HEARD
    ]).astype(np.float32)
    assert check.heard(clap, barking, clips).tolist() == [True, False, False, False]
    assert check.heard(clap, hum, clips).tolist() == [False, False, True, False]


# --- the steps and the API, with lines put in by hand -------------------------------------------

def test_steps_are_off_until_turned_on_and_downloaded(conn):
    with pytest.raises(StepOff):
        speech_stage.check(conn)
    with pytest.raises(StepOff):
        sounds_stage.check(conn)
    set_setting(conn, "audio", "yes")
    with pytest.raises(StepOff, match="not downloaded"):
        speech_stage.check(conn)
    with pytest.raises(StepOff, match="not downloaded"):
        sounds_stage.check(conn)


def test_speech_model_choice(conn, monkeypatch):
    monkeypatch.setattr(speech_stage, "gpu_available", lambda: False)
    assert speech_stage.speech_model(conn) is ai_speech.TURBO
    monkeypatch.setattr(speech_stage, "gpu_available", lambda: True)
    assert speech_stage.speech_model(conn) is ai_speech.TURBO_GPU
    set_setting(conn, "search_gpu", "no")
    assert speech_stage.speech_model(conn) is ai_speech.TURBO
    set_setting(conn, "speech_model", ai_speech.SMALL.id)
    assert speech_stage.speech_model(conn) is ai_speech.SMALL


def test_a_long_item_stops_when_indexing_is_paused(conn, tmp_path, resolver):
    lib = tmp_path / "lib"
    for n in ("a.mp4", "b.mp4"):
        (lib / n).parent.mkdir(parents=True, exist_ok=True)
        (lib / n).write_bytes(n.encode())
    resolver.plug("vol", lib)
    add_root(conn, resolver, str(lib))
    scan_all(conn, resolver)
    stopping = {"now": False}

    def run(c, items):
        for _ in range(3):
            jobs.check_stop()
            stopping["now"] = True    # pause is pressed while the first item is being worked on
        return {i.content_id: None for i in items}

    stage = jobs.Stage(name="slow", version=1, run=run, requires=(), kinds=("video",), batch_size=1)
    jobs.set_stages([stage])
    jobs.sync_versions(conn)
    with pytest.raises(jobs.Interrupted):
        jobs.run_stage(conn, stage, should_stop=lambda: stopping["now"])
    # Nothing failed: the item is handed back and done next time.
    rows = conn.execute("SELECT status, attempts FROM stage_state WHERE stage='slow'").fetchall()
    assert sorted(r[0] for r in rows) == ["pending", "pending"]
    jobs.check_stop()   # outside a run, never stops
    stopping["now"] = False
    assert jobs.run_stage(conn, stage).done == 2


@pytest.fixture
def server(tmp_path, resolver):
    from conftest import write

    lib = tmp_path / "lib"
    write(lib / "party.mp4", b"party")
    write(lib / "beach.mp4", b"beach")
    jobs.set_stages([])
    srv = AppServer(tmp_path / "data", resolver_factory=lambda: resolver)
    resolver.plug("vol", lib)
    with srv.db() as c:
        add_root(c, resolver, str(lib))
        scan_all(c, resolver)
        cid = {r[1]: r[0] for r in c.execute("SELECT content_id, name FROM files")}
        _lines(c, cid["party.mp4"], [(2.0, "Okay everyone, ready?"), (12.5, "Happy birthday, dear Anna!")])
        with transaction(c):
            c.execute("INSERT INTO media_audio(content_id, has_audio, speech_s, lang, speech_model) VALUES (?,1,8.5,'en','x')",
                      (cid["party.mp4"],))
    srv.start()
    srv.cid = cid
    yield srv
    srv.stop()


def test_api_search_finds_what_is_said(server):
    from test_app import call

    data = call(server, "GET", "/api/media?q=happy+birthday")[1]
    assert data["mode"] == "ranked" and data["total"] == 1
    hit = data["items"][0]
    assert "c1:" + hit["id"] == server.cid["party.mp4"]
    assert hit["at"] == 12.5 and hit["said"] == "Happy birthday, dear Anna!" and "said" in hit["why"]

    detail = call(server, "GET", f"/api/media/{hit['id']}")[1]
    assert [ln["text"] for ln in detail["speech"]] == ["Okay everyone, ready?", "Happy birthday, dear Anna!"]
    assert detail["audio"] == {"has_audio": True, "speech_s": 8.5, "lang": "en"}

    # The words are also found by the plain word search ("Anna"), with smart search and
    # without: the timeline lists the video.
    assert call(server, "GET", "/api/media?q=dear+anna")[1]["total"] == 1


def test_api_audio_settings(server, monkeypatch):
    from test_app import call

    started = []
    monkeypatch.setattr(server.audio_downloader, "start", lambda *specs: started.append([s.id for s in specs]) or True)
    monkeypatch.setattr(server.audio_downloader, "is_running", lambda: False)
    st = call(server, "GET", "/api/state")[1]["audio"]
    assert not st["enabled"] and not st["ready"] and st["lines"] == 2 and st["videos_with_speech"] == 1
    assert st["bytes"] > ai_sounds.CLAP.download_bytes

    assert call(server, "POST", "/api/audio/enable", {"on": True})[1]["status"] == "downloading"
    assert started and started[0][-1] == ai_sounds.CLAP.id
    assert call(server, "GET", "/api/state")[1]["audio"]["enabled"]
    assert call(server, "POST", "/api/audio/model", {"model": "nope"})[0] == 400
    assert call(server, "POST", "/api/audio/model", {"model": ai_speech.SMALL.id})[1]["status"] == "downloading"
    assert started[-1] == [ai_speech.SMALL.id, ai_sounds.CLAP.id]
    assert call(server, "GET", "/api/state")[1]["audio"]["model"] == ai_speech.SMALL.id

    call(server, "POST", "/api/audio/cancel", {})
    assert not call(server, "GET", "/api/state")[1]["audio"]["enabled"]
    call(server, "POST", "/api/audio/forget", {})
    st = call(server, "GET", "/api/state")[1]["audio"]
    assert st["lines"] == 0 and st["videos_with_speech"] == 0
    assert call(server, "GET", "/api/media?q=happy+birthday")[1]["total"] == 0


# --- the real models ----------------------------------------------------------------------

def _models_ready() -> bool:
    folder = os.environ.get("IMAGESORTER_MODELS")
    return bool(folder) and all(ai_models.is_ready(folder, m) for m in (ai_speech.SMALL, ai_sounds.CLAP))


needs_models = pytest.mark.skipif(not _models_ready(), reason="set IMAGESORTER_MODELS to a folder with Whisper small and CLAP")


def _real_library(tmp_path, resolver, conn):
    """talk.mp4: 2 s quiet, two English sentences, quiet, then beeps from second 20.
    rede.mp4: German. still.mp4: no sound at all."""
    lib = tmp_path / "lib"
    rate = 48000
    en = audio.read(str(SAMPLE_SPEECH), FFMPEG, rate)
    talk = np.zeros(rate * 32, np.float32)
    talk[2 * rate:2 * rate + len(en)] = en
    talk[20 * rate:] = beeps(12, rate)
    video_with_sound(lib / "talk.mp4", write_wav(tmp_path / "talk.wav", talk, rate), seconds=32)
    de = audio.read(str(DATA / "de_mls.ogg"), FFMPEG, rate)
    video_with_sound(lib / "rede.mp4", write_wav(tmp_path / "rede.wav", de, rate), seconds=18)
    video_with_sound(lib / "still.mp4", None)
    resolver.plug("vol", lib)
    add_root(conn, resolver, str(lib))
    scan_all(conn, resolver)
    set_setting(conn, "audio", "yes")
    set_setting(conn, "speech_model", ai_speech.SMALL.id)
    set_setting(conn, "search_gpu", "no")
    set_setting(conn, "ffmpeg", FFMPEG)
    stages = [dataclasses.replace(s.STAGE, requires=()) for s in (speech_stage, sounds_stage)]
    jobs.set_stages(stages)
    jobs.sync_versions(conn)
    return stages


def _cid(conn, name):
    return conn.execute("SELECT content_id FROM files WHERE name=?", (name,)).fetchone()[0]


@pytest.mark.real_model
@needs_ffmpeg
@needs_models
def test_real_speech_and_sounds(tmp_path, resolver, conn):
    speech, sounds = _real_library(tmp_path, resolver, conn)
    speech_stage.check(conn)
    sounds_stage.check(conn)
    assert jobs.run_stage(conn, speech).failed == 0
    assert jobs.run_stage(conn, sounds).failed == 0

    talk = speech_stage.lines_of(conn, _cid(conn, "talk.mp4"))
    assert "apostle of the middle classes" in talk[0]["text"].lower()
    assert 1.5 <= talk[0]["t0"] <= 3.5 and "manner" in " ".join(ln["text"] for ln in talk)
    rede = speech_stage.lines_of(conn, _cid(conn, "rede.mp4"))
    assert "adelaide" in " ".join(ln["text"] for ln in rede).lower()
    langs = dict(conn.execute("SELECT f.name, a.lang FROM media_audio a JOIN files f USING (content_id)").fetchall())
    assert langs["talk.mp4"] == "en" and langs["rede.mp4"] == "de" and langs["still.mp4"] is None
    assert conn.execute("SELECT has_audio FROM media_audio WHERE content_id=?", (_cid(conn, "still.mp4"),)).fetchone()[0] == 0
    # One sound vector for every 10 seconds that are not silent.
    ts = [r[0] for r in conn.execute("SELECT t FROM sound_vectors WHERE content_id=? ORDER BY t", (_cid(conn, "talk.mp4"),))]
    assert ts == [0.0, 10.0, 20.0, 30.0]

    from imagesorter.search import Search

    search = Search(tmp_path / "data")
    hits, weak = search.find(conn, "apostle of the middle classes")
    assert not weak and hits[0].content_id == _cid(conn, "talk.mp4") and "said" in hits[0].why
    assert 1.5 <= hits[0].at <= 3.5
    hits, _ = search.find(conn, "beeping")
    assert [h.content_id for h in hits if "sound" in h.why] == [_cid(conn, "talk.mp4")]
    assert next(h for h in hits if "sound" in h.why).at in (20.0, 30.0)   # where the beeps are
    # A name is not looked for in the sounds (only in what is said).
    hits, _ = search.find(conn, "Owen")
    assert not any("sound" in h.why for h in hits)
