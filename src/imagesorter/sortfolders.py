"""Sort folders: tidy the real folders of a library folder by date, event or place, with a history.

Clean up → Sort folders. The files on the drive are arranged so they make sense without ImageSorter
too (Explorer, a NAS, a USB drive). Three ways to arrange them (LAYOUTS):

- ``event``: 2024/2024-08-02 Riva del Garda/…  trips, days out and parties (events.py) get a folder of
  their own; other photos go by month: 2024/2024-09/…
- ``month``: 2024/2024-09/…
- ``place``: Italy/Riva del Garda/2024/…  (no place: "No place/2024")

and three things to do with them (MODES): ``move`` them inside the library folder itself, ``copy`` them
into a new folder (the library stays as it is), or make a second folder tree of hard ``link``s to the
same files (no extra space; same drive only).

Safety, in the order it happens:

1. A preview (plan) first: nothing is touched until a run is started from it.
2. A run writes every planned move into the index (sort_moves, state 'planned') and into a journal
   file next to the index (sort-history/run-<id>.jsonl, flushed to disk) before the first file moves.
3. Moving is a rename on the same drive: the bytes are never read or written again. A name that is
   taken gets " (2)"; nothing is ever overwritten (on Linux a hard link plus unlink, which fails on a
   taken name, instead of rename, which would replace it). Before each move the file must still have
   the size and time the index has; after it, it must be at the new place with the same size and time.
4. Copying goes to "<name>.imagesorter-part" first, is compared byte for byte with the original, and
   only then gets its name. A copy that fails leaves nothing behind; a full drive stops the run.
5. Files that belong together go to the same folder under the same name: RAW + JPEG, Live Photo
   videos, .xmp/.aae/.thm/.json sidecars, and an edit with its original (edit_pairs).
6. The index follows each move in the same step (files.rel_path), so stars, albums, people and places
   stay: they belong to the content, not to the path.
7. Left alone: the "Phone uploads" folder, ImageSorter's bin folders, folders with a Lightroom,
   Capture One or Apple Photos library in them, files only in the cloud, files changed since the last
   scan. A read-only folder (a NAS share mounted read-only) cannot be moved, only copied.
8. If ImageSorter stops halfway (crash, power cut, drive unplugged), recover() looks at the drive at
   the next start and marks each planned move as done or not done, so undo still works.
9. Every run is kept, with every file. Undo puts back only files that are still exactly where the run
   left them (same size and time); anything moved or changed since is left and listed. Redo does a
   run again. Undoing a copy deletes only copies that are still byte for byte the same as the original.
"""

from __future__ import annotations

import csv
import errno
import filecmp
import io
import json
import logging
import os
import re
import shutil
import sqlite3
import stat
import threading
import time
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from imagesorter import events as events_mod
from imagesorter import power
from imagesorter.db import data_dir_of, get_setting, set_setting, setting_bool, transaction
from imagesorter.filenames import MESSAGING_APPS
from imagesorter.mediatypes import kind_of
from imagesorter.paths import IS_WINDOWS, join_rel, long_path, rel_key, to_rel
from imagesorter.phone import UPLOAD_DIR
from imagesorter.scanner import BIN_MARKER, CLOUD_ONLY, SKIP_DIRS

log = logging.getLogger(__name__)

LAYOUTS = ("event", "month", "place")
MODES = ("move", "copy", "link")
EVENT_KINDS = ("trip", "out", "party")        # events that get a folder of their own
SIDECAR_EXTS = (".xmp", ".aae", ".thm", ".lrv", ".json", ".srt", ".pp3", ".dop")
# A folder holding one of these belongs to another program: it and everything below it is left alone.
MANAGED_SUFFIXES = (".lrcat", ".lrdata", ".cocatalog", ".cosessiondb", ".photoslibrary", ".dtrash")
PART = ".imagesorter-part"
HISTORY_DIR = "sort-history"
COPY_NOTE = "The same file is already in the folder: left where it is (Clean up shows copies)."
KEEP_SETTING = "sort_keep"
KEEP_EVERY_S = 600
MAX_PLAN = 200_000
DEFAULT_WORDS = {"no_date": "No date", "no_place": "No place", "screenshots": "Screenshots", "chats": "Chats"}
_BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}


class SortError(ValueError):
    pass


def safe_name(name: str | None, fallback: str) -> str:
    """A folder or file name Windows, macOS and NAS shares all accept."""
    name = _BAD.sub("_", (name or "").strip()).strip(". ")
    name = re.sub(r"\s+", " ", name)[:80].strip(". ")
    if name.split(".")[0].lower() in _RESERVED:
        name += "_"
    return name or fallback


def _key(path: str) -> str:
    """Compare paths the way the drive does (Windows: case does not count)."""
    return path.casefold() if IS_WINDOWS else path


@dataclass
class Options:
    layout: str = "event"
    mode: str = "move"
    apart: bool = True           # screenshots and chat pictures into their own folders per year
    remove_empty: bool = True    # old folders left empty are removed (and come back on undo)
    rename: bool = False         # files get their date and time as name: 2024-08-03 14.22.10.jpg
    target: str | None = None    # copy / link: the folder the sorted tree goes into
    words: dict = field(default_factory=dict)   # the page's language for "No date" and the like

    @classmethod
    def from_body(cls, body: dict) -> "Options":
        o = cls(layout=str(body.get("layout") or "event"), mode=str(body.get("mode") or "move"),
                apart=bool(body.get("apart", True)), remove_empty=bool(body.get("remove_empty", True)),
                rename=bool(body.get("rename", False)), target=(str(body.get("target") or "").strip() or None))
        words = body.get("words") if isinstance(body.get("words"), dict) else {}
        o.words = {k: safe_name(str(words.get(k) or v), v) for k, v in DEFAULT_WORDS.items()}
        if o.layout not in LAYOUTS:
            raise SortError("Unknown way to sort.")
        if o.mode not in MODES:
            raise SortError("Unknown way to sort.")
        if o.mode == "move":
            o.target = None
        return o

    def to_json(self) -> dict:
        return {"layout": self.layout, "mode": self.mode, "apart": self.apart, "remove_empty": self.remove_empty,
                "rename": self.rename, "target": self.target, "words": self.words}


# -- where things go --------------------------------------------------------------------------------

def _root(conn: sqlite3.Connection, root_id: int) -> sqlite3.Row:
    r = conn.execute("SELECT r.root_id, r.rel_path, r.added_as, v.volume_id, v.last_mount, v.is_online"
                     " FROM roots r JOIN volumes v USING (volume_id) WHERE r.root_id=?", (root_id,)).fetchone()
    if r is None:
        raise SortError("That library folder is not in ImageSorter any more.")
    if not (r["is_online"] and r["last_mount"]):
        raise SortError("The drive of that library folder is not connected.")
    return r


def _event_folders(conn: sqlite3.Connection) -> dict[str, tuple[str, str]]:
    """content id -> (year, "2024-08-02 Riva del Garda") for photos in a trip, day out or party."""
    out: dict[str, tuple[str, str]] = {}
    try:
        found = events_mod.find(conn)
    except Exception:                     # events need several steps; without them: by month
        log.warning("events not available for sorting", exc_info=True)
        return out
    for e in found:
        if e.get("hidden") or e["kind"] not in EVENT_KINDS:
            continue
        start = e["start"][:10]
        name = safe_name(f"{start} {e['title']}", start)
        for cid in e["_items"]:
            out.setdefault(cid, (start[:4], name))
    return out


