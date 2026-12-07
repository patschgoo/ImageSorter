"""Smart search with a stand-in model: a picture's vector is its colour.

The real model is only used in test_real_model (skipped unless it is
downloaded, see IMAGESORTER_MODELS), so these run anywhere in seconds.
"""

from __future__ import annotations

import os
import sqlite3
import urllib.request

import numpy as np
import pytest
from PIL import Image

from imagesorter import jobs
from imagesorter import search as search_mod
from imagesorter.ai import models as ai_models
from imagesorter.db import set_setting, transaction
from imagesorter.scanner import add_root, scan_all
from imagesorter.search import Search, VectorIndex, similar_floor
from imagesorter.stages import ocr, thumbs, visual

from conftest import HAS_FFMPEG, ffmpeg

# Scale and bias chosen so the "probably not a match" line is at 0.5.
FAKE = ai_models.ModelSpec(
    id="fake-colors", title="Fake", blurb="", repo="none/none", revision="0", files=(),
    image_size=16, dim=8, logit_scale=10.0, logit_bias=-13.5172,
)


class ColorEmbedder:
    """Stands in for SigLIP: pictures turn into their average colour, and a
    search text that names a colour turns into that colour."""

    COLORS = {"red": (255, 0, 0), "green": (0, 255, 0), "blue": (0, 0, 255), "orange": (255, 128, 0)}
    batch_size = 4
    device = "cpu"

    def __init__(self, spec):
        self.spec = spec
        self.pictures = 0

    @staticmethod
    def vec(rgb01) -> np.ndarray:
        c = np.asarray(rgb01, np.float32)
        v = np.zeros(8, np.float32)
        v[:3] = c - c.mean()
        v[3] = 0.05
        return v / np.linalg.norm(v)

    def embed_arrays(self, arrays):
        self.pictures += len(arrays)
        return np.stack([self.vec((a.reshape(3, -1).mean(axis=1) + 1) / 2) for a in arrays])

    def embed_texts(self, texts):
        out = []
        for t in texts:
            rgb = next((self.COLORS[w] for w in t.lower().split() if w in self.COLORS), None)
            if rgb is None:
                v = np.zeros(8, np.float32)
                v[7] = 1.0  # unrelated to every picture
            else:
                v = self.vec(np.array(rgb) / 255)
            out.append(v)
        return np.stack(out)


@pytest.fixture
def fake_model(monkeypatch):
    emb = ColorEmbedder(FAKE)
    monkeypatch.setitem(ai_models.MODELS, FAKE.id, FAKE)
    monkeypatch.setattr(ai_models, "is_ready", lambda data_dir, spec: spec.id == FAKE.id)
    monkeypatch.setattr(visual, "get_embedder", lambda data_dir, spec, gpu=True: emb)
    monkeypatch.setattr(search_mod, "get_embedder", lambda data_dir, spec, gpu=True: emb)
    return emb


def use_fake(conn):
    with transaction(conn):
        set_setting(conn, "search_model", FAKE.id)


def photo(path, color, size=(64, 48)):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path)
    return path


def two_color_video(path, first="red", second="blue", seconds=3):
    """`first` for 3 s, then `second` for 3 s; a keyframe every second."""
    path.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg(
        "-f", "lavfi", "-i", f"color=c={first}:s=64x64:d={seconds}:r=10",
        "-f", "lavfi", "-i", f"color=c={second}:s=64x64:d={seconds}:r=10",
        "-filter_complex", "[0][1]concat=n=2:v=1:a=0", "-c:v", "mpeg4", "-g", "10", "-q:v", "2", str(path),
    )


def library(tmp_path, resolver, conn, video=False):
    lib = tmp_path / "lib"
    photo(lib / "red.jpg", (250, 10, 10))
    photo(lib / "orange.jpg", (250, 128, 10))
    photo(lib / "green.jpg", (10, 240, 10))
    photo(lib / "blue.jpg", (10, 10, 250))
    photo(lib / "Rechnung 2024.jpg", (128, 128, 128))
    if video:
        two_color_video(lib / "clip.mp4")
    resolver.plug("vol", lib)
    add_root(conn, resolver, str(lib))
    scan_all(conn, resolver)
    return lib


