"""People: finding faces, grouping them, and the user's corrections.

Grouping and corrections run on made-up face vectors (no model needed).
The real face models run in the tests marked real_model, on public-domain
NASA photos in tests/data/faces (see SOURCES.txt), and are skipped unless the
models are downloaded (IMAGESORTER_MODELS).
"""

from __future__ import annotations

import dataclasses
import json
import os
import shutil
import urllib.request
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from imagesorter import jobs, people
from imagesorter.ai import faces as ai_faces
from imagesorter.ai import models as ai_models
from imagesorter.db import now, set_setting, transaction
from imagesorter.scanner import add_root, scan_all
from imagesorter.server import AppServer
from imagesorter.stages import faces as faces_stage

DATA = Path(__file__).parent / "data" / "faces"
SAMPLE = Path(__file__).parent.parent / "src" / "imagesorter" / "data" / "sample_face.jpg"


def unit(v):
    v = np.asarray(v, np.float32)
    return v / np.linalg.norm(v)


def person_like(base: np.ndarray, n: int, rng, spread=0.35) -> list[np.ndarray]:
    return [unit(base + rng.normal(0, spread / np.sqrt(len(base)), len(base))) for _ in range(n)]


def add_faces(conn, vecs, content=None):
    """Insert faces with these vectors (one media item each unless content is given)."""
    ids = []
    for i, v in enumerate(vecs):
        cid = content or f"c1:{i:032x}"
        conn.execute("INSERT OR IGNORE INTO media(content_id, kind, size, created_at) VALUES (?,?,?,?)",
                     (cid, "photo", 1, now()))
        ids.append(conn.execute(
            "INSERT INTO faces(content_id, t, x, y, w, h, score, vec, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (cid, -1, 0.1, 0.1, 0.2, 0.2, 0.9, np.asarray(v, np.float16).tobytes(), now()),
        ).lastrowid)
    people.mark_dirty(conn)
    return ids


def groups(conn) -> dict[int, set[int]]:
    out: dict[int, set[int]] = {}
    for fid, pid in conn.execute("SELECT face_id, person_id FROM faces"):
        if pid:
            out.setdefault(pid, set()).add(fid)
    return out


@pytest.fixture
def two_people(conn):
    rng = np.random.default_rng(1)
    a, b = rng.normal(size=128), rng.normal(size=128)
    ids_a = add_faces(conn, person_like(a, 6, rng))
    ids_b = add_faces(conn, [v for v in person_like(b, 5, rng)], None)
    # Separate content ids for b's faces.
    for k, fid in enumerate(ids_b):
        conn.execute("UPDATE faces SET content_id=? WHERE face_id=?", (f"c1:{1000 + k:032x}", fid))
        conn.execute("INSERT OR IGNORE INTO media(content_id, kind, size, created_at) VALUES (?,?,?,?)",
                     (f"c1:{1000 + k:032x}", "photo", 1, now()))
    lone = add_faces(conn, [unit(rng.normal(size=128))], "c1:" + "f" * 32)
    return ids_a, ids_b, lone[0]


# --- grouping ------------------------------------------------------------------

def test_cluster_keeps_people_apart():
    rng = np.random.default_rng(0)
    bases = [rng.normal(size=128) for _ in range(4)]
    vecs = [v for b in bases for v in person_like(b, 8, rng)]
    labels = people.cluster(np.array(vecs))
    for k in range(4):
        assert len(set(labels[k * 8:(k + 1) * 8])) == 1          # each person is one group
    assert len({labels[k * 8] for k in range(4)}) == 4           # and four different groups


def test_group_makes_people_and_keeps_their_ids(conn, two_people):
    ids_a, _ids_b, lone = two_people
    people.group(conn)
    g = groups(conn)
    assert sorted(len(v) for v in g.values()) == [5, 6]
    assert conn.execute("SELECT person_id FROM faces WHERE face_id=?", (lone,)).fetchone()[0] is None
    before = {fid: pid for pid, fids in g.items() for fid in fids}
    # More faces of the same people: they join, and nobody gets a new id.
    rng = np.random.default_rng(5)
    va = np.frombuffer(conn.execute("SELECT vec FROM faces WHERE face_id=?", (ids_a[0],)).fetchone()[0], np.float16)
    new = add_faces(conn, person_like(va.astype(np.float32), 2, rng, 0.2), "c1:" + "e" * 32)
    assert people.group(conn)["changed"]
    after = {fid: pid for pid, fids in groups(conn).items() for fid in fids}
    assert all(after[f] == before[f] for f in before)
    assert after[new[0]] == after[ids_a[0]]
    assert not people.group(conn)["changed"]   # nothing new: nothing to do


