"""Fallbacks for everything outside ImageSorter: model sources and files added by hand, models that do
not load, the graphics card failing, failed items retried later, reading without ExifTool and the
update check without GitHub's API. No network."""

from __future__ import annotations

import hashlib
import io
import json
import threading
import time
import urllib.error

import pytest
from conftest import HAS_FFMPEG, write
from PIL import Image
from test_app import call
from test_metadata import _make_library, needs_tools

from imagesorter import indexer, jobs, updates
from imagesorter.ai import faces as ai_faces
from imagesorter.ai import models as ai_models
from imagesorter.ai import runtime
from imagesorter.ai import sounds as ai_sounds
from imagesorter.ai import speech as ai_speech
from imagesorter.ai import vlm as ai_vlm
from imagesorter.ai.models import Downloader, ModelFile, ModelSpec
from imagesorter.db import set_setting, transaction
from imagesorter.jobs import Stage
from imagesorter.scanner import add_root, scan_all
from imagesorter.server import AppServer
from imagesorter.stages import metadata

A = bytes(range(256)) * 1024
B = b"tokenizer" * 500


def tiny(id_="tiny", files=None) -> ModelSpec:
    files = files or {"vision.onnx": A, "tokenizer.json": B}
    return ModelSpec(id=id_, title=id_.title(), blurb="", repo="test/tiny", revision="abc",
                     files=tuple(ModelFile(n, f"onnx/{n}", len(d), hashlib.sha256(d).hexdigest()) for n, d in files.items()),
                     image_size=16, dim=8, logit_scale=10.0, logit_bias=-10.0)


class Resp(io.BytesIO):
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def web(serve: dict):
    """An opener serving {url: bytes}; anything else is a 404. Records every address asked for."""
    asked = []

    def opener(req, timeout=60):
        asked.append(req.full_url)
        if req.full_url not in serve:
            raise urllib.error.HTTPError(req.full_url, 404, "Not Found", {}, None)
        return Resp(serve[req.full_url])

    return opener, asked


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    monkeypatch.setattr(ai_models.time, "sleep", lambda s: None)
    ai_models.set_mirror(None)
    runtime.reset_gpu_health()
    ai_models._broken.clear()
    yield
    ai_models.set_mirror(None)
    runtime.reset_gpu_health()
    ai_models._broken.clear()


# -- where models come from ------------------------------------------------------------------------

def test_a_file_gone_from_hugging_face_comes_from_the_project_copy(tmp_path):
    spec = tiny()
    serve = {spec.url(spec.files[1]): B}                                    # the tokenizer is still there
    serve[ai_models.MIRROR_RELEASE + ai_models.mirror_name(spec.files[0])] = A   # the model only in the copy
    opener, asked = web(serve)
    Downloader(tmp_path, opener=opener).download(spec)
    assert ai_models.is_ready(tmp_path, spec)
    assert asked[0] == spec.url(spec.files[0]) and asked[1].startswith(ai_models.MIRROR_RELEASE)
    assert (ai_models.model_dir(tmp_path, spec) / "vision.onnx").read_bytes() == A


def test_the_users_mirror_is_tried_first_and_a_wrong_copy_is_not_taken(tmp_path):
    spec = tiny()
    ai_models.set_mirror("https://mirror.example/")
    serve = {spec.url(f, "https://mirror.example"): b"x" * f.size for f in spec.files}   # right size, wrong bytes
    serve.update({spec.url(f): d for f, d in zip(spec.files, (A, B))})
    opener, asked = web(serve)
    Downloader(tmp_path, opener=opener).download(spec)
    assert asked[0].startswith("https://mirror.example/test/tiny/resolve/abc/")
    assert (ai_models.model_dir(tmp_path, spec) / "vision.onnx").read_bytes() == A   # from Hugging Face


def test_no_source_at_all_says_so(tmp_path):
    spec = tiny()
    d = Downloader(tmp_path, opener=web({})[0])
    d.start(spec)
    d._thread.join(20)
    assert "answered 404" in d.snapshot()["error"] and not ai_models.is_ready(tmp_path, spec)