def cid_of(conn, name):
    return conn.execute("SELECT content_id FROM files WHERE name=?", (name,)).fetchone()[0]


def name_of(conn, cid):
    return conn.execute("SELECT name FROM files WHERE content_id=?", (cid,)).fetchone()[0]


def index_pictures(conn):
    jobs.set_stages([thumbs.STAGE, visual.STAGE])
    jobs.run_stage(conn, thumbs.STAGE)
    return jobs.run_stage(conn, visual.STAGE)


# --- the 'Making pictures searchable' step ------------------------------------------

def test_visual_step_is_off_without_a_model(tmp_path, resolver, conn, monkeypatch):
    monkeypatch.setattr(ai_models, "is_ready", lambda data_dir, spec: False)
    library(tmp_path, resolver, conn)
    with pytest.raises(jobs.StepOff):
        visual.check(conn)


def test_visual_step_stores_one_vector_per_photo(tmp_path, resolver, conn, fake_model):
    use_fake(conn)
    library(tmp_path, resolver, conn)
    stats = index_pictures(conn)
    assert stats.done == 5 and stats.failed == 0
    rows = conn.execute("SELECT content_id, t, length(vec) FROM vectors WHERE model=?", (FAKE.id,)).fetchall()
    assert len(rows) == 5 and {r[1] for r in rows} == {-1.0} and {r[2] for r in rows} == {FAKE.dim * 2}

    # Switching models and back: vectors that exist are reused, nothing is computed again.
    seen = fake_model.pictures
    assert visual.requeue(conn) == 5
    assert jobs.run_stage(conn, visual.STAGE).done == 5
    assert fake_model.pictures == seen


@pytest.mark.skipif(not HAS_FFMPEG, reason="needs ffmpeg")
def test_video_gets_a_vector_every_few_seconds(tmp_path, resolver, conn, fake_model):
    use_fake(conn)
    lib = tmp_path / "lib"
    two_color_video(lib / "clip.mp4")
    resolver.plug("vol", lib)
    add_root(conn, resolver, str(lib))
    scan_all(conn, resolver)
    assert index_pictures(conn).done == 1
    times = [r[0] for r in conn.execute("SELECT t FROM vectors ORDER BY t")]
    # Frames at 0, 2 and 4 s; the one at 2 s looks like the one at 0 s, so it is dropped.
    assert times[0] == pytest.approx(0, abs=0.2)
    assert len(times) == 2 and 3.5 <= times[1] <= 4.5


# --- searching -------------------------------------------------------------------

@pytest.fixture
def indexed(tmp_path, resolver, conn, fake_model):
    use_fake(conn)
    library(tmp_path, resolver, conn, video=HAS_FFMPEG)
    index_pictures(conn)
    return Search(tmp_path / "data")


def test_text_search_ranks_by_picture(indexed, conn):
    hits, weak = indexed.find(conn, "red")
    names = [name_of(conn, h.content_id) for h in hits]
    assert not weak
    assert names[0] == "red.jpg" and "orange.jpg" in names
    assert "green.jpg" not in names and "blue.jpg" not in names  # below the line: hidden
    assert hits[0].why == ["picture", "words"]  # the file name says "red" too
    orange = hits[names.index("orange.jpg")]
    assert orange.why == ["picture"] and orange.at is None


@pytest.mark.skipif(not HAS_FFMPEG, reason="needs ffmpeg")
def test_video_hit_says_which_second(indexed, conn):
    hits, _ = indexed.find(conn, "blue")
    clip = next(h for h in hits if name_of(conn, h.content_id) == "clip.mp4")
    assert 3.5 <= clip.at <= 4.5
    video_only, _ = indexed.find(conn, "blue", filters={"kind": "video"})
    assert [name_of(conn, h.content_id) for h in video_only] == ["clip.mp4"]