def test_names_merges_and_not_this_person_survive_regrouping(conn, two_people):
    ids_a, ids_b, lone = two_people
    people.group(conn)
    pa = conn.execute("SELECT person_id FROM faces WHERE face_id=?", (ids_a[0],)).fetchone()[0]
    pb = conn.execute("SELECT person_id FROM faces WHERE face_id=?", (ids_b[0],)).fetchone()[0]
    people.rename(conn, pa, "  Anna   Berger ")
    people.not_this_person(conn, ids_a[1])
    people.group(conn, force=True)
    assert people.person(conn, pa)["name"] == "Anna Berger"
    assert conn.execute("SELECT person_id FROM faces WHERE face_id=?", (ids_a[1],)).fetchone()[0] is None
    # The lone face: the user says it is Anna.
    people.put_face(conn, lone, pa)
    people.group(conn, force=True)
    assert conn.execute("SELECT person_id FROM faces WHERE face_id=?", (lone,)).fetchone()[0] == pa
    # Merge b into Anna: everyone is Anna, also after regrouping.
    people.merge(conn, pb, pa)
    people.group(conn, force=True)
    assert set(groups(conn)) == {pa}
    with pytest.raises(KeyError):
        people.person(conn, pb)
    # A new name for a face makes a new person, found by name the second time.
    p_new = people.put_face(conn, ids_b[0], name="Ben")
    assert people.put_face(conn, ids_b[1], name="ben") == p_new


def test_forget_all(conn, two_people):
    people.group(conn)
    people.forget_all(conn)
    assert conn.execute("SELECT COUNT(*) FROM faces").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM persons").fetchone()[0] == 0


# --- the face models' maths (no model needed) ------------------------------------

def test_similarity_transform_recovers_a_known_one():
    angle, scale, shift = 0.3, 1.7, np.array([12.0, -4.0])
    R = np.array([[np.cos(angle), -np.sin(angle)], [np.sin(angle), np.cos(angle)]])
    src = ai_faces.TEMPLATE
    dst = (scale * (R @ src.T)).T + shift
    M = ai_faces.similarity_transform(src, dst)
    assert np.allclose(M[:, :2], scale * R, atol=1e-6) and np.allclose(M[:, 2], shift, atol=1e-6)