def test_mirror_addresses_are_checked():
    assert ai_models.check_mirror(" https://hf-mirror.com/ ") == "https://hf-mirror.com"
    assert ai_models.check_mirror("") == ""
    for bad in ("ftp://x", "javascript:alert(1)", "https://a b", "hf-mirror.com"):
        with pytest.raises(ValueError):
            ai_models.check_mirror(bad)


def test_model_files_downloaded_by_hand(tmp_path):
    spec = tiny()
    folder = tmp_path / "Downloads"
    write(folder / "x" / "vision_model_fp16 (1).onnx", A)             # any name, in a sub-folder
    write(folder / "tokenizer.json", b"y" * len(B))                    # right size, wrong bytes: not taken
    data = tmp_path / "data"
    r = ai_models.import_folder(data, spec, folder)
    assert not r["ready"] and r["found"] == ["vision.onnx"] and r["added"] == 1
    assert [m["name"] for m in r["missing"]] == ["tokenizer.json"]
    assert r["missing"][0]["urls"][0] == spec.url(spec.files[1])         # where to get it
    write(folder / "tokenizer.json", B)
    r = ai_models.import_folder(data, spec, folder)
    assert r["ready"] and ai_models.is_ready(data, spec)
    with pytest.raises(FileNotFoundError):
        ai_models.import_folder(data, spec, tmp_path / "nope")


def test_every_model_has_one_name_in_the_project_copy():
    names = [ai_models.mirror_name(f) for s in ai_models.all_specs().values() for f in s.files]
    by_name = {}
    for s in ai_models.all_specs().values():
        for f in s.files:
            assert by_name.setdefault(ai_models.mirror_name(f), f.sha256) == f.sha256
    assert len(names) > 10


# -- models that do not load ----------------------------------------------------------------------

def test_a_damaged_model_is_noted_and_offered_again(tmp_path, monkeypatch):
    monkeypatch.setenv("IMAGESORTER_MODELS", str(tmp_path / "models"))
    spec = ai_models.STANDARD
    folder = ai_models.model_dir(tmp_path, spec)
    for f in spec.files:
        write(folder / f.name, b"not a model")
    (folder / "ready.json").write_text("{}")
    with pytest.raises(ai_models.ModelLoadError, match="Standard model could not be loaded.*damaged"):
        runtime.cpu_session(folder / "vision.onnx")
    assert ai_models.broken(spec.id)
    assert not (folder / "ready.json").exists()          # Settings offers the download again
    ai_models.remove(tmp_path, spec)
    assert not ai_models.broken(spec.id)


def test_a_model_that_does_not_load_gives_way_to_a_smaller_one(tmp_path, monkeypatch):
    monkeypatch.setenv("IMAGESORTER_MODELS", str(tmp_path / "models"))
    small = ai_models.STANDARD
    folder = ai_models.model_dir(tmp_path, small)
    for f in small.files:
        write(folder / f.name, b"0")
    monkeypatch.setattr(ai_models, "is_ready", lambda d, s: s.id == small.id)
    assert ai_models.usable(tmp_path, ai_models.BEST, (small,)) is ai_models.BEST
    ai_models.mark_broken(ai_models.BEST.id, "InvalidGraph")
    assert ai_models.usable(tmp_path, ai_models.BEST, (small,)) is small
    ai_models.mark_broken(small.id, "also broken")
    assert ai_models.usable(tmp_path, ai_models.BEST, (small,)) is ai_models.BEST
    assert "could not be loaded (InvalidGraph)" in ai_models.broken_note(ai_models.BEST)