def test_words_add_to_the_picture_score(indexed, conn):
    hits, weak = indexed.find(conn, "rechnung")
    assert not weak
    assert [name_of(conn, h.content_id) for h in hits] == ["Rechnung 2024.jpg"]
    assert hits[0].why == ["words"]


def test_exact_words_raise_the_bar_for_look_alikes(indexed, conn, monkeypatch):
    """When the words are found exactly, pictures that only look a little like them need to be clearer."""
    monkeypatch.setattr(search_mod, "EXACT_PICTURE_P", 0.999)
    hits, _ = indexed.find(conn, "red")
    assert [name_of(conn, h.content_id) for h in hits] == ["red.jpg"]      # orange.jpg looks only a bit red
    monkeypatch.setattr(search_mod, "EXACT_PICTURE_P", 1e-9)
    indexed._rcache.clear()
    assert "orange.jpg" in [name_of(conn, h.content_id) for h in indexed.find(conn, "red")[0]]


def test_no_clear_match_shows_the_closest(indexed, conn):
    hits, weak = indexed.find(conn, "zebra")
    assert weak and len(hits) == conn.execute("SELECT COUNT(*) FROM media").fetchone()[0]


def test_find_similar(indexed, conn):
    red = cid_of(conn, "red.jpg")
    hits, weak = indexed.find(conn, like=(red, None))
    names = [name_of(conn, h.content_id) for h in hits]
    assert not weak and "orange.jpg" in names[:2]  # (the video starts red, so it can come first)
    assert "red.jpg" not in names and "blue.jpg" not in names and "green.jpg" not in names


def test_search_sees_new_pictures(indexed, tmp_path, resolver, conn):
    assert len(indexed.find(conn, "green")[0]) == 1
    photo(tmp_path / "lib" / "green2.png", (20, 230, 20))
    scan_all(conn, resolver)
    index_pictures(conn)
    assert len(indexed.find(conn, "green")[0]) == 2


# --- vectors in memory ------------------------------------------------------------

def _add(conn, cid, t, vec):
    with transaction(conn):
        conn.execute("INSERT INTO vectors(content_id, model, t, vec) VALUES (?,?,?,?)",
                     (cid, "m", t, visual.to_blob(np.asarray(vec, np.float32))))


def test_vector_index_adds_new_rows_and_reloads_after_changes(conn):
    idx = VectorIndex()
    _add(conn, "c1:b", -1, [1, 0, 0])
    _add(conn, "c1:a", -1, [0, 1, 0])
    idx.refresh(conn, "m")
    assert idx.cids == ["c1:a", "c1:b"]

    _add(conn, "c1:c", 0.0, [0, 0, 1])   # a video: two moments
    _add(conn, "c1:c", 4.0, [0.6, 0, 0.8])
    idx.refresh(conn, "m")               # appended, not reloaded
    assert idx.cids == ["c1:a", "c1:b", "c1:c"] and len(idx.mat) == 4
    best, times, cids, pos = idx.best_per_item(np.array([1, 0, 0], np.float32))
    assert cids[int(np.argmax(best))] == "c1:b"
    assert best[pos["c1:c"]] == pytest.approx(0.6, abs=1e-3) and times[pos["c1:c"]] == 4.0

    with transaction(conn):
        conn.execute("DELETE FROM vectors WHERE content_id='c1:b'")
    idx.refresh(conn, "m")               # something removed: reloaded
    assert idx.cids == ["c1:a", "c1:c"] and len(idx.mat) == 3
    assert idx.vector_of("c1:c", 3.9) == pytest.approx([0.6, 0, 0.8], abs=1e-3)


def test_similar_floor_stands_out_from_the_background():
    rng = np.random.default_rng(1)
    background = rng.normal(0.5, 0.04, 500)
    assert 0.55 < similar_floor(background) < 0.62
    assert similar_floor(np.full(500, 0.2)) == search_mod.SIMILAR_MIN
    assert similar_floor(np.array([0.9, 0.1])) == search_mod.SIMILAR_SMALL