def _folder(r: sqlite3.Row, o: Options, ev: dict) -> list[str]:
    """The folder (as parts) one photo or video belongs in."""
    w = o.words
    dated = r["time_source"] not in (None, "mtime") and bool(r["taken_sort"])
    year = r["taken_sort"][:4] if dated else None
    special = None
    if o.apart:
        if r["origin"] in ("screenshot", "screen_recording") or r["source_app"] in ("screenshot", "screen_recording"):
            special = w["screenshots"]
        elif r["source_app"] in MESSAGING_APPS:
            special = w["chats"]
    if o.layout == "place":
        if special:
            return [special, year or w["no_date"]]
        if r["country"]:
            town = r["city"] or r["area"] or r["region"]
            return [safe_name(r["country"], w["no_place"]), safe_name(town, "Other"), year or w["no_date"]]
        return [w["no_place"], year or w["no_date"]]
    if not dated:
        return [w["no_date"]]
    if special:
        return [year, special]
    if o.layout == "event" and r["content_id"] in ev:
        y, name = ev[r["content_id"]]
        return [y, name]
    return [year, r["taken_sort"][:7]]


def _new_stem(r: sqlite3.Row) -> str | None:
    """2024-08-03 14.22.10 from when it was taken; None without a real date."""
    t = r["taken_local"] or r["taken_sort"]
    if r["time_source"] in (None, "mtime") or not t or len(t) < 19:
        return None
    return f"{t[:10]} {t[11:13]}.{t[14:16]}.{t[17:19]}"


def _split(name: str) -> tuple[str, str]:
    stem, ext = os.path.splitext(name)
    return stem, ext


class _Dirs:
    """Folder listings, read once each."""

    def __init__(self, mount: str):
        self.mount = mount
        self._cache: dict[str, dict[str, os.DirEntry] | None] = {}

    def entries(self, rel_dir: str) -> dict[str, os.DirEntry] | None:
        k = _key(rel_dir)
        if k not in self._cache:
            try:
                with os.scandir(long_path(join_rel(self.mount, rel_dir))) as it:
                    self._cache[k] = {_key(e.name): e for e in it}
            except OSError:
                self._cache[k] = None
        return self._cache[k]

    def managed(self, rel_dir: str) -> bool:
        ents = self.entries(rel_dir) or {}
        return any(n.endswith(MANAGED_SUFFIXES) or n == _key(BIN_MARKER) for n in ents)


def _left_alone(dirs: _Dirs, root_rel: str, rel_dir: str, memo: dict[str, str | None]) -> str | None:
    """Why a folder is left alone, or None. Looks at the folder and every folder above it up to the root."""
    k = _key(rel_dir)
    if k in memo:
        return memo[k]
    why = None
    inside = rel_dir[len(root_rel):].lstrip("/") if root_rel else rel_dir
    parts = [p for p in inside.split("/") if p]
    if parts and _key(parts[0]) == _key(UPLOAD_DIR):
        why = "The phone upload folder is left alone."
    elif any(p.lower() in SKIP_DIRS or p.startswith(".") for p in parts):
        why = "A system or hidden folder."
    elif dirs.managed(rel_dir):
        why = "Another program keeps its library in this folder (Lightroom, Capture One, Photos)."
    elif rel_dir and _key(rel_dir) != _key(root_rel):
        parent = rel_dir.rsplit("/", 1)[0] if "/" in rel_dir else ""
        why = _left_alone(dirs, root_rel, parent, memo)
    memo[k] = why
    return why


def writable(folder: str) -> bool:
    """Whether files can be made in this folder (a NAS share mounted read-only cannot)."""
    probe = os.path.join(folder, f".imagesorter-probe-{os.getpid()}-{threading.get_ident()}")
    try:
        with open(long_path(probe), "xb"):
            pass
        os.remove(long_path(probe))
        return True
    except OSError:
        return False


def _inside_library(conn: sqlite3.Connection, path: str) -> bool:
    p = _key(os.path.normpath(os.path.abspath(path)))
    for r in conn.execute("SELECT r.rel_path, v.last_mount FROM roots r JOIN volumes v USING (volume_id)"
                          " WHERE v.is_online=1 AND v.last_mount IS NOT NULL"):
        root = _key(os.path.normpath(os.path.abspath(join_rel(r["last_mount"], r["rel_path"]))))
        if p == root or p.startswith(root.rstrip(os.sep) + os.sep):
            return True
    return False


def _can_link(folder: str) -> bool:
    """Try it with an empty file: drives do not say whether they know hard links."""
    a = long_path(os.path.join(folder, f".imagesorter-link-{os.getpid()}-{threading.get_ident()}"))
    b = a + "-2"
    try:
        with open(a, "xb"):
            pass
        os.link(a, b)
        return True
    except OSError:
        return False
    finally:
        for p in (a, b):
            try:
                os.remove(p)
            except OSError:
                pass


