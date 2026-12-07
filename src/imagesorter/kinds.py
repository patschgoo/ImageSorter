"""Kinds for pictures whose file says nothing (most pictures received in a messenger).

stages/origin.py reads what a file itself tells: its name, folder, camera data, Windows' note on
downloads, its shape. A picture someone sent on WhatsApp has lost all of that. Two more ways:

1. **Its twin** (how='twin'): the same picture is in the library with a known kind, for
   example your own camera photo that you sent around, or a screenshot that came back in a
   chat. Look-alikes are found by Clean up's fingerprints (dupes.py, "Look the same"). An
   edit takes the kind of its original (edits.py).
2. **What it looks like** (how='look'): with smart search on, the picture's vector is compared
   with descriptions of camera photos, screenshots and graphics (memes, drawings, charts). Only
   a clear winner counts. Measured on 478 pictures re-saved the way messengers do (154 camera
   photos, 252 web and app screenshots, whole and cropped, 72 memes and graphics): with
   LOOK_MARGIN, 70% got a kind and 98-100% of those were right; the rest stay without one.

A kind set by hand always wins, then what the file says, then these (the view media_kind).
Worked out again whenever the fingerprints, the files' own kinds, the hand-set kinds or the
picture vectors change.
"""

from __future__ import annotations

import base64
import json
import logging
import sqlite3

import numpy as np

from imagesorter.db import data_dir_of, get_setting, set_setting, transaction

log = logging.getLogger(__name__)

LOOK_MARGIN = 0.025      # the best description must beat the next by this much (cosine)

PROMPTS = {
    "camera": ["a photo taken with a camera", "a photograph of people", "a snapshot of a real scene",
               "a photo of a landscape", "a photo of an object", "a photo of food", "a photo of an animal",
               "a photo of a street"],
    "screenshot": ["a screenshot", "a screenshot of a website", "a screenshot of a phone screen",
                   "a screenshot of an app", "a screenshot of a chat", "a screenshot of a map app",
                   "a web page with text and menus", "a user interface"],
    "download": ["a meme with text", "a cartoon", "a drawing", "a diagram", "a chart", "a logo", "an illustration",
                 "clip art", "a comic strip", "a poster with text"],
}
LABEL = {"camera": "a camera photo", "screenshot": "a screenshot", "screen_recording": "a screen recording",
         "download": "a picture from the internet"}
LOOK_WHY = {
    "camera": "Looks like a photo taken with a camera (judged from the picture by smart search).",
    "screenshot": "Looks like a screenshot (judged from the picture by smart search).",
    "download": "Looks like a meme, drawing or graphic from the internet (judged from the picture by smart search).",
}


def _fingerprint(conn: sqlite3.Connection, model: str | None) -> str:
    r = conn.execute(
        "SELECT (SELECT COUNT(*) FROM media_hash), (SELECT COUNT(*) || ':' || COUNT(origin) FROM media_origin),"
        " (SELECT COUNT(*) || ':' || COALESCE(MAX(set_at), 0) FROM origin_hand),"
        " (SELECT COUNT(*) FROM files WHERE status='present'),"
        " (SELECT COUNT(DISTINCT content_id) FROM vectors WHERE model=?),"
        " (SELECT COUNT(*) FROM edit_pairs)", (model or "",)
    ).fetchone()
    return f"v1:{model}:" + ":".join(str(v) for v in r)


def _known(conn: sqlite3.Connection) -> dict[str, str]:
    """What the files or the user say: content_id -> kind (only real kinds)."""
    out = {r[0]: r[1] for r in conn.execute("SELECT content_id, origin FROM media_origin WHERE origin IS NOT NULL")}
    for cid, origin in conn.execute("SELECT content_id, origin FROM origin_hand"):
        if origin:
            out[cid] = origin
        else:
            out.pop(cid, None)
    return out


def _unknown(conn: sqlite3.Connection) -> set[str]:
    return {r[0] for r in conn.execute(
        "SELECT m.content_id FROM media m WHERE m.kind='photo'"
        " AND NOT EXISTS (SELECT 1 FROM media_origin o WHERE o.content_id=m.content_id AND o.origin IS NOT NULL)"
        " AND NOT EXISTS (SELECT 1 FROM origin_hand h WHERE h.content_id=m.content_id)")}


def _name(conn: sqlite3.Connection, cid: str) -> str:
    row = conn.execute("SELECT name FROM files WHERE content_id=? ORDER BY status='present' DESC, file_id LIMIT 1",
                       (cid,)).fetchone()
    return row[0] if row else "another picture"


def from_twins(conn: sqlite3.Connection, unknown: set[str]) -> dict[str, tuple[str, str]]:
    from imagesorter import dupes

    known = _known(conn)
    out: dict[str, tuple[str, str]] = {}
    for g in dupes.find_groups(conn)["similar"]:
        cids = ["c1:" + x for x in g["items"]]
        kinds = {known[c] for c in cids if c in known}
        if len(kinds) != 1:
            continue                     # none known, or the twins disagree
        kind = kinds.pop()
        source = next(c for c in cids if known.get(c) == kind)
        why = f"Looks the same as {_name(conn, source)}, which is {LABEL.get(kind, kind)}."
        for c in cids:
            if c in unknown:
                out[c] = (kind, why)
    # An edit is what its original is (a cropped camera photo is still a camera photo).
    for orig, edited in conn.execute("SELECT original, edited FROM edit_pairs"):
        if edited in unknown and orig in known:
            out[edited] = (known[orig], f"An edit of {_name(conn, orig)}, which is {LABEL.get(known[orig], known[orig])}.")
    return out


