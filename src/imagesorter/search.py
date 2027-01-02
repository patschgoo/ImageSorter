"""Smart search: rank the library by how well each item matches a description.

- Pictures: SigLIP 2 vectors (one per photo, one every few seconds per video),
  kept in memory and compared with the search text in one matrix product.
  A video scores with its best moment, and the result says which second.
- Words: file and folder names, cameras, apps, dates and text found in the
  picture give a bonus, so "Rechnung" finds the photographed invoice.
- Names: a named person or a place in the library ("Anna", "Lisbon",
  "Italien") becomes a filter, and the rest of the text ranks the pictures
  ("Anna at the lake").
- Sound: words said in a video (transcripts) and sounds that fit the text
- Seen: the words are in the description of a photo or of a part of a video
  (CLAP) rank videos too, and open them at that second (imagesorter.audiosearch).
- Seen: the words are in the description of a photo or of a part of a video
  (stages/understand.py); a video opens where that part starts.
- Results below the model's own "probably not a match" line are hidden; if
  nothing is left, the closest few are shown and marked as weak.
"""

from __future__ import annotations

import logging
import re
import sqlite3
import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from imagesorter import audiosearch, library, places
from imagesorter.library import fts_term
from imagesorter.ai import models as ai_models
from imagesorter.ai import sounds as ai_sounds
from imagesorter.ai.runtime import get_embedder
from imagesorter.db import setting_bool
from imagesorter.stages.visual import active_model

log = logging.getLogger(__name__)

WORD_BONUS = 0.05      # name, folder, app, date or text in the picture matches every word
SAID_BONUS = 0.10      # the words are said in the video (times the share of words, 1.2 for the exact phrase)
SEEN_BONUS = 0.08      # the description of the photo or a part of the video has the words (times their share)
SEEN_ENOUGH = 0.6      # share of the words a description needs (all of them for one or two words)
SOUND_SCALE = 0.5      # a sound score of HEARD ranks like a picture just at the line; 0.45 like a clear picture
BOTH_BONUS = 0.02      # it looks and sounds like the description
WEAK_SHOWN = 30        # closest results shown when nothing is a clear match
# When the words are found exactly (said in a video, in a name or in a picture's text), a result
# that only looks a little like them must be clearer than usual to be shown with them: "loud and
# clear" found the video moment, then two pictures just over the line that had nothing to do with it.
EXACT_PICTURE_P = 2e-3
# "Find similar": unrelated pictures already score about 0.5 with each other, so
# a fixed line does not work. A result has to stand out from this picture's
# own background: its median score plus SIMILAR_SPREAD robust deviations.
SIMILAR_SPREAD = 2.0
SIMILAR_MIN = 0.5      # never below this, even in a library of near-duplicates
SIMILAR_SMALL = 0.62   # libraries too small to measure a background (under 20 items)
SIMILAR_SHOWN = 300


FILTER_KEYS = ("kind", "source", "year", "person", "place", "city", "area", "country", "when", "bbox", "tag", "from", "to", "md", "fav", "album", "made")
# Words that say nothing about what is in a picture: not looked for in descriptions.
DESCRIPTION_STOP = {"a", "an", "the", "is", "are", "was", "of", "in", "on", "at", "with", "and", "or", "to", "for",
                    "from", "by", "my", "our", "his", "her", "their", "some", "photo", "photos", "picture",
                    "pictures", "video", "videos", "clip", "where", "when", "who", "what", "that", "this",
                    # German, for descriptions written in German
                    "der", "die", "das", "den", "dem", "des", "ein", "eine", "einen", "einem", "einer", "und",
                    "oder", "mit", "im", "am", "auf", "bei", "von", "vom", "zu", "zum", "zur", "ist", "sind",
                    "war", "foto", "fotos", "bild", "bilder", "wo", "wann", "wer", "was", "mein", "meine",
                    "unser", "unsere", "sein", "seine", "ihr", "ihre", "dem", "beim", "aus"}