def test_a_step_whose_model_does_not_load_hands_its_files_back(tmp_path, resolver, conn):
    def run(conn, items):
        raise ai_models.ModelLoadError("The Tiny model could not be loaded")

    s = Stage("look", 1, run, lane="gpu")
    jobs.set_stages([s])
    drive = tmp_path / "e"
    write(drive / "a.jpg", "a")
    resolver.plug("e", drive)
    add_root(conn, resolver, str(drive))
    scan_all(conn, resolver)
    with pytest.raises(jobs.StepOff):
        jobs.run_stage(conn, s)
    row = conn.execute("SELECT status, attempts FROM stage_state WHERE stage='look'").fetchone()
    assert (row["status"], row["attempts"]) == ("pending", 0)       # not counted as a failed try


# -- the graphics card ----------------------------------------------------------------------------

def test_gpu_errors_are_recognised():
    assert runtime.is_gpu_error("onnxruntime ... DmlExecutionProvider ... 887A0005 device removed")
    assert runtime.is_gpu_error("D3D12 error: out of video memory")
    assert not runtime.is_gpu_error("ValueError: cannot identify image file")
    assert not runtime.is_gpu_error(None)


def test_a_broken_card_means_the_processor_until_the_next_try(monkeypatch):
    t = [1000.0]
    monkeypatch.setattr(runtime.time, "time", lambda: t[0])
    assert not runtime.on_cpu_fallback() and not runtime.compute_status()["fallback"]
    runtime.gpu_failed("887A0005: device removed")
    st = runtime.compute_status()
    assert st["fallback"] and "887A0005" in st["reason"] and st["retry_at"] == 1000 + runtime.GPU_RETRY_FIRST_S
    assert runtime.gpu_down() and not runtime.gpu_retry_due()
    t[0] += runtime.GPU_RETRY_FIRST_S
    assert runtime.gpu_retry_due() and not runtime.gpu_down()
    runtime.gpu_failed("again")                                          # failed again: waits twice as long
    assert runtime.compute_status()["retry_at"] == t[0] + 2 * runtime.GPU_RETRY_FIRST_S
    runtime._gpu_ok()
    assert not runtime.on_cpu_fallback()


def test_a_card_failing_during_a_step_redoes_the_batch_on_the_processor(tmp_path, resolver, conn, monkeypatch):
    released = []
    monkeypatch.setattr(indexer, "release_models", lambda: released.append(1))
    calls = []

    def run(conn, items):
        calls.append(runtime.on_cpu_fallback())
        if not runtime.on_cpu_fallback():
            return {i.content_id: "RuntimeException: DmlExecutionProvider 887A0005" for i in items}
        return {i.content_id: None for i in items}

    s = Stage("look", 1, run, lane="gpu")
    jobs.set_stages([s])
    drive = tmp_path / "e"
    for n in range(3):
        write(drive / f"{n}.jpg", str(n))
    resolver.plug("e", drive)
    add_root(conn, resolver, str(drive))
    scan_all(conn, resolver)
    rs = jobs.run_stage(conn, s, gpu_trouble=indexer.Indexer._gpu_trouble)
    assert calls == [False, True] and rs.done == 3 and rs.failed == 0
    assert released == [1] and runtime.compute_status()["fallback"]
    assert {r[0] for r in conn.execute("SELECT attempts FROM stage_state WHERE stage='look'")} == {1}


def test_ordinary_errors_are_not_taken_for_a_broken_card():
    assert not indexer.Indexer._gpu_trouble("ValueError: cannot identify image file")
    assert not runtime.on_cpu_fallback()


# -- failed items get another round ----------------------------------------------------------------

def test_failed_items_are_tried_again_a_week_later(tmp_path, resolver, conn, monkeypatch):
    monkeypatch.setattr(jobs, "RETRY_DELAY", 0)
    s = Stage("bad", 1, lambda c, items: {i.content_id: "broken" for i in items})
    jobs.set_stages([s])
    drive = tmp_path / "e"
    write(drive / "a.jpg", "a")
    resolver.plug("e", drive)
    add_root(conn, resolver, str(drive))
    scan_all(conn, resolver)
    for _ in range(jobs.MAX_ATTEMPTS):
        jobs.run_stage(conn, s)
    assert conn.execute("SELECT status FROM stage_state").fetchone()[0] == "failed"
    assert jobs.retry_stale_failed(conn) == 0                           # not yet
    conn.execute("UPDATE stage_state SET updated_at=updated_at-?", (jobs.FAILED_RETRY_AFTER + 1,))
    assert jobs.retry_stale_failed(conn) == 1
    row = conn.execute("SELECT status, attempts, error FROM stage_state").fetchone()
    assert (row["status"], row["attempts"], row["error"]) == ("pending", 0, "broken")   # the last error stays visible