def plan(conn: sqlite3.Connection, root_id: int, o: Options, *, since: float | None = None) -> dict:
    """What a run would do, without touching anything. since: only files first seen after it (keep sorted)."""
    root = _root(conn, root_id)
    mount, root_rel = root["last_mount"], root["rel_path"]
    root_abs = join_rel(mount, root_rel)
    if o.mode == "move":
        if not writable(root_abs):
            raise SortError("ImageSorter cannot change files in this folder (it is read-only, for example a NAS "
                            "share mounted read-only). Copy into a new folder instead.")
        base = None
    else:
        if not o.target or not os.path.isabs(o.target):
            raise SortError("Choose the folder to put the sorted files in.")
        base = os.path.normpath(o.target)
        if _inside_library(conn, base):
            raise SortError("Choose a folder outside your library folders, or the files would be in the library twice.")
        os.makedirs(long_path(base), exist_ok=True)
        if not writable(base):
            raise SortError("ImageSorter cannot write into that folder.")
        if o.mode == "link":
            if os.stat(long_path(base)).st_dev != os.stat(long_path(root_abs)).st_dev:
                raise SortError("Links only work on the same drive. Choose a folder on the same drive, or Copy.")
            if not _can_link(base):
                raise SortError("This drive cannot hold links (FAT32 and exFAT drives, some NAS shares). Use Copy instead.")

    prefix = rel_key(root_rel)
    where = "f.volume_id=? AND f.status='present'"
    args: list = [root["volume_id"]]
    if prefix:
        where += " AND (f.rel_key=? OR substr(f.rel_key, 1, ?)=?)"
        args += [prefix, len(prefix) + 1, prefix + "/"]
    if since is not None:              # keep sorted: only what is new and has its date read already
        where += (" AND f.first_seen_at > ? AND EXISTS (SELECT 1 FROM stage_state s WHERE s.content_id=f.content_id"
                  " AND s.stage='metadata' AND s.status IN ('done','failed'))"
                  " AND NOT EXISTS (SELECT 1 FROM sort_moves sm WHERE sm.content_id=f.content_id)")
        args.append(since)
    rows = conn.execute(
        "SELECT f.file_id, f.rel_path, f.name, f.size, f.mtime_ns, f.content_id, m.taken_local, m.taken_sort,"
        " m.time_source, m.source_app, k.origin, mp.country, mp.city, mp.area, mp.region"
        " FROM files f LEFT JOIN media m USING (content_id) LEFT JOIN media_kind k USING (content_id)"
        f" LEFT JOIN media_place mp USING (content_id) WHERE {where} ORDER BY f.rel_key LIMIT ?",
        [*args, MAX_PLAN]).fetchall()
    ev = _event_folders(conn) if o.layout == "event" else {}
    dirs = _Dirs(mount)
    memo: dict[str, str | None] = {}
    skipped: list[dict] = []
    kept_here: dict[str, int] = defaultdict(int)

    # 1. Which files can be sorted at all.
    usable: list[sqlite3.Row] = []
    for r in rows:
        rel_dir = r["rel_path"].rsplit("/", 1)[0] if "/" in r["rel_path"] else ""
        why = _left_alone(dirs, root_rel, rel_dir, memo)
        if why:
            kept_here[why] += 1
            continue
        ent = (dirs.entries(rel_dir) or {}).get(_key(r["name"]))
        try:
            st = ent.stat(follow_symlinks=False) if ent is not None else None
        except OSError:
            st = None
        if st is None:
            skipped.append({"src": r["rel_path"], "note": "Not there any more (it is found again at the next scan)."})
            continue
        if IS_WINDOWS and getattr(st, "st_file_attributes", 0) & CLOUD_ONLY:
            skipped.append({"src": r["rel_path"], "note": "Only in the cloud (OneDrive), not on this PC."})
            continue
        if st.st_size != r["size"] or st.st_mtime_ns != r["mtime_ns"]:
            skipped.append({"src": r["rel_path"], "note": "Changed since the last scan: left where it is."})
            continue
        usable.append(r)

    # 2. Families: files that must stay together (same folder and name stem; an edit and its original).
    parent: dict[int, int] = {r["file_id"]: r["file_id"] for r in usable}

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def join(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)

    by_stem: dict[tuple[str, str], int] = {}
    by_cid: dict[str, list[int]] = defaultdict(list)
    for r in usable:
        d = r["rel_path"].rsplit("/", 1)[0] if "/" in r["rel_path"] else ""
        k = (_key(d), _key(_split(r["name"])[0]))
        if k in by_stem:
            join(by_stem[k], r["file_id"])
        else:
            by_stem[k] = r["file_id"]
        if r["content_id"]:
            by_cid[r["content_id"]].append(r["file_id"])
    edited_of: set[str] = set()
    for orig, edited in conn.execute("SELECT original, edited FROM edit_pairs"):
        if orig in by_cid and edited in by_cid:
            join(by_cid[orig][0], by_cid[edited][0])
            edited_of.add(edited)
    fams: dict[int, list[sqlite3.Row]] = defaultdict(list)
    for r in usable:
        fams[find(r["file_id"])].append(r)

    # 3. Where each family goes, its names, and the sidecars that go with it.
    taken: dict[str, set[str]] = {}              # destination folder -> names taken (planned or on disk)
    moving_out: set[str] = set()                 # source paths that are moving away (move mode)
    for fam in fams.values():
        for r in fam:
            moving_out.add(_key(r["rel_path"]))

    def disk_names(dst_dir: str) -> set[str]:
        if base is None:
            ents = dirs.entries(dst_dir)
            return set(ents or {})
        try:
            return {_key(n) for n in os.listdir(long_path(os.path.join(base, dst_dir.replace("/", os.sep))))}
        except OSError:
            return set()

    # Exact copies stay where they are (Clean up shows them): what is in each folder already, or goes there.
    there: set[tuple[str, str]] = set()
    if base is None:
        there = {(_key(r["rel_path"].rsplit("/", 1)[0] if "/" in r["rel_path"] else ""), r["content_id"])
                 for r in usable if r["content_id"]}

    moves: list[dict] = []
    in_place = dupes = renamed = sidecars = 0
    for fam in sorted(fams.values(), key=lambda f: f[0]["rel_path"]):
        lead = sorted(fam, key=lambda r: (r["content_id"] in edited_of, r["time_source"] in (None, "mtime"),
                                          r["rel_path"]))[0]
        dst_dir = "/".join(safe_name(p, "_") for p in _folder(lead, o, ev) if p)
        if base is None and root_rel:
            dst_dir = f"{root_rel}/{dst_dir}"
        members: list[dict] = []
        for r in fam:
            d = r["rel_path"].rsplit("/", 1)[0] if "/" in r["rel_path"] else ""
            stem, ext = _split(r["name"])
            members.append({"src": r["rel_path"], "dir": d, "stem": stem, "name": r["name"], "cid": r["content_id"],
                            "size": r["size"], "mtime_ns": r["mtime_ns"], "edited": r["content_id"] in edited_of})
            ents = dirs.entries(d) or {}
            for e in ents.values():
                if kind_of(e.name) is not None or not e.name.lower().endswith(SIDECAR_EXTS):
                    continue
                sstem = _key(_split(e.name)[0])
                if sstem in (_key(stem), _key(r["name"])) and not any(m["src"] == f"{d}/{e.name}".lstrip("/")
                                                                        for m in members):
                    try:
                        st = e.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    if not e.is_file(follow_symlinks=False):
                        continue
                    src = f"{d}/{e.name}" if d else e.name
                    if _key(src) in moving_out:
                        continue
                    moving_out.add(_key(src))
                    members.append({"src": src, "dir": d, "stem": stem, "name": e.name, "cid": None,
                                    "size": st.st_size, "mtime_ns": st.st_mtime_ns, "edited": False, "sidecar": True,
                                    "of": r["name"]})
        if base is None:
            files = [m for m in members if m["cid"]]
            if files and all(_key(m["dir"]) != _key(dst_dir) and (_key(dst_dir), m["cid"]) in there for m in files):
                dupes += 1
                skipped.extend({"src": m["src"], "note": COPY_NOTE} for m in files)
                continue
            there.update((_key(dst_dir), m["cid"]) for m in files)
        # New names: the same new stem for the whole family, so pairs and sidecars still match.
        new_stem = _new_stem(lead) if o.rename else None

        def name_for(m: dict, n: int) -> str:
            stem = m["stem"]
            if new_stem:
                stem = new_stem + ("-edited" if m["edited"] else "")
            if n > 1:
                stem = f"{stem} ({n})"
            if m.get("sidecar"):
                rest = m["name"][len(m["stem"]):]          # ".xmp", or ".jpg.xmp"
                return stem + rest
            return stem + _split(m["name"])[1]

        names0 = [name_for(m, 1) for m in members]
        if all(_key(m["dir"]) == _key(dst_dir) and _key(m["name"]) == _key(nm) for m, nm in zip(members, names0)) \
                and base is None:
            in_place += 1
            continue
        tk = taken.setdefault(_key(dst_dir), disk_names(dst_dir))
        if base is None:
            # A file of this family already in the destination folder does not block its own name.
            for m in members:
                if _key(m["dir"]) == _key(dst_dir):
                    tk.discard(_key(m["name"]))
        n = 1
        while True:
            names = [name_for(m, n) for m in members]
            if not any(_key(nm) in tk for nm in names):
                break
            if _same_file_there(base, mount, dst_dir, members, names):
                break
            n += 1
            if n > 999:
                break
        if n > 999:
            skipped.extend({"src": m["src"], "note": "No free name in the folder."} for m in members)
            continue
        if any(_key(nm) in tk for nm in names):          # the very same file is there already
            dupes += 1
            skipped.extend({"src": m["src"], "note": COPY_NOTE} for m in members if not m.get("sidecar"))
            continue
        for nm in names:
            tk.add(_key(nm))
        if n > 1:
            renamed += 1
        for m, nm in zip(members, names):
            dst = f"{dst_dir}/{nm}" if dst_dir else nm
            if base is None and _key(dst) == _key(m["src"]):
                continue
            if m.get("sidecar"):
                sidecars += 1
            moves.append({"src": m["src"], "dst": dst, "cid": m["cid"], "size": m["size"], "mtime_ns": m["mtime_ns"],
                          "note": "; ".join(x for x in ("name taken" if n > 1 else "",
                                                          f"with {m['of']}" if m.get("sidecar") else "") if x)})

    files_moving = sum(1 for m in moves if m["cid"])
    return {
        "root_id": root_id, "volume_id": root["volume_id"], "mount": mount, "root_rel": root_rel,
        "root": root_abs, "options": o.to_json(), "target": base, "since": since,
        "moves": moves, "skipped": skipped,
        "counts": {"move": files_moving, "sidecars": sidecars, "in_place": in_place, "renamed": renamed,
                   "same": dupes, "skipped": len(skipped), "left_alone": sum(kept_here.values()),
                   "bytes": sum(m["size"] for m in moves)},
        "left_alone": [{"why": k, "count": v} for k, v in kept_here.items()],
    }