# Left over when names are taken out ("Anna in Lisbon"): not worth a picture search on their own.
FILLER = {"in", "at", "on", "the", "a", "an", "and", "with", "of", "from", "to", "near", "by", "&",
          "im", "am", "auf", "bei", "beim", "mit", "und", "der", "die", "das", "den", "dem", "von", "vom",
          "zu", "zum", "zur", "aus", "photos", "photo", "pictures", "videos", "fotos", "foto", "bilder", "bild"}


@dataclass
class Names:
    """Names found in a search and what is left of the text."""
    people: list[tuple[int, str]] = field(default_factory=list)
    places: list[tuple[str, str, str]] = field(default_factory=list)   # (kind, id or cc, as typed)
    when: tuple[str, str] | None = None     # ("2023-06", as typed)
    rest: str = ""

    def __bool__(self) -> bool:
        return bool(self.people or self.places or self.when)

    def filters(self) -> dict:
        out: dict = {}
        if self.people:
            out["person"] = tuple(p for p, _ in self.people)
        for kind, value, _ in self.places:
            key, value = places.name_filter(kind, value)
            out[key] = (*out.get(key, ()), value)
        if self.when:
            out["when"] = self.when
        return out

    def labels(self) -> list[dict]:
        return [{"kind": "person", "id": p, "name": n} for p, n in self.people] + \
               [{"kind": k, "id": v, "name": n} for k, v, n in self.places] + \
               ([{"kind": "date", "id": self.when[0], "name": self.when[1]}] if self.when else [])


# "June 2023", "5. Juni 2023", "5 de junio de 2023", "June 5, 2023" in the app's six languages.
_MONTHS = [
    "january|januar|jänner|janvier|enero|gennaio|januari|jan", "february|februar|février|fevrier|febrero|febbraio|februari|feb",
    "march|märz|maerz|mars|marzo|maart|mar", "april|avril|abril|aprile|apr", "may|mai|mayo|maggio|mei",
    "june|juni|juin|junio|giugno|jun", "july|juli|juillet|julio|luglio|jul", "august|août|aout|agosto|augustus|aug",
    "september|septembre|septiembre|settembre|sept|sep", "october|oktober|octobre|octubre|ottobre|oct|okt",
    "november|novembre|noviembre|nov", "december|dezember|décembre|decembre|diciembre|dicembre|dec|dez",
]
_MONTH_NO = {n: i for i, names in enumerate(_MONTHS, 1) for n in names.split("|")}
_DATE = re.compile(
    r"(?:(?P<d1>\d{1,2})(?:\.|er|st|nd|rd|th)?\s+(?:(?:de|of)\s+)?)?"
    rf"(?P<m>{'|'.join(sorted(_MONTH_NO, key=len, reverse=True))})\.?\s+"
    r"(?:(?P<d2>\d{1,2})(?:st|nd|rd|th)?,?\s+)?(?:(?:de|of)\s+)?(?P<y>(?:19|20)\d{2})[,.;:!?]?(?=\s|$)", re.IGNORECASE)


def _date_at(text: str) -> tuple[str, str] | None:
    """A month or day at the start of this text: ("2023-06" or "2023-06-05", the words)."""
    m = _DATE.match(text)
    if m is None:
        return None
    day = m["d1"] or m["d2"]
    if day and not 1 <= int(day) <= 31:
        return None
    return f"{m['y']}-{_MONTH_NO[m['m'].lower()]:02d}" + (f"-{int(day):02d}" if day else ""), m[0].strip(" ,.;:!?")