# -- without ExifTool ---------------------------------------------------------------------------------

def test_video_tags_from_ffmpeg():
    text = """Input #0, mov,mp4,m4a,3gp,3g2,mj2, from 'VID.mp4':
  Metadata:
    creation_time   : 2024-02-03T10:00:00.000000Z
    com.apple.quicktime.creationdate: 2024-02-03T11:00:00+0100
    com.apple.quicktime.location.ISO6709: +48.1374+011.5755+519.000/
    com.apple.quicktime.make: Apple
  Duration: 00:00:02.50, start: 0.000000, bitrate: 1234 kb/s
  Stream #0:0[0x1](und): Video: hevc (Main) (hvc1 / 0x31637668), yuv420p, 1920x1080, 30 fps
    Side data:
      displaymatrix: rotation of -90.00 degrees"""
    tags = metadata.parse_ffmpeg_info(text)
    v = metadata.extract(tags, ["DCIM/VID.mp4"], None, "video")
    assert v["time_source"] == "quicktime" and v["taken_local"] == "2024-02-03T11:00:00" and v["tz_offset_min"] == 60
    assert (v["gps_lat"], v["gps_lon"]) == (48.1374, 11.5755)
    assert v["duration_s"] == 2.5 and (v["width"], v["height"]) == (1080, 1920) and v["make"] == "Apple"
    assert json.loads(v["exif_json"])[metadata.BASIC] == "basic"


def test_photo_tags_from_pillow(tmp_path):
    img = Image.new("RGB", (40, 30))
    exif = Image.Exif()
    exif[271], exif[272], exif[274] = "Google", "Pixel 8", 6
    ifd = exif.get_ifd(0x8769)
    ifd[36867], ifd[36881] = "2023:07:14 18:22:05", "+02:00"
    gps = exif.get_ifd(0x8825)
    gps[1], gps[2], gps[3], gps[4] = "S", (33.0, 52.0, 4.0), "E", (151.0, 12.0, 36.0)
    path = tmp_path / "p.jpg"
    img.save(path, exif=exif)
    v = metadata.extract(metadata.read_basic(str(path), "photo", None), ["DCIM/p.jpg"], None, "photo")
    assert v["time_source"] == "exif" and v["taken_local"] == "2023-07-14T18:22:05" and v["tz_offset_min"] == 120
    assert v["gps_lat"] == pytest.approx(-33.8678, abs=1e-4) and v["gps_lon"] == pytest.approx(151.21, abs=1e-4)
    assert (v["make"], v["model"]) == ("Google", "Pixel 8") and (v["width"], v["height"]) == (30, 40)
    assert metadata.read_basic(str(tmp_path / "gone.jpg"), "photo", None) == {metadata.BASIC: "basic"}