def _same_file_there(base: str | None, mount: str, dst_dir: str, members: list[dict], names: list[str]) -> bool:
    """Whether every file of the family is already in the destination, byte for byte (a copy made before)."""
    for m, nm in zip(members, names):
        there = os.path.join(base, dst_dir.replace("/", os.sep), nm) if base else join_rel(mount, f"{dst_dir}/{nm}")
        src = join_rel(mount, m["src"])
        try:
            if os.path.getsize(long_path(there)) != m["size"]:
                return False
            if not filecmp.cmp(long_path(src), long_path(there), shallow=False):
                return False
        except OSError:
            return False
    return True


def tree(paths: list[str], root_rel: str, depth: int = 2, limit: int = 40) -> list[dict]:
    """Folders with how many files are in them (and below), `depth` levels below the root."""
    counts: dict[tuple[str, ...], int] = defaultdict(int)
    for p in paths:
        inside = p[len(root_rel):].lstrip("/") if root_rel and _key(p).startswith(_key(root_rel)) else p
        parts = inside.split("/")[:-1]
        for d in range(1, min(depth, len(parts)) + 1):
            counts[tuple(parts[:d])] += 1
        if not parts:
            counts[()] += 1
    out = [{"level": len(k), "name": k[-1] if k else "", "count": v} for k, v in sorted(counts.items(), key=lambda kv: [
        s.casefold() for s in kv[0]])]
    return out[:limit]