def split_names(conn: sqlite3.Connection, text: str) -> Names:
    """Take the names of people and places in the library out of a search text."""
    known: dict[str, tuple[str, str, str]] = {}
    try:
        for name, (kind, value) in places.names_in_library(conn).items():
            known[name] = (kind, value, name)
    except OSError:
        log.exception("place names unavailable")
    for r in conn.execute("SELECT person_id, name FROM persons WHERE name IS NOT NULL AND name <> '' AND hidden=0"):
        known[r[1].lower()] = ("person", r[0], r[1])
    out = Names()
    words = text.split()
    rest = []
    i = 0
    while i < len(words):
        date = _date_at(" ".join(words[i:])) if out.when is None else None
        if date:
            out.when = date
            i += len(date[1].split())
            continue
        for n in range(min(4, len(words) - i), 0, -1):
            cand = " ".join(words[i:i + n]).lower().strip(",.;:!?")
            hit = known.get(cand)
            if hit:
                kind, value, label = hit
                if kind == "person":
                    if all(p != value for p, _ in out.people):
                        out.people.append((value, label))
                else:
                    out.places.append((kind, value, " ".join(words[i:i + n]).strip(",.;:!?")))
                i += n
                break
        else:
            rest.append(words[i])
            i += 1
    out.rest = "" if all(w.lower().strip(",.;:!?") in FILLER for w in rest) else " ".join(rest)
    return out


@dataclass
class Hit:
    content_id: str
    score: float
    at: float | None = None        # best second in a video
    why: list[str] = field(default_factory=list)  # "picture", "words", "said", "sound", "person", "place"
    said: str | None = None        # the line where the words are said
    seen: str | None = None        # the description that has the words


class VectorIndex:
    """All vectors of one model in memory. Rows of one item stay together."""

    CHUNK = 65536

    def __init__(self, table: str = "vectors") -> None:
        self.table = table
        self.lock = threading.Lock()
        self.model: str | None = None
        self.signature: tuple | None = None
        self.max_rowid = 0
        self.mat = np.zeros((0, 0), np.float16)
        self.times = np.zeros(0, np.float32)
        self.cids: list[str] = []          # one per item
        self.starts = np.zeros(0, np.int64)  # first row of each item
        self.pos: dict[str, int] = {}

    def __len__(self) -> int:
        return len(self.cids)

    def refresh(self, conn: sqlite3.Connection, model: str) -> None:
        sig = tuple(conn.execute(
            f"SELECT COUNT(*), COALESCE(MAX(rowid), 0) FROM {self.table} WHERE model=?", (model,)
        ).fetchone())
        with self.lock:
            if self.model == model and self.signature == sig:
                return
            if self.model == model and self.signature and sig[0] > self.signature[0] and self._append(conn, model, sig):
                return
            self._load(conn, model, "", ())
            self.model, self.signature = model, sig

    def _rows(self, conn, model: str, extra: str, args: tuple):
        return conn.execute(
            f"SELECT rowid, content_id, t, vec FROM {self.table} WHERE model=? {extra} ORDER BY content_id, t",
            (model, *args),
        ).fetchall()

    def _load(self, conn, model: str, extra: str, args: tuple) -> None:
        rows = self._rows(conn, model, extra, args)
        self.mat, self.times, self.cids, self.starts, self.pos = self._arrays(rows)
        self.max_rowid = max((r[0] for r in rows), default=0)
        log.info("search index: %d items, %d vectors (%s, %s)", len(self.cids), len(rows), self.table, model)

    def _append(self, conn, model: str, sig: tuple) -> bool:
        rows = self._rows(conn, model, "AND rowid > ?", (self.max_rowid,))
        if len(rows) != sig[0] - self.signature[0] or any(r[1] in self.pos for r in rows):
            return False  # something was replaced or removed: reload everything
        mat, times, cids, starts, _ = self._arrays(rows)
        if len(self.mat) and mat.shape[1] != self.mat.shape[1]:
            return False
        base = len(self.mat)
        self.mat = np.concatenate([self.mat, mat]) if len(self.mat) else mat
        self.times = np.concatenate([self.times, times])
        self.starts = np.concatenate([self.starts, starts + base])
        for c in cids:
            self.pos[c] = len(self.cids)
            self.cids.append(c)
        self.max_rowid = max(self.max_rowid, max(r[0] for r in rows))
        self.signature = sig
        return True

    @staticmethod
    def _arrays(rows):
        if not rows:
            return np.zeros((0, 0), np.float16), np.zeros(0, np.float32), [], np.zeros(0, np.int64), {}
        dim = len(rows[0][3]) // 2
        mat = np.frombuffer(b"".join(r[3] for r in rows), dtype=np.float16).reshape(len(rows), dim)
        times = np.array([r[2] for r in rows], dtype=np.float32)
        cids: list[str] = []
        starts: list[int] = []
        for i, r in enumerate(rows):
            if not cids or cids[-1] != r[1]:
                cids.append(r[1])
                starts.append(i)
        return mat, times, cids, np.array(starts, dtype=np.int64), {c: i for i, c in enumerate(cids)}

    def best_where(self, q: np.ndarray, keep) -> dict[str, tuple[float, float]]:
        """Best (score, second) per item among the rows keep(rows, scores) accepts."""
        out: dict[str, tuple[float, float]] = {}
        with self.lock:
            q = q.astype(np.float32)
            for i in range(0, len(self.mat), self.CHUNK):
                rows = self.mat[i:i + self.CHUNK].astype(np.float32)
                s = rows @ q
                for r in np.flatnonzero(keep(rows, s)):
                    row = i + int(r)
                    cid = self.cids[int(np.searchsorted(self.starts, row, side="right")) - 1]
                    if cid not in out or s[r] > out[cid][0]:
                        out[cid] = (float(s[r]), float(self.times[row]))
        return out

    def scores(self, q: np.ndarray) -> np.ndarray:
        out = np.empty(len(self.mat), np.float32)
        for i in range(0, len(self.mat), self.CHUNK):
            out[i:i + self.CHUNK] = self.mat[i:i + self.CHUNK].astype(np.float32) @ q
        return out

    def best_per_item(self, q: np.ndarray):
        """For every item: its best score and the second of that moment (-1 for photos),
        plus the item list and positions these arrays refer to."""
        with self.lock:
            if not len(self.mat):
                return np.zeros(0, np.float32), np.zeros(0, np.float32), [], {}
            s = self.scores(q.astype(np.float32))
            best = np.maximum.reduceat(s, self.starts)
            counts = np.diff(np.append(self.starts, len(s)))
            hit_rows = np.flatnonzero(s == np.repeat(best, counts))
            owner = np.searchsorted(self.starts, hit_rows, side="right") - 1
            _, first = np.unique(owner, return_index=True)
            return best, self.times[hit_rows[first]], self.cids, self.pos

    def vector_of(self, content_id: str, at: float | None) -> np.ndarray | None:
        with self.lock:
            i = self.pos.get(content_id)
            if i is None:
                return None
            a = self.starts[i]
            b = self.starts[i + 1] if i + 1 < len(self.starts) else len(self.mat)
            rows = self.mat[a:b].astype(np.float32)
            if at is not None and b - a > 1:
                return rows[int(np.argmin(np.abs(self.times[a:b] - at)))]
            v = rows.mean(axis=0)
            return v / max(float(np.linalg.norm(v)), 1e-12)