@needs_tools
def test_reading_without_exiftool_then_again_with_it(tmp_path, resolver, conn, monkeypatch):
    drive = tmp_path / "phone"
    photo, received, clip, _odd = _make_library(drive)
    resolver.plug("vol-phone", drive)
    add_root(conn, resolver, str(drive))
    scan_all(conn, resolver)
    real = metadata.tools.find_exiftool
    monkeypatch.setattr(metadata.tools, "find_exiftool", lambda configured=None: None)
    metadata.check(conn)                                                # never off
    assert jobs.run_stage(conn, metadata.STAGE).done == 4

    def media(name):
        return conn.execute("SELECT m.* FROM media m JOIN files f USING (content_id) WHERE f.name=?", (name,)).fetchone()

    p = media(photo.name)
    assert p["time_source"] == "exif" and p["taken_local"] == "2023-07-14T18:22:05" and p["tz_offset_min"] == 120
    assert (p["gps_lat"], p["gps_lon"]) == (48.8584, 2.2945) and p["make"] == "Google"
    v = media(clip.name)
    assert v["taken_utc"] == "2024-02-03T10:00:00Z" and v["duration_s"] == pytest.approx(2.0, abs=0.2)
    assert media(received.name)["taken_local"] == "2024-05-01T15:16:17"
    assert metadata.requeue_basic(conn) == 0                            # still no ExifTool
    monkeypatch.setattr(metadata.tools, "find_exiftool", real)
    assert metadata.requeue_basic(conn) == 4
    assert jobs.run_stage(conn, metadata.STAGE).done == 4
    assert metadata.BASIC not in (media(photo.name)["exif_json"] or "")
    assert metadata.requeue_basic(conn) == 0


# -- the update check -------------------------------------------------------------------------------

class Page(Resp):
    def __init__(self, url):
        super().__init__(b"")
        self.url = url

    def geturl(self):
        return self.url


def test_update_check_without_the_api_uses_the_release_page():
    asked = []

    def opener(req, timeout):
        asked.append((req.get_method(), req.full_url))
        if req.full_url == updates.LATEST:
            raise urllib.error.HTTPError(req.full_url, 403, "rate limited", {}, None)
        return Page(updates.RELEASES_PAGE + "/tag/v99.1.0")

    u = updates.check(opener=opener)
    assert asked[1] == ("HEAD", updates.RELEASES_PAGE + "/latest")
    assert u["newer"] and u["latest"] == "99.1.0" and u["via"] == "page"
    s = u["setup"]
    assert s["url"] == updates.DOWNLOADS + "v99.1.0/ImageSorter-99.1.0-setup.exe"
    assert s["sums_url"].endswith("v99.1.0/ImageSorter-99.1.0-SHA256SUMS.txt") and s["sig_url"].endswith(".sig")


def test_update_check_page_elsewhere_is_not_trusted():
    def opener(req, timeout):
        if req.full_url == updates.LATEST:
            raise urllib.error.URLError("api blocked")
        return Page("https://evil.example/releases/tag/v99.0.0")

    with pytest.raises(updates.UpdateError, match="Could not reach GitHub"):
        updates.check(opener=opener)


@pytest.mark.skipif(not HAS_FFMPEG, reason="needs ffmpeg")
def test_basic_reading_of_a_real_video(tmp_path):
    from conftest import ffmpeg

    clip = tmp_path / "c.mp4"
    ffmpeg("-f", "lavfi", "-i", "testsrc=size=64x48:rate=10", "-t", "1", "-c:v", "mpeg4",
           "-metadata", "creation_time=2022-01-02T03:04:05Z", str(clip))
    tags = metadata.read_basic(str(clip), "video", "ffmpeg")
    assert tags["QuickTime:CreateDate"] == "2022:01:02 03:04:05" and (tags["QuickTime:ImageWidth"], tags["QuickTime:ImageHeight"]) == (64, 48)


def test_a_source_that_hangs_is_left_after_one_try(tmp_path):
    spec = tiny(files={"a.onnx": A, "b.onnx": B, "c.json": b"c"})
    serve = {ai_models.MIRROR_RELEASE + ai_models.mirror_name(f): d for f, d in zip(spec.files, (A, B, b"c"))}
    good, asked = web(serve)
    hung = []

    def opener(req, timeout=60):
        if req.full_url.startswith(ai_models.HF):
            hung.append(timeout)
            raise TimeoutError("timed out")
        return good(req, timeout)

    Downloader(tmp_path, opener=opener).download(spec)
    assert ai_models.is_ready(tmp_path, spec) and len(asked) == 3
    assert hung == [Downloader.TIMEOUT] and Downloader.TIMEOUT <= 20      # once, not four times for every file