def preview(p: dict) -> dict:
    """The plan for the page: counts, folders before and after, and some examples."""
    files = [m for m in p["moves"] if m["cid"]]
    before = tree([m["src"] for m in files], p["root_rel"])
    after = tree([m["dst"] for m in files], p["root_rel"] if p["target"] is None else "")
    step = max(1, len(files) // 6)
    examples = files[::step][:6]
    free = None
    if p["options"]["mode"] == "copy":
        try:
            free = shutil.disk_usage(long_path(p["target"])).free
        except OSError:
            pass
    return {"free": free, "counts": p["counts"], "before": before, "after": after, "left_alone": p["left_alone"],
            "examples": [{"src": _show(p, m["src"], False), "dst": _show(p, m["dst"], True),
                          "with": [_show(p, s["src"], False).rsplit(os.sep, 1)[-1] for s in p["moves"]
                                   if not s["cid"] and (s["note"] or "").endswith(f"with {m['src'].rsplit('/', 1)[-1]}")
                                   and s["src"].rsplit("/", 1)[0] == m["src"].rsplit("/", 1)[0]][:3],
                          "note": m["note"]} for m in examples],
            "skipped": p["skipped"][:50], "root": p["root"], "target": p["target"], "options": p["options"]}


def _show(p: dict, path: str, dst: bool) -> str:
    if dst and p["target"]:
        return os.path.join(p["target"], path.replace("/", os.sep))
    return join_rel(p["mount"], path)


# -- doing it ---------------------------------------------------------------------------------------

def _no_overwrite_move(src: str, dst: str) -> None:
    """Rename src to dst; fails (FileExistsError) rather than replace a file at dst."""
    if IS_WINDOWS:
        os.rename(src, dst)                  # Windows never replaces an existing file with rename
        return
    if os.path.lexists(dst):
        raise FileExistsError(dst)
    try:
        os.link(src, dst)                    # fails on a taken name, unlike rename
    except FileExistsError:
        raise
    except OSError:
        if os.path.lexists(dst):
            raise FileExistsError(dst) from None
        os.rename(src, dst)                  # drives without hard links (FAT, some shares)
        return
    os.unlink(src)


def _remove_file(path: str) -> None:
    """Delete a file, also a read-only one (Windows refuses those)."""
    try:
        os.remove(path)
    except PermissionError:
        mode = os.stat(path).st_mode
        if not IS_WINDOWS or mode & stat.S_IWRITE:
            raise
        os.chmod(path, mode | stat.S_IWRITE)
        try:
            os.remove(path)
        except OSError:
            os.chmod(path, mode)
            raise


def _remove_link(path: str, original: str) -> None:
    """Delete one name of a file. Read-only belongs to the file, so the original gets it back."""
    mode = os.stat(original).st_mode
    try:
        _remove_file(path)
    finally:
        if os.stat(original).st_mode != mode:
            os.chmod(original, mode)


def _copy_checked(src: str, dst: str) -> None:
    part = dst + PART
    try:
        shutil.copyfile(src, part)
        shutil.copystat(src, part)
        if not filecmp.cmp(src, part, shallow=False):
            raise OSError("The copy is not the same as the original.")
        _no_overwrite_move(part, dst)
    except BaseException:
        try:
            _remove_file(part)
        except OSError:
            pass                             # not there, or the drive is gone: undo looks again
        raise


class _Journal:
    """sort-history/run-<id>.jsonl next to the index: every step, flushed to disk before the next one."""

    def __init__(self, data_dir: Path, run_id: int):
        folder = data_dir / HISTORY_DIR
        folder.mkdir(parents=True, exist_ok=True)
        self.path = folder / f"run-{run_id}.jsonl"
        self.fh = open(self.path, "a", encoding="utf-8")

    def write(self, **entry) -> None:
        entry.setdefault("at", round(time.time(), 3))
        self.fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        self.fh.flush()
        try:
            os.fsync(self.fh.fileno())
        except OSError:
            pass

    def write_all(self, entries: list[dict]) -> None:
        """Many lines, flushed to disk once (a line each takes a minute for 20,000 files)."""
        at = round(time.time(), 3)
        self.fh.writelines(json.dumps({**e, "at": at}, ensure_ascii=False) + "\n" for e in entries[:-1])
        if entries:
            self.write(**entries[-1])

    def close(self) -> None:
        self.fh.close()


@dataclass
class _Ctx:
    run: sqlite3.Row
    mount: str
    base: str | None

    def src(self, rel: str) -> str:
        return long_path(join_rel(self.mount, rel))

    def dst(self, rel: str) -> str:
        if self.base is not None:
            return long_path(os.path.join(self.base, rel.replace("/", os.sep)))
        return long_path(join_rel(self.mount, rel))


def _ctx(conn: sqlite3.Connection, run_id: int) -> _Ctx:
    run = conn.execute("SELECT s.*, v.last_mount, v.is_online FROM sort_runs s JOIN volumes v USING (volume_id)"
                       " WHERE s.run_id=?", (run_id,)).fetchone()
    if run is None:
        raise SortError("That run is not in the history.")
    if not (run["is_online"] and run["last_mount"]):
        raise SortError("The drive of that run is not connected.")
    return _Ctx(run, run["last_mount"], run["target"])


def _stat_is(path: str, size: int, mtime_ns: int | None) -> bool:
    try:
        st = os.stat(path, follow_symlinks=False)
    except OSError:
        return False
    return st.st_size == size and (mtime_ns is None or st.st_mtime_ns == mtime_ns)


def _index_moved(conn: sqlite3.Connection, volume_id: int, src: str, dst: str) -> None:
    """The index follows a move: the file's row gets its new path (a stale row there goes)."""
    conn.execute("DELETE FROM files WHERE volume_id=? AND rel_key=? AND status='missing'", (volume_id, rel_key(dst)))
    conn.execute("UPDATE files SET rel_path=?, rel_key=?, name=?, updated_at=? WHERE volume_id=? AND rel_key=?",
                 (to_rel(dst), rel_key(dst), dst.rsplit("/", 1)[-1], time.time(), volume_id, rel_key(src)))


def _make_dirs(ctx: _Ctx, path: str, made: list[str]) -> None:
    """Make the folder of path; remember the ones that were not there (so undo can take them away)."""
    folder = os.path.dirname(path)
    todo = []
    while folder and not os.path.isdir(folder):
        todo.append(folder)
        parent = os.path.dirname(folder)
        if parent == folder:
            break
        folder = parent
    for f in reversed(todo):
        made.append(f)                       # first: a run writes it down before the folder is there
        os.makedirs(f, exist_ok=True)


class _Made(list):
    """The folders a run makes, written down at once: after a crash, undo still knows them."""

    def __init__(self, conn: sqlite3.Connection, run_id: int):
        super().__init__()
        self.conn, self.run_id = conn, run_id

    def append(self, path: str) -> None:
        self.conn.execute("INSERT INTO sort_dirs(run_id, path, what) VALUES (?, ?, 'made')", (self.run_id, path))
        super().append(path)


def _do_one(ctx: _Ctx, mode: str, m: sqlite3.Row, made: list[str]) -> str | None:
    """One planned step forward. None when done, else why not (then nothing changed)."""
    src, dst = ctx.src(m["src"]), ctx.dst(m["dst"])
    if not _stat_is(src, m["size"], m["mtime_ns"]):
        return "Changed or moved since the preview: left where it is."
    if os.path.lexists(dst):
        return "A file with this name appeared in the folder: left where it is."
    _make_dirs(ctx, dst, made)
    if mode == "move":
        _no_overwrite_move(src, dst)
        if not _stat_is(dst, m["size"], m["mtime_ns"]) or os.path.lexists(src):
            raise OSError("The file is not where it should be after the move.")
    elif mode == "copy":
        _copy_checked(src, dst)
    else:
        os.link(src, dst)
    return None


def _undo_one(ctx: _Ctx, mode: str, m: sqlite3.Row, made: list[str]) -> str | None:
    """One step back. None when done, else why it was left."""
    src, dst = ctx.src(m["src"]), ctx.dst(m["dst"])
    if mode == "move":
        if not _stat_is(dst, m["size"], m["mtime_ns"]):
            return "Moved or changed since this run: left where it is now."
        if os.path.lexists(src):
            return "Another file has its old name now: left where it is."
        _make_dirs(ctx, src, made)
        _no_overwrite_move(dst, src)
        return None
    if not os.path.lexists(dst):
        return None                                      # already gone
    if mode == "link":
        try:
            if not os.path.samefile(src, dst):
                return "Not the same file any more: left there."
        except OSError:
            return "The original is not there any more: the link is kept."
        _remove_link(dst, src)
        return None
    try:
        same = os.path.getsize(dst) == m["size"] and filecmp.cmp(src, dst, shallow=False)
    except OSError:
        same = False
    if not same:
        return "The original is gone or the copy was changed: the copy is kept."
    _remove_file(dst)
    return None


def _remove_if_empty(folders: list[str], stop_at: str) -> list[str]:
    """Remove folders (and the ones above them, up to stop_at) that are empty now; returns them."""
    removed = []
    stop = _key(os.path.normpath(stop_at))
    seen: set[str] = set()
    for f in sorted(set(folders), key=lambda p: p.count(os.sep), reverse=True):
        while f and _key(os.path.normpath(f)) != stop and _key(f) not in seen:
            try:
                if os.listdir(f):
                    break                     # looked at again when the next folder in it goes
                os.rmdir(f)
                seen.add(_key(f))
                removed.append(f)
            except OSError:
                break
            parent = os.path.dirname(f)
            if parent == f:
                break
            f = parent
    return removed


def _remove_made(conn: sqlite3.Connection, ctx: _Ctx) -> list[str]:
    """Folders the run made, now empty again, go."""
    made = [r[0] for r in conn.execute("SELECT path FROM sort_dirs WHERE run_id=? AND what='made'", (ctx.run["run_id"],))]
    base = ctx.base if ctx.base is not None else ctx.src(ctx.run["root_rel"])
    return _remove_if_empty([d for d in made if os.path.isdir(d)], base)


def _remove_parts(conn: sqlite3.Connection, ctx: _Ctx) -> None:
    """Half copies of this run that could not be deleted then (the drive went, or a version up to 0.17.1)."""
    if ctx.run["mode"] != "copy":
        return
    for (dst,) in conn.execute("SELECT dst FROM sort_moves WHERE run_id=? AND seq>=0 AND state='skipped'", (ctx.run["run_id"],)):
        part = ctx.dst(dst) + PART
        if os.path.lexists(part):
            try:
                _remove_file(part)
            except OSError:
                log.warning("could not delete %s", part)


def _counts(conn: sqlite3.Connection, run_id: int) -> dict:
    c = {r[0]: r[1] for r in conn.execute(
        "SELECT state, COUNT(*) FROM sort_moves WHERE run_id=? AND content_id IS NOT NULL GROUP BY state", (run_id,))}
    c["renamed"] = conn.execute("SELECT COUNT(*) FROM sort_moves WHERE run_id=? AND content_id IS NOT NULL"
                                " AND note LIKE 'name taken%'", (run_id,)).fetchone()[0]
    c["sidecars"] = conn.execute("SELECT COUNT(*) FROM sort_moves WHERE run_id=? AND content_id IS NULL"
                                 " AND state='done'", (run_id,)).fetchone()[0]
    c["folders_removed"] = conn.execute("SELECT COUNT(*) FROM sort_dirs WHERE run_id=? AND what='removed'",
                                        (run_id,)).fetchone()[0]
    return c


class Sorter:
    """One run, undo or redo at a time, in the background; progress for the page."""

    def __init__(self, db_path: Path, rescan=None):
        self.db_path = Path(db_path)
        self.rescan = rescan                  # called with a root id after a move run (scan to confirm)
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self.state: dict = {"phase": "idle"}
        self._thread: threading.Thread | None = None
        self._begin = threading.Lock()       # held while a run, undo or redo is written down and started

    def recover(self, conn: sqlite3.Connection) -> int:
        """recover(), but never while a run of this app is going on."""
        if not self._begin.acquire(blocking=False):
            return 0
        try:
            return 0 if self.busy() else recover(conn)
        finally:
            self._begin.release()

    def _conn(self) -> sqlite3.Connection:
        from imagesorter.db import connect
        return connect(self.db_path)

    def snapshot(self) -> dict:
        with self._lock:
            return dict(self.state)

    def busy(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def cancel(self) -> None:
        self._stop.set()

    def _set(self, **kw) -> None:
        with self._lock:
            self.state.update(kw)

    def _start(self, phase: str, run_id: int, total: int, target, *args) -> None:
        with self._lock:
            if self._thread and self._thread.is_alive():
                raise SortError("Sorting is busy: wait until it is done.")
            self.state = {"phase": phase, "run_id": run_id, "done": 0, "total": total}
            self._stop.clear()
            self._thread = threading.Thread(target=self._guard, args=(target, run_id, *args), name="sort", daemon=True)
            self._thread.start()

    def _guard(self, fn, run_id: int, *args) -> None:
        try:
            conn = self._conn()
            try:
                awake = setting_bool(conn, "keep_awake", True)
            finally:
                conn.close()
        except Exception:                  # noqa: BLE001 - only whether to keep the PC awake
            awake = True
        try:
            with power.awake(awake):
                fn(run_id, *args)
        except Exception as e:             # noqa: BLE001 - the page gets a plain message; the log has the rest
            log.exception("sort run %s failed", run_id)
            try:
                with self._conn() as conn:
                    recover(conn)
            except Exception:              # noqa: BLE001
                log.exception("sort recovery failed")
            self._set(phase="failed", error=f"Sorting stopped: {e}")

    # -- a new run ----------------------------------------------------------------------------------
    def run(self, conn: sqlite3.Connection, p: dict, *, auto: bool = False, wait: bool = False) -> int:
        """Write the plan into the history and start it."""
        if not p["moves"]:
            raise SortError("Nothing to sort: everything is in place already.")
        with self._begin:
            run_id = self._run(conn, p, auto)
        if wait:
            self._thread.join()
        return run_id

    def _run(self, conn: sqlite3.Connection, p: dict, auto: bool) -> int:
        if self.busy():
            raise SortError("Sorting is busy: wait until it is done.")
        o = p["options"]
        with transaction(conn):
            cur = conn.execute(
                "INSERT INTO sort_runs(started_at, layout, mode, options, root_id, volume_id, root_rel, target, auto,"
                " state, counts) VALUES (?,?,?,?,?,?,?,?,?, 'running', ?)",
                (time.time(), o["layout"], o["mode"], json.dumps(o), p["root_id"], p["volume_id"], p["root_rel"],
                 p["target"], int(auto), json.dumps(p["counts"])))
            run_id = cur.lastrowid
            conn.executemany(
                "INSERT INTO sort_moves(run_id, seq, src, dst, content_id, size, mtime_ns, state, note)"
                " VALUES (?,?,?,?,?,?,?, 'planned', ?)",
                [(run_id, i, m["src"], m["dst"], m["cid"], m["size"], m["mtime_ns"], m["note"] or None)
                 for i, m in enumerate(p["moves"])])
            conn.executemany(
                "INSERT INTO sort_moves(run_id, seq, src, dst, content_id, size, mtime_ns, state, note)"
                " VALUES (?, -1, ?, '', NULL, 0, 0, 'skipped', ?)",
                [(run_id, s["src"], s["note"]) for s in p["skipped"][:5000]])
        j = _Journal(data_dir_of(conn), run_id)
        j.write(op="run", run=run_id, root=p["root"], target=p["target"], options=o)
        j.write_all([{"op": "plan", "seq": i, "src": m["src"], "dst": m["dst"], "size": m["size"]}
                     for i, m in enumerate(p["moves"])])
        j.close()
        self._start("sorting", run_id, len(p["moves"]), self._forward, "running")
        return run_id

    def _forward(self, run_id: int, state_from: str) -> None:
        """Do every planned (or undone, for redo) step of a run."""
        conn = self._conn()
        try:
            ctx = _ctx(conn, run_id)
            mode = ctx.run["mode"]
            want = "planned" if state_from == "running" else "undone"
            todo = conn.execute("SELECT * FROM sort_moves WHERE run_id=? AND state=? AND seq>=0 ORDER BY seq",
                                (run_id, want)).fetchall()
            j = _Journal(data_dir_of(conn), run_id)
            j.write(op="start" if want == "planned" else "redo")
            made = _Made(conn, run_id)
            left_dirs: list[str] = []
            full = False
            for n, m in enumerate(todo, 1):
                if self._stop.is_set():
                    break
                j.write(op="move", seq=m["seq"], src=m["src"], dst=m["dst"])
                try:
                    why = _do_one(ctx, mode, m, made)
                except OSError as e:
                    why = f"Could not {'copy' if mode == 'copy' else 'move'} it: {e.strerror or e}"
                    if os.path.lexists(ctx.dst(m["dst"])) and not os.path.lexists(ctx.src(m["src"])):
                        why = None              # it did move; the check after it was what failed
                    elif e.errno == errno.ENOSPC:
                        why, full = "The drive is full.", True
                with transaction(conn):
                    if why is None:
                        conn.execute("UPDATE sort_moves SET state='done', at=? WHERE move_id=?", (time.time(), m["move_id"]))
                        if mode == "move" and m["content_id"]:
                            _index_moved(conn, ctx.run["volume_id"], m["src"], m["dst"])
                    else:
                        conn.execute("UPDATE sort_moves SET state='skipped', note=?, at=? WHERE move_id=?",
                                     (why, time.time(), m["move_id"]))
                j.write(op="done" if why is None else "skipped", seq=m["seq"], why=why)
                if why is None and mode == "move":
                    left_dirs.append(os.path.dirname(ctx.src(m["src"])))
                self._set(done=n)
                if full:
                    break                       # the rest would fail one by one
            stopped = full or self._stop.is_set()
            with transaction(conn):
                if stopped:
                    conn.execute("UPDATE sort_moves SET state=?, note=? WHERE run_id=? AND state=?",
                                 ("skipped" if want == "planned" else "undone",
                                  None if want != "planned" else "The drive is full." if full
                                  else "Stopped before it was moved.", run_id, want))
            removed: list[str] = []
            if mode == "move" and json.loads(ctx.run["options"]).get("remove_empty", True):
                removed = _remove_if_empty(left_dirs, ctx.src(ctx.run["root_rel"]))
                if removed:
                    with transaction(conn):
                        conn.executemany("INSERT INTO sort_dirs(run_id, path, what) VALUES (?, ?, 'removed')",
                                         [(run_id, d) for d in removed])
            counts = {**_counts(conn, run_id), "full": full}
            with transaction(conn):
                conn.execute("UPDATE sort_runs SET state=?, finished_at=?, undone_at=NULL, counts=? WHERE run_id=?",
                             ("stopped" if stopped else "done", time.time(),
                              json.dumps({**json.loads(ctx.run["counts"] or "{}"), **counts}), run_id))
            j.write(op="finished", stopped=stopped, removed=len(removed))
            j.close()
            self._set(phase="stopped" if stopped else "done", run_id=run_id, counts=counts,
                      undo=False)
            if mode == "move" and self.rescan and ctx.run["root_id"]:
                self.rescan(ctx.run["root_id"])
        finally:
            conn.close()

    # -- undo and redo ------------------------------------------------------------------------------
    def undo(self, conn: sqlite3.Connection, run_id: int, wait: bool = False) -> None:
        with self._begin:
            self._undo(conn, run_id)
        if wait:
            self._thread.join()

    def _undo(self, conn: sqlite3.Connection, run_id: int) -> None:
        if self.busy():
            raise SortError("Sorting is busy: wait until it is done.")
        ctx = _ctx(conn, run_id)
        if ctx.run["state"] not in ("done", "stopped"):
            raise SortError("This run cannot be undone now.")
        total = conn.execute("SELECT COUNT(*) FROM sort_moves WHERE run_id=? AND state='done'", (run_id,)).fetchone()[0]
        conn.execute("UPDATE sort_runs SET state='undoing' WHERE run_id=?", (run_id,))
        self._start("undoing", run_id, total, self._backward)

    def redo(self, conn: sqlite3.Connection, run_id: int, wait: bool = False) -> None:
        with self._begin:
            self._redo(conn, run_id)
        if wait:
            self._thread.join()

    def _redo(self, conn: sqlite3.Connection, run_id: int) -> None:
        if self.busy():
            raise SortError("Sorting is busy: wait until it is done.")
        ctx = _ctx(conn, run_id)
        if ctx.run["state"] != "undone":
            raise SortError("Only an undone run can be done again.")
        total = conn.execute("SELECT COUNT(*) FROM sort_moves WHERE run_id=? AND state='undone'", (run_id,)).fetchone()[0]
        conn.execute("UPDATE sort_runs SET state='redoing' WHERE run_id=?", (run_id,))
        self._start("redoing", run_id, total, self._forward, "redo")

    def _backward(self, run_id: int) -> None:
        conn = self._conn()
        try:
            ctx = _ctx(conn, run_id)
            mode = ctx.run["mode"]
            j = _Journal(data_dir_of(conn), run_id)
            j.write(op="undo")
            # Folders the run removed come back first, so files can go back into them.
            for (path,) in conn.execute("SELECT path FROM sort_dirs WHERE run_id=? AND what='removed'"
                                        " ORDER BY length(path)", (run_id,)).fetchall():
                try:
                    os.makedirs(path, exist_ok=True)
                except OSError:
                    log.warning("could not make %s again", path)
            todo = conn.execute("SELECT * FROM sort_moves WHERE run_id=? AND state='done' ORDER BY seq DESC",
                                (run_id,)).fetchall()
            made: list[str] = []
            kept = 0
            for n, m in enumerate(todo, 1):
                j.write(op="back", seq=m["seq"], src=m["dst"], dst=m["src"])
                try:
                    why = _undo_one(ctx, mode, m, made)
                except OSError as e:
                    why = f"Could not put it back: {e.strerror or e}"
                with transaction(conn):
                    if why is None:
                        conn.execute("UPDATE sort_moves SET state='undone', at=? WHERE move_id=?", (time.time(), m["move_id"]))
                        if mode == "move" and m["content_id"]:
                            _index_moved(conn, ctx.run["volume_id"], m["dst"], m["src"])
                    else:
                        kept += 1
                        conn.execute("UPDATE sort_moves SET note=? WHERE move_id=?", (why, m["move_id"]))
                j.write(op="undone" if why is None else "kept", seq=m["seq"], why=why)
                self._set(done=n)
            _remove_parts(conn, ctx)
            gone = _remove_made(conn, ctx)
            with transaction(conn):
                conn.execute("DELETE FROM sort_dirs WHERE run_id=?", (run_id,))
                conn.execute("UPDATE sort_runs SET state='undone', undone_at=?, counts=? WHERE run_id=?",
                             (time.time(), json.dumps({**json.loads(ctx.run["counts"] or "{}"), **_counts(conn, run_id),
                                                       "kept": kept}), run_id))
            j.write(op="undo finished", kept=kept, folders=len(gone))
            j.close()
            self._set(phase="undone", run_id=run_id, kept=kept)
            if mode == "move" and self.rescan and ctx.run["root_id"]:
                self.rescan(ctx.run["root_id"])
        finally:
            conn.close()


def recover(conn: sqlite3.Connection) -> int:
    """After a crash or power cut: look at the drive and finish the bookkeeping of runs that were cut off."""
    fixed = 0
    for run in conn.execute("SELECT s.*, v.last_mount, v.is_online FROM sort_runs s JOIN volumes v USING (volume_id)"
                            " WHERE s.state IN ('running','undoing','redoing')").fetchall():
        if not (run["is_online"] and run["last_mount"]):
            continue                                       # looked at again when the drive is back
        ctx = _Ctx(run, run["last_mount"], run["target"])
        forward = run["state"] in ("running", "redoing")
        want = {"running": "planned", "redoing": "undone", "undoing": "done"}[run["state"]]
        with transaction(conn):
            for m in conn.execute("SELECT * FROM sort_moves WHERE run_id=? AND state=? AND seq>=0", (run["run_id"], want)).fetchall():
                src, dst = ctx.src(m["src"]), ctx.dst(m["dst"])
                if os.path.lexists(dst + PART):
                    try:
                        _remove_file(dst + PART)
                    except OSError:
                        pass
                if run["mode"] == "move":
                    at_dst = _stat_is(dst, m["size"], m["mtime_ns"]) and not os.path.lexists(src)
                    at_src = os.path.lexists(src)
                else:
                    at_dst = os.path.lexists(dst)
                    at_src = not at_dst
                if forward and at_dst:
                    conn.execute("UPDATE sort_moves SET state='done' WHERE move_id=?", (m["move_id"],))
                    if run["mode"] == "move" and m["content_id"]:
                        _index_moved(conn, run["volume_id"], m["src"], m["dst"])
                elif forward and want == "planned":
                    conn.execute("UPDATE sort_moves SET state='skipped', note='Stopped before it was moved.'"
                                 " WHERE move_id=?", (m["move_id"],))
                elif not forward and at_src and not at_dst:
                    conn.execute("UPDATE sort_moves SET state='undone' WHERE move_id=?", (m["move_id"],))
                    if run["mode"] == "move" and m["content_id"]:
                        _index_moved(conn, run["volume_id"], m["dst"], m["src"])
            left = conn.execute("SELECT COUNT(*) FROM sort_moves WHERE run_id=? AND state='done'", (run["run_id"],)).fetchone()[0]
            state = ("stopped" if run["state"] == "running" else "done") if forward else ("done" if left else "undone")
            if not forward and left:
                state = "done"
            if state == "undone":                          # cut off before its folders went
                _remove_made(conn, ctx)
                conn.execute("DELETE FROM sort_dirs WHERE run_id=?", (run["run_id"],))
            conn.execute("UPDATE sort_runs SET state=?, finished_at=COALESCE(finished_at, ?) WHERE run_id=?",
                         (state, time.time(), run["run_id"]))
        fixed += 1
        log.info("sort run %s was cut off; marked %s", run["run_id"], state)
    return fixed


# -- the history ------------------------------------------------------------------------------------

def _run_dict(r: sqlite3.Row, mount: str | None) -> dict:
    o = json.loads(r["options"] or "{}")
    root = join_rel(mount or "", r["root_rel"]) if mount else r["root_rel"]
    return {"id": r["run_id"], "started_at": r["started_at"], "finished_at": r["finished_at"],
            "undone_at": r["undone_at"], "layout": r["layout"], "mode": r["mode"], "auto": bool(r["auto"]),
            "state": r["state"], "root": root, "target": r["target"], "options": o,
            "counts": json.loads(r["counts"] or "{}")}


def runs(conn: sqlite3.Connection, limit: int = 200) -> list[dict]:
    return [_run_dict(r, r["last_mount"]) for r in conn.execute(
        "SELECT s.*, v.last_mount FROM sort_runs s JOIN volumes v USING (volume_id) ORDER BY s.run_id DESC LIMIT ?",
        (limit,))]


def run_detail(conn: sqlite3.Connection, run_id: int, show: str = "all", offset: int = 0, limit: int = 200) -> dict:
    r = conn.execute("SELECT s.*, v.last_mount FROM sort_runs s JOIN volumes v USING (volume_id) WHERE run_id=?",
                     (run_id,)).fetchone()
    if r is None:
        raise SortError("That run is not in the history.")
    where = {"all": "", "renamed": " AND note LIKE 'name taken%'", "skipped": " AND state='skipped'",
             "kept": " AND state='done' AND note IS NOT NULL AND note NOT LIKE 'name taken%' AND note NOT LIKE 'with %'"
             }.get(show, "")
    rows = conn.execute(f"SELECT * FROM sort_moves WHERE run_id=?{where} ORDER BY seq<0, seq LIMIT ? OFFSET ?",
                        (run_id, limit, offset)).fetchall()
    total = conn.execute(f"SELECT COUNT(*) FROM sort_moves WHERE run_id=?{where}", (run_id,)).fetchone()[0]
    ctx = _Ctx(r, r["last_mount"] or "", r["target"])
    return {"run": _run_dict(r, r["last_mount"]), "total": total,
            "moves": [{"src": join_rel(ctx.mount, m["src"]), "dst": _dst_shown(ctx, m["dst"]) if m["dst"] else None,
                       "state": m["state"], "note": m["note"], "at": m["at"], "sidecar": m["content_id"] is None and m["seq"] >= 0,
                       "id": m["content_id"].split(":", 1)[1] if m["content_id"] else None} for m in rows]}


def _dst_shown(ctx: _Ctx, rel: str) -> str:
    return os.path.join(ctx.base, rel.replace("/", os.sep)) if ctx.base else join_rel(ctx.mount, rel)


def find_file(conn: sqlite3.Connection, text: str, limit: int = 100) -> list[dict]:
    """Where did a file go? Every step of every run whose old or new path has this text in it."""
    text = (text or "").strip()
    if len(text) < 2:
        return []
    pat = "%" + text.replace("\\", "/").replace("%", "\\%").replace("_", "\\_") + "%"
    out = []
    for m in conn.execute(
            "SELECT m.*, s.target, s.state AS run_state, s.mode, v.last_mount FROM sort_moves m JOIN sort_runs s USING (run_id)"
            " JOIN volumes v ON v.volume_id=s.volume_id WHERE m.seq>=0 AND (m.src LIKE ? ESCAPE '\\' OR m.dst LIKE ? ESCAPE '\\')"
            " ORDER BY m.run_id DESC, m.seq LIMIT ?", (pat, pat, limit)):
        ctx = _Ctx(m, m["last_mount"] or "", m["target"])
        out.append({"run": m["run_id"], "src": join_rel(ctx.mount, m["src"]), "dst": _dst_shown(ctx, m["dst"]),
                    "state": m["state"], "note": m["note"], "at": m["at"]})
    return out


def csv_of(conn: sqlite3.Connection, run_id: int) -> str:
    d = run_detail(conn, run_id, limit=10_000_000)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["run", "from", "to", "state", "note", "time"])
    for m in d["moves"]:
        w.writerow([run_id, m["src"], m["dst"] or "", m["state"], m["note"] or "",
                    time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(m["at"])) if m["at"] else ""])
    return buf.getvalue()