# --- text in pictures ------------------------------------------------------------

def test_text_step_makes_words_searchable(tmp_path, resolver, conn, monkeypatch):
    monkeypatch.setattr(ocr, "recognize", lambda img: "Rechnung Nr. 4711\nGesamt 12,50 EUR" if img.getpixel((0, 0))[0] > 200 else "")
    jobs.set_stages([ocr.STAGE])
    lib = library(tmp_path, resolver, conn)
    assert lib.exists()
    assert jobs.run_stage(conn, ocr.STAGE).done == 5
    rows = conn.execute("SELECT content_id FROM media_text WHERE media_text MATCH ?", ('"gesamt"*',)).fetchall()
    assert {name_of(conn, r[0]) for r in rows} == {"red.jpg", "orange.jpg"}


def test_text_step_is_off_without_windows(monkeypatch, conn):
    monkeypatch.setattr(ocr, "recognize", None)
    with pytest.raises(jobs.StepOff):
        ocr.check(conn)


def test_word_search_finds_text_in_pictures(tmp_path, resolver, conn, monkeypatch, fake_model):
    use_fake(conn)
    monkeypatch.setattr(ocr, "recognize", lambda img: "Kassenbon Bäckerei" if img.getpixel((0, 0))[2] > 200 else "")
    library(tmp_path, resolver, conn)
    jobs.set_stages([thumbs.STAGE, visual.STAGE, ocr.STAGE])
    for stage in (thumbs.STAGE, visual.STAGE, ocr.STAGE):
        jobs.run_stage(conn, stage)
    s = Search(tmp_path / "data")
    for query in ("kassenbon", "backerei", "bäck"):  # any case, accents and word starts
        hits, _ = s.find(conn, query)
        assert [name_of(conn, h.content_id) for h in hits] == ["blue.jpg"], query


# --- the real model (only where it is downloaded) -------------------------------

def _real_model_ready() -> bool:
    return bool(os.environ.get("IMAGESORTER_MODELS")) and ai_models.is_ready(
        os.environ["IMAGESORTER_MODELS"], ai_models.STANDARD
    )


@pytest.mark.real_model
@pytest.mark.skipif(not _real_model_ready(), reason="set IMAGESORTER_MODELS to a folder with the downloaded model")
def test_real_model(tmp_path):
    from imagesorter.ai.runtime import Embedder

    spec = ai_models.STANDARD
    emb = Embedder(spec, ai_models.model_dir(tmp_path, spec), gpu=True)
    pics = [Image.new("RGB", (300, 200), c) for c in ((220, 20, 20), (20, 60, 220))]
    img = emb.embed_images(pics)
    txt = emb.embed_texts(["a red picture", "a blue picture", "Ein rotes Bild"])
    assert img.shape == (2, spec.dim) and np.allclose(np.linalg.norm(img, axis=1), 1, atol=1e-3)
    s = txt @ img.T
    assert s[0, 0] > s[0, 1] and s[1, 1] > s[1, 0] and s[2, 0] > s[2, 1]
    assert s[0, 0] > spec.floor  # a clear match clears the line


def test_schema_has_search_tables(conn):
    names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master")}
    assert {"vectors", "media_text"} <= names
    assert isinstance(conn, sqlite3.Connection)


# --- through the app's local API -----------------------------------------------

@pytest.fixture
def smart_server(tmp_path, resolver, fake_model):
    from imagesorter.server import AppServer

    jobs.set_stages([thumbs.STAGE, visual.STAGE])
    srv = AppServer(tmp_path / "data", resolver_factory=lambda: resolver)
    with srv.db() as c:
        use_fake(c)
        library(tmp_path, resolver, c, video=HAS_FFMPEG)
    srv.start()
    srv.indexer.start()
    yield srv
    srv.stop()