def test_the_only_source_left_gets_all_its_tries(tmp_path):
    asked = []

    def opener(req, timeout=60):
        asked.append(req.full_url)
        raise TimeoutError("timed out")

    spec = tiny(files={"a.onnx": A})
    with pytest.raises(OSError):
        Downloader(tmp_path, opener=opener).download(spec)
    assert len(asked) == 5                                               # one for Hugging Face, four for the copy


# -- switching and going on -----------------------------------------------------------------------

def test_another_model_takes_the_place_of_the_one_downloading(tmp_path):
    one, two = tiny("one", {"a.onnx": A}), tiny("two", {"b.onnx": B})
    waiting, go = threading.Event(), threading.Event()
    serve, _ = web({one.url(one.files[0]): A, two.url(two.files[0]): B})

    def opener(req, timeout=60):
        if req.full_url == one.url(one.files[0]):
            waiting.set()
            go.wait(10)
        return serve(req, timeout)

    d = Downloader(tmp_path, opener=opener)
    finished = []
    d.on_finished = finished.append
    assert d.start(one) and waiting.wait(10)
    assert not d.start(one)                       # already on it
    assert d.start(two)
    go.set()
    d._thread.join(20)
    assert finished == [two] and ai_models.is_ready(tmp_path, two) and not ai_models.is_ready(tmp_path, one)
    snap = d.snapshot()
    assert not snap["running"] and snap["model"] == "two" and snap["error"] is None


def test_cancel_also_drops_the_model_that_was_to_come_next(tmp_path):
    one, two = tiny("one", {"a.onnx": A}), tiny("two", {"b.onnx": B})
    waiting, go = threading.Event(), threading.Event()

    def opener(req, timeout=60):
        waiting.set()
        go.wait(10)
        return Resp(A)

    d = Downloader(tmp_path, opener=opener)
    d.start(one)
    assert waiting.wait(10)
    d.start(two)
    d.cancel()
    go.set()
    d._thread.join(20)
    assert not d.is_running() and not d.snapshot()["running"]
    assert not ai_models.is_ready(tmp_path, one) and not ai_models.is_ready(tmp_path, two)


def test_downloads_go_on_after_a_restart(tmp_path, resolver, monkeypatch):
    monkeypatch.setenv("IMAGESORTER_MODELS", str(tmp_path / "models"))
    started = []
    monkeypatch.setattr(Downloader, "start", lambda self, *specs: started.append([s.id for s in specs]) or True)
    s = AppServer(tmp_path / "data", resolver_factory=lambda: resolver)
    try:
        assert not s.resume_downloads() and started == []                 # nothing is turned on
        assert s.use_model(ai_models.BEST) == "downloading"
        with s.db() as conn, transaction(conn):
            for key, value in (("faces", "yes"), ("audio", "yes"), ("speech_model", ai_speech.SMALL.id),
                               ("understand", "yes"), ("understand_model", ai_vlm.QWEN35_2B.id)):
                set_setting(conn, key, value)
    finally:
        s.httpd.server_close()
    started.clear()
    s = AppServer(tmp_path / "data", resolver_factory=lambda: resolver)
    try:
        assert s.resume_downloads()
        assert started == [[ai_models.BEST.id], [ai_faces.FACES.id], [ai_speech.SMALL.id, ai_sounds.CLAP.id],
                           [ai_vlm.QWEN35_2B.id]]
        monkeypatch.setattr(ai_models, "is_ready", lambda d, spec: True)
        s._model_downloaded = lambda spec: None
        started.clear()
        s.resume_downloads()
        assert started == []                                              # everything is there
    finally:
        s.httpd.server_close()