def _prompt_vectors(conn: sqlite3.Connection, spec) -> dict[str, np.ndarray] | None:
    """The descriptions' vectors for this model, worked out once and kept in the index."""
    key = f"kind_prompts_{spec.id}"
    stored = get_setting(conn, key)
    if stored:
        try:
            data = json.loads(stored)
            if data.get("prompts") == PROMPTS:
                return {k: np.frombuffer(base64.b64decode(v), dtype=np.float16).astype(np.float32).reshape(len(PROMPTS[k]), -1)
                        for k, v in data["vectors"].items()}
        except (ValueError, KeyError, TypeError):
            pass
    from imagesorter.stages import visual

    try:
        emb = visual.embedder_for(conn)
        vecs = {k: emb.embed_texts(p).astype(np.float32) for k, p in PROMPTS.items()}
    except Exception as e:   # noqa: BLE001 - smart search off or its model not usable: no look-based kinds
        log.info("kinds from the picture skipped: %s", e)
        return None
    with transaction(conn):
        set_setting(conn, key, json.dumps({"prompts": PROMPTS, "vectors": {
            k: base64.b64encode(v.astype(np.float16).tobytes()).decode() for k, v in vecs.items()}}))
    return vecs


def classify(vec: np.ndarray, prompts: dict[str, np.ndarray]) -> str | None:
    """The kind whose best description clearly beats the others, or None."""
    scores = sorted(((float((p @ vec).max()), k) for k, p in prompts.items()), reverse=True)
    if scores[0][0] - scores[1][0] >= LOOK_MARGIN:
        return scores[0][1]
    return None


def from_look(conn: sqlite3.Connection, unknown: set[str], spec) -> dict[str, tuple[str, str]]:
    if not unknown or not conn.execute("SELECT 1 FROM vectors WHERE model=? LIMIT 1", (spec.id,)).fetchone():
        return {}
    prompts = _prompt_vectors(conn, spec)
    if prompts is None:
        return {}
    out: dict[str, tuple[str, str]] = {}
    ids = sorted(unknown)
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        for cid, blob in conn.execute(
                f"SELECT content_id, vec FROM vectors WHERE model=? AND content_id IN ({','.join('?' * len(chunk))})",
                [spec.id, *chunk]):
            vec = np.frombuffer(blob, dtype=np.float16).astype(np.float32)
            vec /= max(float(np.linalg.norm(vec)), 1e-6)
            kind = classify(vec, prompts)
            if kind:
                out[cid] = (kind, LOOK_WHY[kind])
    return out


def update(conn: sqlite3.Connection, force: bool = False) -> dict:
    """Work the guesses out again, if anything they depend on changed."""
    from imagesorter.ai import models as ai_models
    from imagesorter.stages import visual

    spec = visual.active_model(conn)
    ready = ai_models.is_ready(data_dir_of(conn), spec)
    fp = _fingerprint(conn, spec.id if ready else None)
    if not force and get_setting(conn, "kinds_fingerprint") == fp:
        return {"changed": False}
    unknown = _unknown(conn)
    guesses = {c: (k, w, "look") for c, (k, w) in (from_look(conn, unknown, spec) if ready else {}).items()}
    guesses.update({c: (k, w, "twin") for c, (k, w) in from_twins(conn, unknown).items()})   # a twin beats a look
    with transaction(conn):
        conn.execute("DELETE FROM origin_guess")
        conn.executemany("INSERT INTO origin_guess(content_id, origin, why, how) VALUES (?,?,?,?)",
                         [(c, k, w, how) for c, (k, w, how) in guesses.items()])
        set_setting(conn, "kinds_fingerprint", fp)
    by = {"twin": 0, "look": 0}
    for _, _, how in guesses.values():
        by[how] += 1
    log.info("kinds worked out: %d from look-alikes, %d from the picture, %d still unknown",
             by["twin"], by["look"], len(unknown) - len(guesses))
    return {"changed": True, **by}


def then_places(conn: sqlite3.Connection) -> None:
    """After a step: kinds first, then places (screenshots and downloads lend no place)."""
    from imagesorter import places

    update(conn)
    places.update(conn)


HAND = ("camera", "screenshot", "screen_recording", "download", "none")


def set_by_hand(conn: sqlite3.Connection, cids: list[str], origin: str | None, now: float) -> int:
    """origin: a kind, "none" (none of these), or None to let ImageSorter decide again."""
    with transaction(conn):
        if origin is None:
            conn.executemany("DELETE FROM origin_hand WHERE content_id=?", [(c,) for c in cids])
        else:
            conn.executemany("INSERT OR REPLACE INTO origin_hand(content_id, origin, set_at) VALUES (?,?,?)",
                             [(c, None if origin == "none" else origin, now) for c in cids])
    return len(cids)