def test_api_smart_search(smart_server):
    from test_app import call, wait_idle

    wait_idle(smart_server.indexer)
    state = call(smart_server, "GET", "/api/state")[1]["search"]
    assert state["ready"] and state["model"] == FAKE.id and state["items_done"] == state["items_total"] > 0

    data = call(smart_server, "GET", "/api/media?q=orange")[1]
    assert data["mode"] == "ranked" and not data["weak"] and data["smart"]
    top = data["items"][0]
    assert top["score"] > 0.5 and "picture" in top["why"]

    similar = call(smart_server, "GET", f"/api/media?similar={top['id']}")[1]
    assert similar["mode"] == "ranked" and top["id"] not in [i["id"] for i in similar["items"]]
    assert call(smart_server, "GET", "/api/media?similar=not-an-id")[0] == 400
    assert call(smart_server, "GET", f"/api/media?similar={top['id']}&at=soon")[0] == 400

    weak = call(smart_server, "GET", "/api/media?q=zebra")[1]
    assert weak["weak"] and weak["total"] > 0

    assert call(smart_server, "POST", "/api/search/model", {"model": "nope"})[0] == 400


@pytest.mark.skipif(not HAS_FFMPEG, reason="needs ffmpeg")
def test_api_video_moment_frame(smart_server):
    from test_app import call, wait_idle

    wait_idle(smart_server.indexer)
    clip = next(i for i in call(smart_server, "GET", "/api/media?q=blue")[1]["items"] if i["kind"] == "video")
    assert 3.5 <= clip["at"] <= 4.5
    status, raw, headers = call(smart_server, "GET", f"/frame/{clip['id']}?at={clip['at']}")
    assert status == 200 and headers["Content-Type"] == "image/webp" and raw[:4] == b"RIFF"
    # The token travels as ?t=, so the time must not use that name.
    req = urllib.request.Request(
        f"http://127.0.0.1:{smart_server.port}/frame/{clip['id']}?at=4&t={smart_server.token}"
    )
    with urllib.request.urlopen(req) as r:
        assert r.status == 200
    assert call(smart_server, "GET", f"/frame/{clip['id']}?at=nan")[0] == 400


def test_api_words_only_without_a_model(tmp_path, resolver, monkeypatch):
    from imagesorter.server import AppServer
    from test_app import call, wait_idle

    monkeypatch.setattr(ai_models, "is_ready", lambda data_dir, spec: False)
    jobs.set_stages([thumbs.STAGE, visual.STAGE])
    srv = AppServer(tmp_path / "data", resolver_factory=lambda: resolver)
    with srv.db() as c:
        library(tmp_path, resolver, c)
    srv.start()
    try:
        srv.indexer.start()
        snap = wait_idle(srv.indexer)
        assert snap["skipped_steps"][0]["off"]  # not an error, just not turned on
        data = call(srv, "GET", "/api/media?q=rechnung")[1]
        assert data["mode"] == "timeline" and not data["smart"] and data["total"] == 1
        assert not call(srv, "GET", "/api/state")[1]["search"]["ready"]
    finally:
        srv.stop()


def test_virtual_display_adapters_are_not_graphics_cards(monkeypatch):
    from imagesorter.ai import runtime

    cases = {
        ("Microsoft Hyper-V Video",): None,
        ("Microsoft Basic Display Adapter", "Microsoft Remote Display Adapter"): None,
        ("Intel(R) UHD Graphics 750", "NVIDIA GeForce RTX 3060 Ti"): "NVIDIA GeForce RTX 3060 Ti",
        ("AMD Radeon RX 7800 XT",): "AMD Radeon RX 7800 XT",
        ("Intel(R) Iris(R) Xe Graphics",): "Intel(R) Iris(R) Xe Graphics",
    }
    for names, best in cases.items():
        monkeypatch.setattr(runtime, "gpu_names", lambda names=names: names)
        assert runtime.best_gpu_name() == best, names
