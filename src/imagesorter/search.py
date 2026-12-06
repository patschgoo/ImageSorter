"""Smart search: rank the library by how well each item matches a description.

- Pictures: SigLIP 2 vectors (one per photo, one every few seconds per video),
  kept in memory and compared with the search text in one matrix product.
  A video scores with its best moment, and the result says which second.
- Words: file and folder names, cameras, apps, dates and text found in the
  picture give a bonus, so "Rechnung" finds the photographed invoice.
- Results below the model's own "probably not a match" line are hidden; if
  nothing is left, the closest few are shown and marked as weak.
"""

from __future__ import annotations

import logging
import sqlite3
import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from imagesorter import library
from imagesorter.ai import models as ai_models
from imagesorter.ai.runtime import get_embedder
from imagesorter.db import setting_bool
from imagesorter.stages.visual import active_model

log = logging.getLogger(__name__)

WORD_BONUS = 0.05      # name, folder, app, date or text in the picture matches every word
WEAK_SHOWN = 30        # closest results shown when nothing is a clear match
# "Find similar": unrelated pictures already score about 0.5 with each other, so
# a fixed line does not work. A result has to stand out from this picture's
# own background: its median score plus SIMILAR_SPREAD robust deviations.
SIMILAR_SPREAD = 2.0
SIMILAR_MIN = 0.5      # never below this, even in a library of near-duplicates
SIMILAR_SMALL = 0.62   # libraries too small to measure a background (under 20 items)
SIMILAR_SHOWN = 300


@dataclass
class Hit:
    content_id: str
    score: float
    at: float | None = None        # best second in a video
    why: list[str] = field(default_factory=list)  # "picture", "words"


class VectorIndex:
    """All vectors of one model in memory. Rows of one item stay together."""

    CHUNK = 65536

    def __init__(self) -> None:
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
            "SELECT COUNT(*), COALESCE(MAX(rowid), 0) FROM vectors WHERE model=?", (model,)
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
            f"SELECT rowid, content_id, t, vec FROM vectors WHERE model=? {extra} ORDER BY content_id, t",
            (model, *args),
        ).fetchall()

    def _load(self, conn, model: str, extra: str, args: tuple) -> None:
        rows = self._rows(conn, model, extra, args)
        self.mat, self.times, self.cids, self.starts, self.pos = self._arrays(rows)
        self.max_rowid = max((r[0] for r in rows), default=0)
        log.info("search index: %d items, %d vectors (%s)", len(self.cids), len(rows), model)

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
        self._qcache: OrderedDict[tuple, np.ndarray] = OrderedDict()
        self._rcache: OrderedDict[tuple, tuple[list[Hit], bool]] = OrderedDict()
        self._lock = threading.Lock()

    # -- state -------------------------------------------------------------------
    def ready(self, conn) -> bool:
        return ai_models.is_ready(self.data_dir, active_model(conn))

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
        filters = {k: v for k, v in (filters or {}).items() if k in ("kind", "source", "year") and v}
        spec = active_model(conn)
        ready = ai_models.is_ready(self.data_dir, spec)
        if ready:
            self.index.refresh(conn, spec.id)
        key = (spec.id, ready, self.index.signature, (text or "").strip().lower(), like, tuple(sorted(filters.items())),
               conn.execute("SELECT COALESCE(MAX(rowid),0) FROM media_text").fetchone()[0])
        with self._lock:
            if key in self._rcache:
                self._rcache.move_to_end(key)
                return self._rcache[key]
        result = self._similar(conn, like, filters) if like else self._text(conn, spec, ready, text or "", filters)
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
        if ready and len(self.index) and text.strip():
            best, times, cids, pos = self.index.best_per_item(self._text_vector(conn, spec, text))
            allowed = self._allowed(conn, filters)
            floor = spec.floor
            for i in np.flatnonzero(best >= floor):
                cid = cids[i]
                if cid in allowed:
                    hits[cid] = Hit(cid, float(best[i]), _moment(times[i]), ["picture"])
        for cid in words:
            h = hits.get(cid)
            if h is None:
                i = pos.get(cid) if best is not None else None
                base = max(float(best[i]), spec.floor) if i is not None else spec.floor
                at = _moment(times[i]) if i is not None else None
                h = hits[cid] = Hit(cid, base, at, [])
            h.score += WORD_BONUS
            h.why.append("words")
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


def similar_floor(scores: np.ndarray) -> float:
    """The score a picture needs to count as similar, measured against all the others."""
    if len(scores) < 20:
        return SIMILAR_SMALL
    med = float(np.median(scores))
    spread = 1.4826 * float(np.median(np.abs(scores - med)))
    return max(SIMILAR_MIN, med + SIMILAR_SPREAD * spread)


def _moment(t: float) -> float | None:
    return None if t < 0 else round(float(t), 2)