class Search:
    def __init__(self, data_dir: Path) -> None:
        self.data_dir = Path(data_dir)
        self.index = VectorIndex()
        self.sound_index = VectorIndex("sound_vectors")
        self.sound_check = audiosearch.SoundCheck()
        self._qcache: OrderedDict[tuple, np.ndarray] = OrderedDict()
        self._rcache: OrderedDict[tuple, tuple[list[Hit], bool]] = OrderedDict()
        self._lock = threading.Lock()

    # -- state -------------------------------------------------------------------
    def ready(self, conn) -> bool:
        return ai_models.is_ready(self.data_dir, active_model(conn))

    def hearing(self, conn) -> bool:
        """Videos can be found by what is said or heard in them."""
        return bool(conn.execute("SELECT EXISTS (SELECT 1 FROM speech) OR EXISTS (SELECT 1 FROM sound_vectors)").fetchone()[0])

    def describing(self, conn) -> bool:
        """Photos and videos can be found by their description."""
        return bool(conn.execute("SELECT EXISTS (SELECT 1 FROM descriptions)").fetchone()[0])

    def ranks(self, conn) -> bool:
        """A search text gets ranked results (not just a filtered timeline)."""
        return self.ready(conn) or self.hearing(conn) or self.describing(conn)

    def _clap(self, conn):
        if not ai_models.is_ready(self.data_dir, ai_sounds.CLAP):
            return None
        from imagesorter.stages.sounds import get_model

        return get_model(ai_models.model_dir(self.data_dir, ai_sounds.CLAP), gpu=setting_bool(conn, "search_gpu", True))

    def _heard(self, conn, text: str, allowed: set[str]) -> dict[str, tuple[float, float]]:
        """Videos with a sound that fits the text: content id -> (CLAP score, second)."""
        clap = self._clap(conn)
        if clap is None or not audiosearch.sounds_like(text):
            return {}
        self.sound_index.refresh(conn, ai_sounds.CLAP.id)
        if not len(self.sound_index):
            return {}
        key = ("clap", text.lower().strip())
        with self._lock:
            q = self._qcache.get(key)
        if q is None:
            q = clap.embed_texts([ai_sounds.QUERY.format(text.strip())])[0]
            with self._lock:
                self._qcache[key] = q
        found = self.sound_index.best_where(q, lambda rows, _s: self.sound_check.heard(clap, q, rows))
        return {cid: v for cid, v in found.items() if cid in allowed}

    def warm_up(self, conn) -> None:
        """Load the vectors and the text model now, so the first search is quick."""
        spec = active_model(conn)
        if ai_models.is_ready(self.data_dir, spec):
            self.index.refresh(conn, spec.id)
            self._text_vector(conn, spec, "a photo")

    def _text_vector(self, conn, spec, text: str) -> np.ndarray:
        key = (spec.id, text.lower().strip())
        with self._lock:
            if key in self._qcache:
                self._qcache.move_to_end(key)
                return self._qcache[key]
        emb = get_embedder(self.data_dir, spec, gpu=setting_bool(conn, "search_gpu", True))
        v = emb.embed_texts([text])[0]
        with self._lock:
            self._qcache[key] = v
            while len(self._qcache) > 200:
                self._qcache.popitem(last=False)
        return v

    def _allowed(self, conn, filters: dict) -> set[str]:
        where, args = library.filter_sql(filters)
        return {r[0] for r in conn.execute(f"SELECT m.content_id FROM media m WHERE {where}", args)}

    def _word_hits(self, conn, filters: dict, terms: list[str]) -> set[str]:
        if not terms:
            return set()
        where, args = library.filter_sql(filters, terms)
        return {r[0] for r in conn.execute(f"SELECT m.content_id FROM media m WHERE {where}", args)}

    # -- searching ---------------------------------------------------------------
    def find(self, conn, text: str | None = None, like: tuple[str, float | None] | None = None,
             filters: dict | None = None) -> tuple[list[Hit], bool]:
        """Ranked hits and whether they are only weak (closest, not clear matches)."""
        filters = {k: tuple(v) if isinstance(v, list) else v
                   for k, v in (filters or {}).items() if k in FILTER_KEYS and v}
        names = None
        if text and not like:
            names = split_names(conn, text)
            if names:
                filters = {**filters, **names.filters()}
                text = names.rest
        spec = active_model(conn)
        ready = ai_models.is_ready(self.data_dir, spec)
        if ready:
            self.index.refresh(conn, spec.id)
        key = (spec.id, ready, self.index.signature, (text or "").strip().lower(), like, tuple(sorted(filters.items())),
               conn.execute("SELECT COALESCE(MAX(rowid),0) FROM media_text").fetchone()[0], _names_signature(conn),
               _audio_signature(conn))
        with self._lock:
            if key in self._rcache:
                self._rcache.move_to_end(key)
                return self._rcache[key]
        if like:
            result = self._similar(conn, like, filters)
        elif names and not text:
            result = self._only_names(conn, filters, names)
        else:
            result = self._text(conn, spec, ready, text or "", filters)
        with self._lock:
            self._rcache[key] = result
            while len(self._rcache) > 16:
                self._rcache.popitem(last=False)
        return result

    def _text(self, conn, spec, ready: bool, text: str, filters: dict) -> tuple[list[Hit], bool]:
        terms = library.terms_of(text)
        words = self._word_hits(conn, filters, terms)
        hits: dict[str, Hit] = {}
        best = times = None
        cids: list[str] = []
        pos: dict[str, int] = {}
        floor = spec.floor
        allowed: set[str] | None = None
        if ready and len(self.index) and text.strip():
            best, times, cids, pos = self.index.best_per_item(self._text_vector(conn, spec, text))
            allowed = self._allowed(conn, filters)
            for i in np.flatnonzero(best >= floor):
                cid = cids[i]
                if cid in allowed:
                    hits[cid] = Hit(cid, float(best[i]), _moment(times[i]), ["picture"])

        def base(cid: str) -> Hit:
            h = hits.get(cid)
            if h is None:
                i = pos.get(cid) if best is not None else None
                score = max(float(best[i]), floor) if i is not None else floor
                h = hits[cid] = Hit(cid, score, _moment(times[i]) if i is not None else None, [])
            return h

        if text.strip() and self.hearing(conn):
            if allowed is None:
                allowed = self._allowed(conn, filters)
            for cid, sd in audiosearch.said(conn, text, allowed).items():
                h = base(cid)
                h.score += SAID_BONUS * sd.strength
                h.at, h.said = round(sd.at, 2), sd.text
                h.why.append("said")
            for cid, (cos, t) in self._heard(conn, text, allowed).items():
                sound = floor + (cos - ai_sounds.HEARD) * SOUND_SCALE
                h = hits.get(cid)
                if h is None:
                    hits[cid] = Hit(cid, sound, round(t, 2), ["sound"])
                    continue
                if sound > h.score and "said" not in h.why:
                    h.at = round(t, 2)
                h.score = max(h.score, sound) + (BOTH_BONUS if "picture" in h.why else 0.0)
                h.why.append("sound")
        if text.strip() and self.describing(conn):
            if allowed is None:
                allowed = self._allowed(conn, filters)
            for cid, sn in seen(conn, text, allowed).items():
                h = base(cid)
                h.score += SEEN_BONUS * sn.share
                h.seen = sn.text
                if sn.at is not None and "said" not in h.why:
                    h.at = round(sn.at, 2)
                h.why.append("seen")
        for cid in words:
            h = base(cid)
            h.score += WORD_BONUS
            h.why.append("words")
        if any("said" in h.why or "words" in h.why for h in hits.values()):
            bar = spec.cos_for(EXACT_PICTURE_P)
            hits = {cid: h for cid, h in hits.items() if h.why != ["picture"] or h.score >= bar}
        ranked = sorted(hits.values(), key=lambda h: -h.score)
        if ranked or best is None:
            return ranked, False
        allowed = self._allowed(conn, filters)
        order = np.argsort(-best)
        weak = []
        for i in order:
            cid = cids[i]
            if cid in allowed:
                weak.append(Hit(cid, float(best[i]), _moment(times[i]), ["picture"]))
                if len(weak) >= WEAK_SHOWN:
                    break
        return weak, bool(weak)

    def _only_names(self, conn, filters: dict, names: Names) -> tuple[list[Hit], bool]:
        """Just names ("Anna", "Anna in Lisbon"): everything with them, newest first."""
        where, args = library.filter_sql(filters)
        why = (["person"] if names.people else []) + (["place"] if names.places else [])
        rows = conn.execute(
            f"SELECT m.content_id FROM media m WHERE {where} ORDER BY {library.NEWEST_FIRST}", args
        ).fetchall()
        return [Hit(r[0], 1.0, None, list(why)) for r in rows], False

    def understand(self, conn, text: str) -> list[dict]:
        """The people and places a search text was taken to mean, for showing above the results."""
        return split_names(conn, text).labels() if text.strip() else []

    def _similar(self, conn, like: tuple[str, float | None], filters: dict) -> tuple[list[Hit], bool]:
        if not len(self.index):
            return [], False
        cid, at = like
        q = self.index.vector_of(cid, at)
        if q is None:
            return [], False
        best, times, cids, _ = self.index.best_per_item(q)
        allowed = self._allowed(conn, filters)
        floor = similar_floor(best)
        order = np.argsort(-best)
        hits, weak = [], []
        for i in order:
            other = cids[i]
            if other == cid or other not in allowed:
                continue
            hit = Hit(other, float(best[i]), _moment(times[i]), ["picture"])
            if best[i] >= floor and len(hits) < SIMILAR_SHOWN:
                hits.append(hit)
            elif not hits and len(weak) < WEAK_SHOWN:
                weak.append(hit)
            else:
                break
        return (hits, False) if hits else (weak, bool(weak))

    def status(self, conn) -> dict:
        spec = active_model(conn)
        counts = conn.execute(
            "SELECT COUNT(DISTINCT content_id) FROM vectors WHERE model=?", (spec.id,)
        ).fetchone()[0]
        return {"model": spec.id, "ready": ai_models.is_ready(self.data_dir, spec), "items": counts}