def test_a_missing_graphics_card_does_not_start_another_big_download(tmp_path, resolver, monkeypatch):
    monkeypatch.setenv("IMAGESORTER_MODELS", str(tmp_path / "models"))
    started = []
    monkeypatch.setattr(Downloader, "start", lambda self, *specs: started.append([s.id for s in specs]) or True)
    have = {ai_vlm.QWEN3_VL_2B.id, ai_speech.TURBO_GPU.id, ai_sounds.CLAP.id}     # what a PC with a card uses
    monkeypatch.setattr(ai_models, "is_ready", lambda d, spec: spec.id in have)
    s = AppServer(tmp_path / "data", resolver_factory=lambda: resolver)
    try:
        with s.db() as conn, transaction(conn):
            set_setting(conn, "audio", "yes")
            set_setting(conn, "understand", "yes")
        assert not s.resume_downloads() and started == []
    finally:
        s.httpd.server_close()


# -- set up everything: one start, one after another, one cancel ---------------------

def held_web(files: dict[str, bytes]):
    """Like web(), but every file waits for its own go."""
    serve, _ = web(files)
    asked, go = [], {url: threading.Event() for url in files}

    def opener(req, timeout=60):
        asked.append(req.full_url)
        assert go[req.full_url].wait(10)
        return serve(req, timeout)

    return opener, asked, go


def until(check, seconds=10):
    end = time.time() + seconds
    while not check():
        assert time.time() < end, "took too long"
        threading.Event().wait(0.01)       # sleep() does nothing in these tests


def test_downloads_that_share_a_queue_run_one_after_another(tmp_path):
    specs = [tiny("one", {"a.onnx": A}), tiny("two", {"b.onnx": B}), tiny("three", {"c.onnx": A})]
    urls = [s.url(s.files[0]) for s in specs]
    opener, asked, go = held_web(dict(zip(urls, (A, B, A))))
    line = ai_models.DownloadQueue()
    first, second, third = (Downloader(tmp_path, opener=opener, queue=line) for _ in specs)
    for d, spec in zip((first, second, third), specs):
        assert d.start(spec)
    until(lambda: asked == urls[:1])
    assert [d.snapshot()["waiting"] for d in (first, second, third)] == [False, True, True]
    second.cancel(wait=5)                                # one that waits can be cancelled at once
    assert not second.is_running() and not second.snapshot()["running"] and asked == urls[:1]
    go[urls[0]].set()
    until(lambda: asked == [urls[0], urls[2]])           # the third moves up
    assert ai_models.is_ready(tmp_path, specs[0]) and not third.snapshot()["waiting"]
    go[urls[2]].set()
    third._thread.join(10)
    assert ai_models.is_ready(tmp_path, specs[2]) and not ai_models.is_ready(tmp_path, specs[1])


def test_a_failed_download_lets_the_next_one_start_and_can_be_dropped(tmp_path):
    bad, good = tiny("bad", {"a.onnx": A}), tiny("good", {"b.onnx": B})
    line = ai_models.DownloadQueue()
    opener = web({good.url(good.files[0]): B})[0]
    d1, d2 = Downloader(tmp_path, opener=opener, queue=line), Downloader(tmp_path, opener=opener, queue=line)
    d1.start(bad)
    d2.start(good)
    d1._thread.join(20)
    d2._thread.join(20)
    assert "answered 404" in d1.snapshot()["error"] and ai_models.is_ready(tmp_path, good)
    d1.cancel()
    assert d1.snapshot()["error"] is None