# -- keep it sorted ---------------------------------------------------------------------------------

def get_keep(conn: sqlite3.Connection) -> dict | None:
    try:
        v = json.loads(get_setting(conn, KEEP_SETTING) or "null")
    except ValueError:
        return None
    return v if isinstance(v, dict) and v.get("root_id") else None


def set_keep(conn: sqlite3.Connection, root_id: int | None, options: dict | None) -> None:
    set_setting(conn, KEEP_SETTING, json.dumps(
        {"root_id": root_id, "options": options, "since": time.time()} if root_id else None))


def keep_sorted(conn: sqlite3.Connection, sorter: Sorter) -> int | None:
    """Sort what arrived since the last time (only that, never files you placed yourself)."""
    keep = get_keep(conn)
    if not keep or sorter.busy():
        return None
    try:
        o = Options.from_body({**keep["options"], "mode": "move"})
        p = plan(conn, int(keep["root_id"]), o, since=float(keep.get("since") or time.time()))
    except SortError as e:
        log.info("keep sorted: %s", e)
        return None
    # Next time: from the oldest new file whose date is not read yet, else from the newest file.
    waiting = conn.execute(
        "SELECT MIN(f.first_seen_at) FROM files f WHERE f.first_seen_at > ? AND f.status='present' AND NOT EXISTS"
        " (SELECT 1 FROM stage_state s WHERE s.content_id=f.content_id AND s.stage='metadata' AND s.status IN ('done','failed'))",
        (float(keep.get("since") or 0),)).fetchone()[0]
    newest = conn.execute("SELECT MAX(first_seen_at) FROM files").fetchone()[0] or time.time()
    keep["since"] = max(float(keep.get("since") or 0), (waiting - 1e-6) if waiting else newest)
    set_setting(conn, KEEP_SETTING, json.dumps(keep))
    if not p["moves"]:
        return None
    return sorter.run(conn, p, auto=True)