def _audio_signature(conn) -> tuple:
    """Changes when lines are written down, sound vectors are added or descriptions written."""
    return tuple(conn.execute(
        "SELECT (SELECT COALESCE(MAX(line_id), 0) || ':' || COUNT(*) FROM speech),"
        " (SELECT COALESCE(MAX(rowid), 0) FROM sound_vectors),"
        " (SELECT COALESCE(MAX(desc_id), 0) || ':' || COUNT(*) FROM descriptions)"
    ).fetchone())


@dataclass
class Seen:
    share: float           # of the search words that the description has
    at: float | None       # where the part starts (None: the whole photo or video)
    text: str


def seen(conn, text: str, allowed: set[str] | None = None) -> dict[str, Seen]:
    """Photos and videos whose description has the words: content id -> best description.

    The descriptions are English and stemmed (Porter), so "dogs" finds "dog" and
    "swimming" finds "swims".
    """
    q = [w for w in dict.fromkeys(re.findall(r"\w+", text.lower())) if w not in DESCRIPTION_STOP and len(w) > 1][:8]
    if not q:
        return {}
    matched: dict[int, int] = {}
    for w in q:
        for (rowid,) in conn.execute("SELECT rowid FROM description_text WHERE description_text MATCH ? LIMIT 5000",
                                     (fts_term(w),)):
            matched[rowid] = matched.get(rowid, 0) + 1
    need = 1.0 if len(q) <= 2 else SEEN_ENOUGH
    good = {rid: n / len(q) for rid, n in matched.items() if n / len(q) >= need}
    if not good:
        return {}
    out: dict[str, Seen] = {}
    ids = list(good)
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        for rid, cid, t0, desc in conn.execute(
                f"SELECT desc_id, content_id, t0, text FROM descriptions WHERE desc_id IN ({','.join('?' * len(chunk))})",
                chunk):
            if allowed is not None and cid not in allowed:
                continue
            share = good[rid]
            best = out.get(cid)
            # The part of a video wins over its whole summary when they match as well (it has a time).
            if best is None or share > best.share or (share == best.share and best.at is None and t0 is not None):
                out[cid] = Seen(share, t0, desc)
    return out


def _names_signature(conn) -> tuple:
    """Changes when faces are grouped, people are named or places are worked out."""
    return tuple(conn.execute(
        "SELECT (SELECT COUNT(*) || ':' || COALESCE(SUM(person_id), 0) FROM faces),"
        " (SELECT COUNT(*) || ':' || COALESCE(group_concat(person_id || '=' || COALESCE(name, '') || hidden), '') FROM persons),"
        " (SELECT COUNT(*) || ':' || COALESCE(SUM(place_id), 0) FROM media_place)"
    ).fetchone())


def similar_floor(scores: np.ndarray) -> float:
    """The score a picture needs to count as similar, measured against all the others."""
    if len(scores) < 20:
        return SIMILAR_SMALL
    med = float(np.median(scores))
    spread = 1.4826 * float(np.median(np.abs(scores - med)))
    return max(SIMILAR_MIN, med + SIMILAR_SPREAD * spread)


def _moment(t: float) -> float | None:
    return None if t < 0 else round(float(t), 2)