def test_set_up_everything(tmp_path, resolver, monkeypatch):
    monkeypatch.setenv("IMAGESORTER_MODELS", str(tmp_path / "models"))
    search, faces, small, clap, vlm = (tiny(n, {f"{n}.onnx": A}) for n in ("s", "f", "w", "c", "v"))
    monkeypatch.setattr("imagesorter.server.visual.active_model", lambda conn: search)
    monkeypatch.setitem(ai_models.MODELS, "s", search)
    monkeypatch.setattr(ai_faces, "FACES", faces)
    monkeypatch.setattr("imagesorter.server.speech_stage.speech_model", lambda conn: small)
    monkeypatch.setattr(ai_sounds, "CLAP", clap)
    monkeypatch.setattr("imagesorter.server.understand_stage.model", lambda conn: vlm)
    urls = {s.id: s.url(s.files[0]) for s in (search, faces, small, clap, vlm)}
    opener, asked, go = held_web({u: A for u in urls.values()})
    s = AppServer(tmp_path / "data", resolver_factory=lambda: resolver)
    s.indexer.start = lambda *a: None
    s._warm_search = lambda: None
    for d in s.downloaders.values():
        d._opener = opener
    threading.Thread(target=s.httpd.serve_forever, daemon=True).start()
    try:
        assert call(s, "POST", "/api/setup/start", {"features": []})[0] == 400
        assert call(s, "POST", "/api/setup/start", {"features": ["nope"]})[0] == 400
        assert call(s, "GET", "/api/state")[1]["downloads"] == {
            "running": False, "done": 0, "total": 0, "parts": [], "speed_bps": None, "eta_s": None}
        status, out, _ = call(s, "POST", "/api/setup/start", {"features": ["search", "people", "speech", "videos"]})
        assert status == 200 and set(out["status"].values()) == {"downloading"}
        until(lambda: asked == [urls["s"]])
        st = call(s, "GET", "/api/state")[1]
        assert [(p["key"], p["status"]) for p in st["downloads"]["parts"]] == [
            ("search", "now"), ("people", "waiting"), ("speech", "waiting"), ("videos", "waiting")]
        assert st["downloads"]["running"] and st["downloads"]["total"] == 5 * len(A)
        assert st["search"]["offer_dismissed"] and st["people"]["enabled"] and st["audio"]["enabled"] and st["understand"]["enabled"]
        go[urls["s"]].set()
        go[urls["f"]].set()
        until(lambda: asked[-1] == urls["w"])
        until(lambda: call(s, "GET", "/api/state")[1]["search"]["ready"])
        parts = call(s, "GET", "/api/state")[1]["downloads"]["parts"]
        assert [p["status"] for p in parts] == ["ready", "ready", "now", "waiting"]
        # Cancel: what is ready stays on, the rest is off and does not come back after a restart.
        assert call(s, "POST", "/api/setup/cancel")[0] == 200
        go[urls["w"]].set()
        until(lambda: not call(s, "GET", "/api/state")[1]["downloads"]["running"])
        st = call(s, "GET", "/api/state")[1]
        assert st["search"]["ready"] and st["people"]["enabled"] and not st["audio"]["enabled"] and not st["understand"]["enabled"]
        assert urls["c"] not in asked and urls["v"] not in asked and st["search"]["offer_dismissed"]
        assert not s.resume_downloads()
    finally:
        s.httpd.shutdown()
        s.httpd.server_close()


def test_cancelling_the_set_up_before_search_is_there_offers_it_again(tmp_path, resolver, monkeypatch):
    monkeypatch.setenv("IMAGESORTER_MODELS", str(tmp_path / "models"))
    s = AppServer(tmp_path / "data", resolver_factory=lambda: resolver)
    threading.Thread(target=s.httpd.serve_forever, daemon=True).start()
    go = threading.Event()

    def opener(req, timeout=60):
        go.wait(10)
        raise urllib.error.URLError("offline")

    for d in s.downloaders.values():
        d._opener = opener
    try:
        call(s, "POST", "/api/setup/start", {"features": ["search", "people"]})
        assert call(s, "GET", "/api/state")[1]["search"]["offer_dismissed"]
        call(s, "POST", "/api/setup/cancel")
        go.set()
        until(lambda: not call(s, "GET", "/api/state")[1]["downloads"]["running"])
        st = call(s, "GET", "/api/state")[1]
        assert not st["search"]["offer_dismissed"] and not st["people"]["enabled"] and not st["downloads"]["parts"]
        assert not s.resume_downloads()
    finally:
        s.httpd.shutdown()
        s.httpd.server_close()