def test_decode_finds_one_face_and_drops_overlaps():
    outs = {}
    for stride in (8, 16, 32):
        n = (640 // stride) ** 2
        outs[f"cls_{stride}"] = np.zeros((1, n, 1), np.float32)
        outs[f"obj_{stride}"] = np.zeros((1, n, 1), np.float32)
        outs[f"bbox_{stride}"] = np.zeros((1, n, 4), np.float32)
        outs[f"kps_{stride}"] = np.zeros((1, n, 10), np.float32)
    # A face centred at cell (row 5, col 7) of stride 16, 16 * e^1.5 px wide; a weaker copy next to it.
    for col, score in ((7, 0.95), (8, 0.9)):
        idx = 5 * 40 + col
        outs["cls_16"][0, idx, 0] = outs["obj_16"][0, idx, 0] = score
        outs["bbox_16"][0, idx] = [0.5, 0.5, 1.5, 1.5]
    found = ai_faces.decode(outs)
    assert len(found) == 1
    x, y, w, h = found[0].box
    assert abs(x + w / 2 - 7.5 * 16) < 1e-3 and abs(y + h / 2 - 5.5 * 16) < 1e-3
    assert abs(w - 16 * np.exp(1.5)) < 1e-3 and abs(found[0].score - 0.95) < 1e-6


# --- the real face models -------------------------------------------------------------

def _faces_ready() -> bool:
    return bool(os.environ.get("IMAGESORTER_MODELS")) and ai_models.is_ready(
        os.environ["IMAGESORTER_MODELS"], ai_faces.FACES
    )


def _library(tmp_path, resolver, conn):
    lib = tmp_path / "lib"
    shutil.copytree(DATA, lib)
    shutil.copy(SAMPLE, lib / "koch_portrait.jpg")
    resolver.plug("vol", lib)
    add_root(conn, resolver, str(lib))
    scan_all(conn, resolver)
    set_setting(conn, "faces", "yes")
    stage = dataclasses.replace(faces_stage.STAGE, requires=())
    jobs.set_stages([stage])
    return stage


@pytest.mark.real_model
@pytest.mark.skipif(not _faces_ready(), reason="set IMAGESORTER_MODELS to a folder with the face models")
def test_real_faces_are_found_and_grouped(tmp_path, resolver, conn):
    stage = _library(tmp_path, resolver, conn)
    stats = jobs.run_stage(conn, stage)
    assert stats.done == 5 and stats.failed == 0
    stage.after(conn)
    found = {}
    for p in people.people(conn):
        found[p["id"]] = sorted(r[0] for r in conn.execute(
            "SELECT DISTINCT fl.name FROM faces f JOIN files fl USING (content_id) WHERE f.person_id=?", (p["id"],)))
    assert sorted(found.values()) == [
        ["crew_61.jpg", "koch_closeup.jpg", "koch_meir.jpg", "koch_portrait.jpg"],   # Christina Koch
        ["crew_61.jpg", "koch_meir.jpg", "meir_portrait.jpg"],                      # Jessica Meir
    ]
    crew = conn.execute("SELECT COUNT(*) FROM faces f JOIN files fl USING (content_id) WHERE fl.name='crew_61.jpg'")
    assert crew.fetchone()[0] == 6
    # Each face has a small picture for the People screen.
    fid = conn.execute("SELECT MIN(face_id) FROM faces").fetchone()[0]
    with Image.open(faces_stage.face_path(tmp_path / "data", fid)) as im:
        assert im.size == (160, 160)


@pytest.mark.real_model
@pytest.mark.skipif(not _faces_ready(), reason="set IMAGESORTER_MODELS to a folder with the face models")
def test_real_people_api_and_search_by_name(tmp_path, resolver, conn):
    stage = _library(tmp_path, resolver, conn)
    jobs.run_stage(conn, stage)
    stage.after(conn)
    app = AppServer(tmp_path / "data", resolver_factory=lambda: resolver)
    app.start()
    try:
        def call(path, body=None):
            req = urllib.request.Request(app.url.split("/?")[0] + path, method="POST" if body is not None else "GET",
                                         data=json.dumps(body).encode() if body is not None else None,
                                         headers={"X-Token": app.token, "Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.loads(r.read()) if r.headers.get("Content-Type", "").startswith("application/json") else r.read()

        state = call("/api/people")
        assert state["enabled"] and state["ready"] and len(state["people"]) == 2
        koch = max(state["people"], key=lambda p: p["items"])
        call(f"/api/people/{koch['id']}", {"name": "Christina"})
        assert call(f"/api/people/{koch['id']}")["name"] == "Christina"
        assert call(f"/face/{koch['cover']}")[:4] == b"RIFF"   # a WebP picture
        # Her name is a search word, also without smart search: "Christina" lists her four photos.
        res = call("/api/media?q=Christina")
        assert res["total"] == 4 and res["names"][0]["name"] == "Christina"
        assert call(f"/api/media?person={koch['id']}")["total"] == 4
        # The viewer lists who is in a photo.
        crew = conn.execute("SELECT content_id FROM files WHERE name='crew_61.jpg'").fetchone()[0].split(":")[1]
        detail = call(f"/api/media/{crew}")
        assert len(detail["faces"]) == 6 and any(f["name"] == "Christina" for f in detail["faces"])
        # Not her: this face leaves, the others stay.
        mine = next(f for f in detail["faces"] if f["name"] == "Christina")
        call(f"/api/faces/{mine['face']}", {"not": True})
        assert call(f"/api/people/{koch['id']}")["items"] == 3
    finally:
        app.stop()



@pytest.mark.real_model
@pytest.mark.skipif(not _faces_ready(), reason="set IMAGESORTER_MODELS to a folder with the face models")
def test_real_unnamed_faces_are_blurred_for_claude(tmp_path, resolver, conn):
    """In a picture sent to Claude, only the people with a name stay recognisable."""
    import base64
    import io

    from imagesorter import claude

    stage = _library(tmp_path, resolver, conn)
    jobs.run_stage(conn, stage)
    stage.after(conn)
    app = AppServer(tmp_path / "data", resolver_factory=lambda: resolver)
    koch = max(people.people(conn), key=lambda p: p["items"])["id"]
    with transaction(conn):
        conn.execute("UPDATE persons SET name='Christina' WHERE person_id=?", (koch,))
        set_setting(conn, "claude", "yes")
        set_setting(conn, "claude_pictures", "yes")
        set_setting(conn, "claude_picture_px", "1024")
    crew = conn.execute("SELECT content_id FROM files WHERE name='crew_61.jpg'").fetchone()[0]

    def picture():
        res = claude.call(app, "get_picture", {"id": crew})
        assert not res.is_error, res.content
        return res.content[0]["text"], Image.open(io.BytesIO(base64.b64decode(res.content[1]["data"]))).convert("L")

    def detail(im, box):
        x, y, w, h = box[0] * im.width, box[1] * im.height, box[2] * im.width, box[3] * im.height
        a = np.asarray(im.crop((int(x), int(y), int(x + w), int(y + h))), np.float32)
        return float(np.abs(np.diff(a, axis=1)).mean())

    text, sent = picture()
    assert "5 faces of people without a name blurred" in text
    original = Image.open(DATA / "crew_61.jpg").convert("L").resize(sent.size)
    faces = conn.execute("SELECT x, y, w, h, person_id FROM faces WHERE content_id=?", (crew,)).fetchall()
    assert len(faces) == 6
    for f in faces:
        ratio = detail(sent, tuple(f)[:4]) / detail(original, tuple(f)[:4])
        if f["person_id"] == koch:
            assert ratio > 0.8, ratio      # as sharp as the original (only JPEG in between)
        else:
            assert ratio < 0.35, ratio     # nothing left to recognise

    with transaction(conn):
        set_setting(conn, "claude_blur", "no")
    text, _ = picture()
    assert "blurred" not in text
