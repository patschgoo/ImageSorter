"""Edited photos and videos, and the originals they were made from.

An edit is just another file to the rest of ImageSorter (other bytes, so another content id).
This module finds which file is an edit of which, so that:

- the library shows the edit with its original stacked behind it (library.filter_sql hides an
  original while an edit of it is present), and the viewer switches between them;
- Clean up never offers one of the two as a "Series" or "Look the same" duplicate of the other,
  and has its own tab to keep both, only the edit or only the original;
- stars, albums, a kind and a place set by hand move along: from an original to its edit when the
  pair is first found, and to the new content when a file is edited and saved over itself.

Pairs are found in three ways (how):

1. ``name``: the names editors give, next to the original in the same folder: iPhone's
   ``IMG_E1234`` for ``IMG_1234``, Google Photos' ``-edited`` (and its other languages) and ``~2``,
   Lightroom's and Photoshop's ``-Edit``.
2. ``camera``: the same camera, the same second, the two look alike (fingerprint or smart search,
   so crops count), and exactly one of them was saved by an editing program or changed later
   than it was taken. Bursts and RAW + JPEG pairs from the camera have no such sign.
3. ``trim``: a video whose frames are all in a longer video, in the same order: a trimmed copy.
   Videos re-encoded at full length (sent on, made smaller) are "look the same" instead, for
   Clean up. Both need smart search (its frame vectors).

Worked out again whenever the files, fingerprints or picture vectors change.
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
import time
from collections import defaultdict
from datetime import datetime

import numpy as np

from imagesorter.db import data_dir_of, get_setting, set_setting, transaction
from imagesorter.filenames import MESSAGING_APPS

log = logging.getLogger(__name__)

LOOK_BITS = 16          # fingerprint distance for "the same picture, edited" (colours, light)
LOOK_COSINE = 0.80      # smart-search cosine for the same (crops and filters too)
FRAME_MATCH = 0.90      # a video frame is found in another video at this cosine
FRAME_SHARE = 0.80      # of the shorter video's frames
CANDIDATE_FRAMES = 4    # frames of each video looked for in all others, before comparing all
SAME_LENGTH_S = 1.5     # durations this close (or 3 %): the same video, re-encoded
MAX_STACK = 8           # bigger groups are not one photo and its edits

# -- names ----------------------------------------------------------------------------------------

EDIT_WORDS = ("edited", "bearbeitet", "modifié", "modifie", "editado", "editada", "modificato", "modificata",
              "bewerkt", "redigeret", "redigerad", "redigert", "muokattu", "edytowane", "upraveno", "upravené",
              "szerkesztett", "editat", "düzenlendi")
_NAME_RULES = (
    (re.compile(r"^(IMG_)E(\d{4})$", re.IGNORECASE), lambda m: m.group(1) + m.group(2)),                  # iPhone
    (re.compile(r"^(.+?)[-_ ](?:" + "|".join(EDIT_WORDS) + r")(?:\(\d+\))?$", re.IGNORECASE), lambda m: m.group(1)),   # Google Photos
    (re.compile(r"^(.+?) ?\((?:" + "|".join(EDIT_WORDS) + r")\)$", re.IGNORECASE), lambda m: m.group(1)),
    (re.compile(r"^(.+?)~\d{1,2}$"), lambda m: m.group(1)),                                       # Google Photos on Android
    (re.compile(r"^(.+?)-Edit(?:-\d+)?$", re.IGNORECASE), lambda m: m.group(1)),                           # Lightroom, Photoshop
)


def edit_base(stem: str) -> str | None:
    """The name (without extension) of the original that an edit called `stem` was made from."""
    for rule, base in _NAME_RULES:
        m = rule.match(stem)
        if m:
            return base(m)
    return None


def _split(rel_path: str) -> tuple[str, str]:
    folder, _, name = rel_path.rpartition("/")
    return folder.casefold(), name.rsplit(".", 1)[0] if "." in name else name


# -- signs of editing in the file's own data -------------------------------------------------------

EDITORS = ("lightroom", "photoshop", "snapseed", "gimp", "darktable", "rawtherapee", "affinity", "luminar",
           "capture one", "dxo", "acdsee", "pixelmator", "picasa", "photoscape", "paint.net", "faststone",
           "irfanview", "on1 photo", "silkypix", "polarr", "vsco", "picsart", "lightroom mobile", "photos edit",
           "google photos", "photo editor", "fotos", "photodirector", "canva", "facetune", "luminance")
_SOFTWARE_KEYS = ("Software", "CreatorTool", "HistorySoftwareAgent", "ProcessingSoftware")


def _exif_time(v) -> datetime | None:
    if not isinstance(v, str):
        return None
    try:
        return datetime.strptime(v[:19], "%Y:%m:%d %H:%M:%S")
    except ValueError:
        return None


def edit_sign(exif_json: str | None) -> str | None:
    """Why this file looks edited (the program, or 'changed later'), or None."""
    try:
        tags = json.loads(exif_json) if exif_json else {}
    except ValueError:
        return None
    for key, value in tags.items():
        if key.rsplit(":", 1)[-1] in _SOFTWARE_KEYS and isinstance(value, str):
            low = value.lower()
            for editor in EDITORS:
                if editor in low:
                    return value.strip()[:60]
    taken = _exif_time(tags.get("EXIF:DateTimeOriginal"))
    changed = _exif_time(tags.get("EXIF:ModifyDate")) or _exif_time(tags.get("XMP:ModifyDate"))
    if taken and changed and (changed - taken).total_seconds() >= 60:
        return "changed later"
    return None


# -- finding pairs ---------------------------------------------------------------------------------

def _present(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute(
        """SELECT f.content_id, f.volume_id, f.rel_path, f.name, m.kind, m.taken_local, m.time_source, m.make,
                  m.model, m.width, m.height, m.size, m.duration_s, m.source_app, m.exif_json
           FROM files f JOIN media m USING (content_id) WHERE f.status='present'"""
    ).fetchall()


class _Looks:
    """Do two pictures look alike? Fingerprints, and smart-search vectors where there are some."""

    def __init__(self, conn: sqlite3.Connection, model: str | None) -> None:
        self.conn = conn
        self.model = model
        self._hash: dict[str, int | None] = {}
        self._vec: dict[str, np.ndarray | None] = {}

    def _h(self, cid: str) -> int | None:
        if cid not in self._hash:
            r = self.conn.execute("SELECT dhash FROM media_hash WHERE content_id=?", (cid,)).fetchone()
            self._hash[cid] = (r[0] + (1 << 64) if r[0] < 0 else r[0]) if r else None
        return self._hash[cid]

    def _v(self, cid: str) -> np.ndarray | None:
        if cid not in self._vec:
            r = self.conn.execute("SELECT vec FROM vectors WHERE content_id=? AND model=? AND t<0",
                                  (cid, self.model)).fetchone() if self.model else None
            v = np.frombuffer(r[0], dtype=np.float16).astype(np.float32) if r else None
            self._vec[cid] = v / max(float(np.linalg.norm(v)), 1e-6) if v is not None else None
        return self._vec[cid]

    def alike(self, a: str, b: str) -> bool | None:
        """True or False, or None while neither fingerprints nor vectors are there to tell."""
        answers = []
        ha, hb = self._h(a), self._h(b)
        if ha is not None and hb is not None:
            answers.append(bin(ha ^ hb).count("1") <= LOOK_BITS)
        va, vb = self._v(a), self._v(b)
        if va is not None and vb is not None and va.shape == vb.shape:
            answers.append(float(va @ vb) >= LOOK_COSINE)
        return any(answers) if answers else None

    def closeness(self, a: str, b: str) -> float:
        """Higher is more alike: the cosine, else 1 - the share of fingerprint bits that differ."""
        va, vb = self._v(a), self._v(b)
        if va is not None and vb is not None and va.shape == vb.shape:
            return float(va @ vb)
        ha, hb = self._h(a), self._h(b)
        return 1.0 - bin(ha ^ hb).count("1") / 64 if ha is not None and hb is not None else 0.0


def by_name(rows: list[sqlite3.Row]) -> list[tuple[str, str, str]]:
    """(original, edited, why) from names, in the same folder."""
    where: dict[tuple, set[str]] = defaultdict(set)
    for r in rows:
        folder, stem = _split(r["rel_path"])
        where[(r["volume_id"], folder, stem.casefold())].add(r["content_id"])
    out = []
    for r in rows:
        folder, stem = _split(r["rel_path"])
        base = edit_base(stem)
        if not base:
            continue
        for orig in where.get((r["volume_id"], folder, base.casefold()), ()):
            if orig != r["content_id"]:
                out.append((orig, r["content_id"], f"Its name says it is an edit of {base}."))
    return out


def by_camera(rows: list[sqlite3.Row], looks: _Looks) -> list[tuple[str, str, str]]:
    """(original, edited, why): same camera and second, alike, and only one shows signs of editing."""
    groups: dict[tuple, dict[str, sqlite3.Row]] = defaultdict(dict)
    for r in rows:
        if r["kind"] != "photo" or not (r["make"] or r["model"]) or not r["taken_local"]:
            continue
        if r["time_source"] not in ("exif", "xmp", "quicktime", "other_tag"):
            continue
        groups[(r["make"], r["model"], r["taken_local"][:19])][r["content_id"]] = r
    out = []
    for members in groups.values():
        if not 2 <= len(members) <= MAX_STACK:
            continue
        signs = {cid: edit_sign(r["exif_json"]) for cid, r in members.items()}
        edited = [c for c, s in signs.items() if s]
        plain = [c for c, s in signs.items() if not s]
        if not edited or not plain:
            continue
        for e in edited:
            alike = [o for o in plain if looks.alike(o, e)]
            if not alike:
                continue
            # A burst has more than one photo in that second: the one with the same fraction of a
            # second, else the one most alike.
            exact = [o for o in alike if members[o]["taken_local"] == members[e]["taken_local"]]
            o = max(exact or alike, key=lambda c: looks.closeness(c, e))
            sign = signs[e]
            why = ("Same camera and second as the original, changed later." if sign == "changed later"
                   else f"Same camera and second as the original, saved with {sign}.")
            out.append((o, e, why))
    return out


def _video_frames(conn: sqlite3.Connection, model: str, cids: list[str]) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    out: dict[str, tuple[list, list]] = {}
    for i in range(0, len(cids), 500):
        chunk = cids[i:i + 500]
        for cid, t, blob in conn.execute(
                f"SELECT content_id, t, vec FROM vectors WHERE model=? AND t>=0 AND content_id IN ({','.join('?' * len(chunk))})"
                " ORDER BY content_id, t", [model, *chunk]):
            ts, vs = out.setdefault(cid, ([], []))
            ts.append(t)
            vs.append(np.frombuffer(blob, dtype=np.float16))
    frames = {}
    for cid, (ts, vs) in out.items():
        v = np.stack(vs).astype(np.float32)
        v /= np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-6)
        frames[cid] = (np.array(ts, dtype=np.float32), v)
    return frames


def frames_contained(short: tuple[np.ndarray, np.ndarray], long: tuple[np.ndarray, np.ndarray]) -> bool:
    """Are (nearly) all frames of `short` in `long`, at a steady offset in time?"""
    ts, vs = short
    tl, vl = long
    if len(ts) < 2:
        return False
    sims = vs @ vl.T
    best = sims.argmax(axis=1)
    hit = sims[np.arange(len(ts)), best] >= FRAME_MATCH
    if hit.mean() < FRAME_SHARE or hit.sum() < 2:
        return False
    offsets = tl[best[hit]] - ts[hit]
    spread = float(np.median(np.abs(offsets - np.median(offsets))))
    return spread <= 3.0


def by_frames(conn: sqlite3.Connection, rows: list[sqlite3.Row], model: str | None
              ) -> tuple[list[tuple[str, str, str]], list[tuple[str, str]]]:
    """Videos: (original, trimmed, why) and pairs of the same video re-encoded (look the same)."""
    if not model:
        return [], []
    info = {r["content_id"]: r for r in rows if r["kind"] == "video"}
    frames = _video_frames(conn, model, sorted(info))
    ids = [c for c in sorted(frames) if len(frames[c][0]) >= 2]
    if len(ids) < 2:
        return [], []
    trims, twins = [], []
    for a, b in _candidates(ids, frames):
        da, db = info[a]["duration_s"] or 0.0, info[b]["duration_s"] or 0.0
        if da > db:
            a, b, da, db = b, a, db, da          # a is the shorter one
        if not frames_contained(frames[a], frames[b]):
            continue
        if db - da <= max(SAME_LENGTH_S, 0.03 * db) or info[a]["source_app"] in MESSAGING_APPS:
            twins.append((a, b))                  # the same video again, or one sent on
        else:
            trims.append((b, a, f"Its frames are all in the longer video ({_mmss(da)} of {_mmss(db)})."))
    return trims, twins


def _candidates(ids: list[str], frames: dict) -> set[tuple[str, str]]:
    """Pairs of videos worth comparing: a few frames of one are found in the other."""
    owner = np.concatenate([np.full(len(frames[c][0]), i) for i, c in enumerate(ids)])
    allv = np.concatenate([frames[c][1] for c in ids]).astype(np.float16)
    queries, qowner = [], []
    for i, c in enumerate(ids):
        n = len(frames[c][0])
        for k in sorted({int(round(x)) for x in np.linspace(0, n - 1, min(CANDIDATE_FRAMES, n))}):
            queries.append(frames[c][1][k])
            qowner.append(i)
    q = np.stack(queries).astype(np.float32)
    qowner = np.array(qowner)
    found: set[tuple[int, int]] = set()            # (query, video it is found in)
    for start in range(0, len(allv), 20000):
        sims = q @ allv[start:start + 20000].astype(np.float32).T
        qi, fj = np.nonzero(sims >= FRAME_MATCH)
        found.update(zip(qi.tolist(), owner[start + fj].tolist()))
    hits: dict[tuple[int, int], int] = defaultdict(int)
    for qk, b in found:
        if qowner[qk] != b:
            hits[(int(qowner[qk]), b)] += 1
    out = set()
    for (a, b), n in hits.items():
        if n >= 2 or n >= len(frames[ids[a]][0]):
            out.add((ids[min(a, b)], ids[max(a, b)]))
    return out


def _mmss(s: float) -> str:
    s = int(round(s))
    return f"{s // 60}:{s % 60:02d}"


# -- keeping the pairs -----------------------------------------------------------------------------

def _fingerprint(conn: sqlite3.Connection, model: str | None) -> str:
    r = conn.execute(
        "SELECT (SELECT COUNT(*) || ':' || COALESCE(MAX(updated_at), 0) FROM files WHERE status='present'),"
        " (SELECT COUNT(*) FROM media_hash), (SELECT COUNT(*) FROM media WHERE exif_json IS NOT NULL),"
        " (SELECT COUNT(*) FROM vectors WHERE model=?), (SELECT COUNT(*) FROM edit_replaced)", (model or "",)
    ).fetchone()
    return f"v1:{model}:" + ":".join(str(v) for v in r)


def _model(conn: sqlite3.Connection) -> str | None:
    from imagesorter.ai import models as ai_models
    from imagesorter.stages import visual

    spec = visual.active_model(conn)
    try:
        ready = ai_models.is_ready(data_dir_of(conn), spec)
    except Exception:   # noqa: BLE001 - no index folder (tests): vectors still tell, if there are any
        ready = False
    if ready or conn.execute("SELECT 1 FROM vectors WHERE model=? LIMIT 1", (spec.id,)).fetchone():
        return spec.id
    return None


def find(conn: sqlite3.Connection) -> tuple[list[tuple[str, str, str, str]], list[tuple[str, str]]]:
    """Every (original, edited, how, why), and the re-encoded video pairs."""
    model = _model(conn)
    rows = _present(conn)
    looks = _Looks(conn, model)
    pairs: dict[tuple[str, str], tuple[str, str]] = {}
    for o, e, why in by_name(rows):
        pairs.setdefault((o, e), ("name", why))
    for o, e, why in by_camera(rows, looks):
        pairs.setdefault((o, e), ("camera", why))
    trims, twins = by_frames(conn, rows, model)
    for o, e, why in trims:
        pairs.setdefault((o, e), ("trim", why))
    # Never both ways round, and no stack of more than a few.
    out = []
    for (o, e), (how, why) in sorted(pairs.items()):
        if (e, o) in pairs and (e, o) < (o, e):
            continue
        out.append((o, e, how, why))
    counts: dict[str, int] = defaultdict(int)
    for o, e, _, _ in out:
        counts[o] += 1
    out = [p for p in out if counts[p[0]] < MAX_STACK]
    return out, twins


CARRY = (   # what the user set on a photo: (table, columns besides content_id)
    ("favorites", "added_at"),
    ("album_items", "album_id, added_at"),
    ("origin_hand", "origin, set_at"),
    ("place_manual", "level, place_id, area, region, cc, set_at"),
)


def carry(conn: sqlite3.Connection, old: str, new: str) -> None:
    """Copy stars, albums, a hand-set kind and a hand-set place from `old` to `new` (inside a transaction).
    What `new` already has wins."""
    for table, cols in CARRY:
        conn.execute(f"INSERT OR IGNORE INTO {table}(content_id, {cols}) SELECT ?, {cols} FROM {table} WHERE content_id=?",
                     (new, old))


def _same_moment(conn: sqlite3.Connection, a: str, b: str) -> bool:
    ra, rb = (conn.execute("SELECT make, model, taken_local, time_source FROM media WHERE content_id=?", (c,)).fetchone()
              for c in (a, b))
    if not ra or not rb or not ra["taken_local"] or ra["time_source"] in (None, "mtime"):
        return False
    return (ra["make"], ra["model"], ra["taken_local"][:19]) == (rb["make"], rb["model"], (rb["taken_local"] or "")[:19])


def _carry_replaced(conn: sqlite3.Connection, looks: _Looks) -> int:
    """Files edited and saved over themselves (scanner.py notes them): once the new content is
    read, carry what was set on the old one over, if it is the same picture or moment."""
    done = 0
    for old, new, kind in conn.execute(
            "SELECT r.old, r.new, m.kind FROM edit_replaced r JOIN media m ON m.content_id=r.new").fetchall():
        same = _same_moment(conn, old, new) or (looks.alike(old, new) if kind == "photo" else None)
        if same is None:
            continue                         # not read yet: try again later
        if same:
            carry(conn, old, new)
            done += 1
        conn.execute("DELETE FROM edit_replaced WHERE old=? AND new=?", (old, new))
    return done


def note_replaced(conn: sqlite3.Connection, old: str, new: str) -> None:
    """scanner.py: the file at one path now has other content (inside its transaction)."""
    conn.execute("INSERT OR IGNORE INTO edit_replaced(old, new, at) VALUES (?, ?, ?)", (old, new, time.time()))


def update(conn: sqlite3.Connection, force: bool = False) -> dict:
    """Work the pairs out again, if anything they depend on changed."""
    model = _model(conn)
    fp = _fingerprint(conn, model)
    if not force and get_setting(conn, "edits_fingerprint") == fp:
        return {"changed": False}
    pairs, twins = find(conn)
    looks = _Looks(conn, model)
    with transaction(conn):
        conn.execute("DELETE FROM edit_pairs")
        conn.executemany("INSERT OR IGNORE INTO edit_pairs(original, edited, how, why) VALUES (?,?,?,?)", pairs)
        conn.execute("DELETE FROM video_twins")
        conn.executemany("INSERT OR IGNORE INTO video_twins(a, b) VALUES (?, ?)", twins)
        new = conn.execute("SELECT original, edited FROM edit_pairs EXCEPT SELECT original, edited FROM edit_carried"
                           ).fetchall()
        for o, e in new:
            carry(conn, o, e)
        conn.executemany("INSERT OR IGNORE INTO edit_carried(original, edited) VALUES (?, ?)", [tuple(r) for r in new])
        replaced = _carry_replaced(conn, looks)
        set_setting(conn, "edits_fingerprint", _fingerprint(conn, model))
    by: dict[str, int] = defaultdict(int)
    for p in pairs:
        by[p[2]] += 1
    log.info("edits worked out: %s pairs (%s), %d re-encoded videos, %d carried over, %d saved over",
             len(pairs), dict(by), len(twins), len(new), replaced)
    return {"changed": True, "pairs": len(pairs), "twins": len(twins), **by}


# -- reading them ----------------------------------------------------------------------------------

def stacks(conn: sqlite3.Connection) -> list[dict]:
    """Present stacks: {"edits": [cid, ...], "originals": [cid, ...]}, newest first."""
    rows = conn.execute(
        """SELECT e.original, e.edited FROM edit_pairs e
           WHERE EXISTS (SELECT 1 FROM files f WHERE f.content_id=e.original AND f.status='present')
             AND EXISTS (SELECT 1 FROM files f WHERE f.content_id=e.edited AND f.status='present')"""
    ).fetchall()
    parent: dict[str, str] = {}

    def find_root(x: str) -> str:
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for o, e in rows:
        ra, rb = find_root(o), find_root(e)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)
    originals = {o for o, _ in rows}
    edited = {e for _, e in rows}
    groups: dict[str, list[str]] = defaultdict(list)
    for x in list(parent):
        groups[find_root(x)].append(x)
    out = []
    for members in groups.values():
        out.append({"edits": sorted(c for c in members if c in edited and c not in originals),     # shown
                    "middle": sorted(c for c in members if c in originals and c in edited),       # an edit, edited again
                    "originals": sorted(c for c in members if c in originals and c not in edited)})
    taken = {r[0]: r[1] or "" for r in conn.execute("SELECT content_id, taken_sort FROM media WHERE content_id IN"
                                                     " (SELECT original FROM edit_pairs UNION SELECT edited FROM edit_pairs)")}
    out.sort(key=lambda s: max(taken.get(c, "") for c in s["edits"] + s["originals"]), reverse=True)
    return out


def stack_of(conn: sqlite3.Connection, cid: str) -> list[str]:
    """Every present item in the same stack as `cid` (edits first, then originals), or []."""
    for s in _stack_index(conn).get(cid, []):
        return s
    return []


def _stack_index(conn: sqlite3.Connection) -> dict[str, list[list[str]]]:
    out: dict[str, list[list[str]]] = {}
    for s in stacks(conn):
        members = s["edits"] + s["middle"] + s["originals"]
        for c in members:
            out[c] = [members]
    return out


def versions(conn: sqlite3.Connection, cid: str) -> list[dict] | None:
    """For the viewer: the items of the stack this one is in, each with its role, or None."""
    rows = conn.execute(
        "SELECT original, edited, how, why FROM edit_pairs WHERE original=? OR edited=?", (cid, cid)).fetchall()
    if not rows:
        return None
    members = stack_of(conn, cid)
    if len(members) < 2:
        return None
    originals = {r[0] for r in conn.execute(
        f"SELECT original FROM edit_pairs WHERE original IN ({','.join('?' * len(members))})", members)}
    edited = {r[0]: (r[1], r[2]) for r in conn.execute(
        f"SELECT edited, how, why FROM edit_pairs WHERE edited IN ({','.join('?' * len(members))})", members)}
    out = []
    n_edits = sum(1 for c in members if c in edited)
    k = 0
    for c in members:
        if c in edited:
            k += 1
            role = "edited"
            label = "Edited" if n_edits == 1 else f"Edited {k}"
        else:
            role, label = "original", "Original"
        out.append({"id": c.split(":", 1)[1], "role": role, "label": label,
                    "why": edited[c][1] if c in edited else None, "also_original": c in originals and c in edited})
    return out
