"""XMP sidecars: what ImageSorter knows about a photo, in a small file next to it.

Settings → XMP sidecars (off at first). Lightroom, digiKam, darktable, Capture One and most other photo
programs read these files, so stars, albums, people and places from ImageSorter show up there too, and
stay with the photos without ImageSorter (Sort folders moves sidecars along with their photo).

What goes in (each can be left out in Settings):

- stars: a favourite gets 5 stars (xmp:Rating)
- albums, people and places: keywords, flat (dc:subject) and as a tree ("Albums|Holiday",
  "People|Mia", "Places|Italy|Rome") for Lightroom (lr:hierarchicalSubject) and digiKam
  (digiKam:TagsList); places also as City, State, Country and country code (photoshop:, Iptc4xmpCore:)
- named faces as face regions (mwg-rs:Regions), which Lightroom and digiKam show as people
- dates and positions ImageSorter worked out: the date when it came from the file name, the photos
  around it or a camera clock fix, and the position from a GPS log (never when the file has its own)
- descriptions and their tags (off at first)

The photos themselves are never written to: only the sidecar. Its name: "IMG_1234.xmp" for camera RAW
files (as Lightroom and Capture One expect it), "IMG_1234.JPG.xmp" for everything else (digiKam,
darktable), so a RAW and its JPEG never share one.

Safe with other programs:

- A sidecar that ImageSorter made, and that nothing changed since (same size and time), is written anew.
- Any other sidecar (from Lightroom, or one of ours that digiKam changed) is edited with ExifTool, which
  keeps everything else in it, and only ImageSorter's own values change: a value is changed or removed
  only while it is still what ImageSorter put there. What you changed in another program stays.
- A photo with nothing to say gets no sidecar.
- "Remove" takes ImageSorter's values out again, and deletes the sidecars it made that nothing else
  changed.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import sqlite3
import subprocess
import tempfile
import threading
import time
from collections import defaultdict
from contextlib import closing
from xml.sax.saxutils import escape, quoteattr

from imagesorter import tools
from imagesorter.db import connect, get_setting, set_setting, setting_bool, transaction
from imagesorter.mediatypes import RAW_EXTS
from imagesorter.paths import join_rel, long_path

log = logging.getLogger(__name__)

SETTING = "xmp_sidecars"
WHAT_SETTING = "xmp_what"
WHAT = ("stars", "albums", "people", "places", "dates", "descriptions")
WHAT_DEFAULT = ("stars", "albums", "people", "places", "dates")
EVERY_S = 300
BATCH = 200
TMP = ".imagesorter-tmp"
DATE_SOURCES = ("filename", "filename_date", "nearby")    # dates worked out by ImageSorter
SCALARS = ("rating", "city", "state", "country", "cc", "gps", "date", "desc")
LISTS = ("subject", "hier", "tagslist")

# ExifTool's name for each value, for reading and changing a sidecar another program made.
TAGS = {
    "rating": "XMP-xmp:Rating", "city": "XMP-photoshop:City", "state": "XMP-photoshop:State",
    "country": "XMP-photoshop:Country", "cc": "XMP-iptcCore:CountryCode", "date": "XMP-exif:DateTimeOriginal",
    "desc": "XMP-dc:Description", "subject": "XMP-dc:Subject", "hier": "XMP-lr:HierarchicalSubject",
    "tagslist": "XMP-digiKam:TagsList",
}
GPS_TAGS = ("XMP-exif:GPSLatitude", "XMP-exif:GPSLongitude")


def what_of(conn: sqlite3.Connection) -> tuple[str, ...]:
    try:
        v = json.loads(get_setting(conn, WHAT_SETTING) or "null")
    except ValueError:
        v = None
    if not isinstance(v, list):
        return WHAT_DEFAULT
    return tuple(w for w in WHAT if w in v)


def set_what(conn: sqlite3.Connection, what: list[str]) -> None:
    set_setting(conn, WHAT_SETTING, json.dumps([w for w in WHAT if w in what]))


def sidecar_name(name: str, raw_twin: bool = False) -> str:
    """IMG_1234.CR2 → IMG_1234.xmp; IMG_1234.JPG → IMG_1234.JPG.xmp. raw_twin: another RAW file in the same
    folder has the same stem (IMG_1234.CR2 and IMG_1234.DNG), so this one keeps its extension."""
    stem, ext = os.path.splitext(name)
    if ext.lower() in RAW_EXTS and not raw_twin:
        return stem + ".xmp"
    return name + ".xmp"


def _clean(text: str | None) -> str:
    return " ".join(str(text or "").split())


def _tree(part: str, sep: str) -> str:
    return _clean(part).replace(sep, "-")


# -- what each photo should say ---------------------------------------------------------------------

def desired(conn: sqlite3.Connection, what: tuple[str, ...], cids: set[str] | None = None) -> dict[str, dict]:
    """{content_id: values} for the files' contents; a content with nothing to say is left out."""
    out: dict[str, dict] = defaultdict(lambda: {k: [] for k in LISTS})

    def keyword(cid: str, flat: str, *path: str) -> None:
        d = out[cid]
        if flat and flat not in d["subject"]:
            d["subject"].append(flat)
        h = "|".join(_tree(p, "|") for p in path)
        t = "/".join(_tree(p, "/") for p in path)
        if h not in d["hier"]:
            d["hier"].append(h)
        if t not in d["tagslist"]:
            d["tagslist"].append(t)

    def want(cid: str) -> bool:
        return cids is None or cid in cids

    if "stars" in what:
        for (cid,) in conn.execute("SELECT content_id FROM favorites"):
            if want(cid):
                out[cid]["rating"] = 5
    if "albums" in what:
        for cid, name in conn.execute("SELECT i.content_id, a.name FROM album_items i JOIN albums a USING (album_id)"
                                      " ORDER BY a.name COLLATE NOCASE"):
            if want(cid) and _clean(name):
                keyword(cid, _clean(name), "Albums", name)
    if "people" in what:
        dims = {}
        for r in conn.execute(
                "SELECT f.content_id, f.t, f.x, f.y, f.w, f.h, p.name, m.kind, m.width, m.height FROM faces f"
                " JOIN persons p USING (person_id) JOIN media m ON m.content_id=f.content_id"
                " WHERE p.hidden=0 AND p.name IS NOT NULL AND trim(p.name) <> '' ORDER BY p.name COLLATE NOCASE"):
            cid = r[0]
            if not want(cid):
                continue
            name = _clean(r[6])
            keyword(cid, name, "People", name)
            if r[7] == "photo" and r[1] < 0 and r[8] and r[9]:
                regions = out[cid].setdefault("regions", [])
                if not any(g["name"] == name for g in regions):
                    regions.append({"name": name, "x": round(r[2] + r[4] / 2, 5), "y": round(r[3] + r[5] / 2, 5),
                                    "w": round(r[4], 5), "h": round(r[5], 5)})
                dims[cid] = [int(r[8]), int(r[9])]
        for cid, wh in dims.items():
            out[cid]["dims"] = wh
    if "places" in what:
        for r in conn.execute(
                "SELECT p.content_id, p.how, p.level, p.lat, p.lon, p.city, p.area, p.region, p.country, p.cc,"
                " m.gps_lat FROM media_place p JOIN media m USING (content_id) WHERE p.how <> 'none'"):
            cid = r[0]
            if not want(cid):
                continue
            d = out[cid]
            city, area, region, country, cc = (_clean(x) or None for x in r[5:10])
            if city and r[2] in ("point", "town"):
                d["city"] = city
            if region and r[2] in ("point", "town", "area", "region"):
                d["state"] = region
            if country:
                d["country"] = country
            if cc:
                d["cc"] = cc.upper()
            place = city if r[2] in ("point", "town") and city else area if area and r[2] != "country" else None
            if country:
                keyword(cid, country, "Places", country)
                if place:
                    keyword(cid, place, "Places", country, place)
            if r[1] == "log" and r[2] == "point" and r[3] is not None and r[10] is None:
                d["gps"] = f"{r[3]:.6f},{r[4]:.6f}"      # from a GPS log, for a file without a position of its own
    if "dates" in what:
        marks = ",".join("?" * len(DATE_SOURCES))
        for r in conn.execute(
                "SELECT m.content_id, m.taken_local, m.tz_offset_min FROM media m WHERE m.taken_local IS NOT NULL"
                f" AND (m.time_source IN ({marks}) OR EXISTS (SELECT 1 FROM time_fix t WHERE t.content_id=m.content_id))",
                DATE_SOURCES):
            if want(r[0]):
                out[r[0]]["date"] = _xmp_date(r[1], r[2])
    if "descriptions" in what:
        for cid, text, tags in conn.execute(
                "SELECT d.content_id, d.text, d.tags FROM descriptions d WHERE d.desc_id = (SELECT d2.desc_id FROM"
                " descriptions d2 WHERE d2.content_id=d.content_id ORDER BY d2.t0 IS NOT NULL, d2.t0 LIMIT 1)"):
            if not want(cid):
                continue
            if _clean(text):
                out[cid]["desc"] = _clean(text)
        for cid, tag in conn.execute("SELECT content_id, tag FROM media_tags ORDER BY tag"):
            if want(cid) and _clean(tag):
                keyword(cid, _clean(tag), "Tags", tag)
    return {cid: dict(d) for cid, d in out.items() if _says_something(d)}


def _says_something(d: dict) -> bool:
    return any(d.get(k) for k in (*SCALARS, *LISTS, "regions"))


def _xmp_date(local: str, off: int | None) -> str:
    """2024-05-01T10:00:00 (+120) → 2024:05:01 10:00:00+02:00 (ExifTool's way, also how it is compared)."""
    s = local[:19].replace("T", " ")
    s = s[:10].replace("-", ":") + s[10:]
    if off is not None:
        s += f"{'+' if off >= 0 else '-'}{abs(off) // 60:02d}:{abs(off) % 60:02d}"
    return s


def _norm(key: str, value) -> str | None:
    """A value as it is compared: what ImageSorter wrote with what is in the file now."""
    if value is None or value == "" or value == []:
        return None
    if key == "rating":
        try:
            return str(int(float(value)))
        except (TypeError, ValueError):
            return str(value)
    if key == "date":
        s = str(value).strip().replace("T", " ")
        if len(s) >= 10 and s[4] == "-":
            s = s[:10].replace("-", ":") + s[10:]
        return s.replace("Z", "+00:00")
    if key == "gps":
        try:
            lat, lon = (float(x) for x in str(value).split(","))
            return f"{lat:.5f},{lon:.5f}"
        except ValueError:
            return str(value)
    return _clean(value)


# -- the sidecar file -------------------------------------------------------------------------------

NS = {
    "x": "adobe:ns:meta/", "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
    "xmp": "http://ns.adobe.com/xap/1.0/", "dc": "http://purl.org/dc/elements/1.1/",
    "lr": "http://ns.adobe.com/lightroom/1.0/", "digiKam": "http://www.digikam.org/ns/1.0/",
    "photoshop": "http://ns.adobe.com/photoshop/1.0/", "Iptc4xmpCore": "http://iptc.org/std/Iptc4xmpCore/1.0/xmlns/",
    "exif": "http://ns.adobe.com/exif/1.0/", "mwg-rs": "http://www.metadataworkinggroup.com/schemas/regions/",
    "stDim": "http://ns.adobe.com/xap/1.0/sType/Dimensions#", "stArea": "http://ns.adobe.com/xmp/sType/Area#",
}


def _gps_xmp(value: float, pos: str, neg: str) -> str:
    """48.1371 → "48,8.226000N" (XMP's own way of writing a GPS position)."""
    a = abs(value)
    d = int(a)
    return f"{d},{(a - d) * 60:.6f}{pos if value >= 0 else neg}"


def xml_of(d: dict) -> str:
    """A whole sidecar with these values (for a sidecar ImageSorter makes)."""
    attrs = []
    if d.get("rating"):
        attrs.append(f"xmp:Rating={quoteattr(str(d['rating']))}")
    for key, tag in (("city", "photoshop:City"), ("state", "photoshop:State"), ("country", "photoshop:Country"),
                     ("cc", "Iptc4xmpCore:CountryCode")):
        if d.get(key):
            attrs.append(f"{tag}={quoteattr(d[key])}")
    if d.get("date"):
        s = d["date"]
        iso = s[:10].replace(":", "-") + "T" + s[11:]
        attrs.append(f"exif:DateTimeOriginal={quoteattr(iso)}")
        attrs.append(f"photoshop:DateCreated={quoteattr(iso)}")
    if d.get("gps"):
        lat, lon = (float(x) for x in d["gps"].split(","))
        attrs.append(f"exif:GPSLatitude={quoteattr(_gps_xmp(lat, 'N', 'S'))}")
        attrs.append(f"exif:GPSLongitude={quoteattr(_gps_xmp(lon, 'E', 'W'))}")
        attrs.append('exif:GPSVersionID="2.3.0.0"')
    ns = "".join(f"\n    xmlns:{k}={quoteattr(v)}" for k, v in NS.items() if k not in ("x", "rdf"))
    body = []

    def bag(tag: str, items: list[str], kind: str = "Bag") -> None:
        if items:
            lis = "".join(f"\n     <rdf:li>{escape(i)}</rdf:li>" for i in items)
            body.append(f"   <{tag}>\n    <rdf:{kind}>{lis}\n    </rdf:{kind}>\n   </{tag}>")

    if d.get("desc"):
        body.append(f'   <dc:description>\n    <rdf:Alt>\n     <rdf:li xml:lang="x-default">{escape(d["desc"])}'
                    "</rdf:li>\n    </rdf:Alt>\n   </dc:description>")
    bag("dc:subject", d.get("subject") or [])
    bag("lr:hierarchicalSubject", d.get("hier") or [])
    bag("digiKam:TagsList", d.get("tagslist") or [], "Seq")
    if d.get("regions") and d.get("dims"):
        w, h = d["dims"]
        lis = "".join(
            f'\n       <rdf:li>\n        <rdf:Description mwg-rs:Name={quoteattr(g["name"])} mwg-rs:Type="Face">'
            f'\n         <mwg-rs:Area stArea:x="{g["x"]}" stArea:y="{g["y"]}" stArea:w="{g["w"]}" stArea:h="{g["h"]}"'
            ' stArea:unit="normalized"/>\n        </rdf:Description>\n       </rdf:li>' for g in d["regions"])
        body.append(f'   <mwg-rs:Regions rdf:parseType="Resource">\n    <mwg-rs:AppliedToDimensions stDim:w="{w}"'
                    f' stDim:h="{h}" stDim:unit="pixel"/>\n    <mwg-rs:RegionList>\n     <rdf:Bag>{lis}\n     </rdf:Bag>'
                    "\n    </mwg-rs:RegionList>\n   </mwg-rs:Regions>")
    a = "".join(f"\n   {x}" for x in attrs)
    inner = ("\n" + "\n".join(body) + "\n  ") if body else ""
    return ('<?xpacket begin="﻿" id="W5M0MpCehiHzreSzNTczkc9d"?>\n'
            '<x:xmpmeta xmlns:x="adobe:ns:meta/" x:xmptk="ImageSorter">\n'
            ' <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">\n'
            f'  <rdf:Description rdf:about=""{ns}{a}>{inner}</rdf:Description>\n'
            " </rdf:RDF>\n</x:xmpmeta>\n<?xpacket end=\"w\"?>\n")


def _write_new(path: str, text: str) -> None:
    """Make a sidecar that is not there yet (fails rather than replace one that appeared meanwhile)."""
    with open(long_path(path), "x", encoding="utf-8", newline="\n") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())


def _write_ours(path: str, text: str) -> None:
    """Write a sidecar anew that ImageSorter made and nothing else changed since."""
    tmp = path + TMP
    with open(long_path(tmp), "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(long_path(tmp), long_path(path))


def _stat(path: str) -> os.stat_result | None:
    try:
        st = os.stat(long_path(path))
    except OSError:
        return None
    return st


# -- sidecars made by other programs: ExifTool changes only ImageSorter's values ---------------------

def _run_exiftool(exe: str, args: list[str], timeout: float) -> subprocess.CompletedProcess:
    fd, argfile = tempfile.mkstemp(prefix="imagesorter-xmp-", suffix=".args")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(args) + "\n")
        return subprocess.run([exe, "-@", argfile, "-common_args", "-charset", "filename=utf8", "-m"], capture_output=True,
                              timeout=timeout, check=False, creationflags=tools.CREATE_NO_WINDOW)
    finally:
        os.unlink(argfile)


def read_current(exe: str, paths: list[str]) -> dict[str, dict]:
    """{path: values} of ImageSorter's kind now in these sidecars (read with ExifTool)."""
    if not paths:
        return {}
    args = ["-j", "-n", "-G1", "-struct",
            *(f"-{t}" for t in (*TAGS.values(), *GPS_TAGS)), *paths]
    proc = _run_exiftool(exe, args, 60 + len(paths))
    try:
        data = json.loads(proc.stdout.decode("utf-8", "replace") or "[]")
    except ValueError:
        data = []
    out = {}
    for row in data if isinstance(data, list) else []:
        src = row.get("SourceFile")
        if not src:
            continue
        cur = {}
        for key, tag in TAGS.items():
            v = row.get(tag)
            if key in LISTS:
                cur[key] = [str(x) for x in (v if isinstance(v, list) else [v] if v not in (None, "") else [])]
            else:
                cur[key] = v
        lat, lon = row.get(GPS_TAGS[0]), row.get(GPS_TAGS[1])
        cur["gps"] = f"{float(lat):.6f},{float(lon):.6f}" if isinstance(lat, (int, float)) and isinstance(lon, (int, float)) else None
        out[os.path.normcase(os.path.abspath(src))] = cur
    return out


def merge(last: dict, current: dict, want: dict) -> tuple[list[str], dict]:
    """ExifTool arguments that bring ImageSorter's values in a sidecar from `last` to `want`, leaving
    what someone changed in another program; and what ImageSorter holds in the file afterwards."""
    args: list[str] = []
    held: dict = {}
    for key in SCALARS:
        lv, cv, wv = _norm(key, last.get(key)), _norm(key, current.get(key)), _norm(key, want.get(key))
        if cv != lv:                        # changed elsewhere (or was there before ImageSorter): left alone
            if lv is not None and cv == wv:
                held[key] = want.get(key)
            continue
        if wv != cv:
            if key == "gps":
                if wv is None:
                    args += [f"-{GPS_TAGS[0]}=", f"-{GPS_TAGS[1]}="]
                else:
                    lat, lon = (float(x) for x in want["gps"].split(","))
                    args += [f"-{GPS_TAGS[0]}#={_gps_xmp(lat, 'N', 'S')}", f"-{GPS_TAGS[1]}#={_gps_xmp(lon, 'E', 'W')}"]
            else:
                args.append(f"-{TAGS[key]}={'' if wv is None else _clean(want.get(key))}")
        if wv is not None:
            held[key] = want.get(key)
    for key in LISTS:
        lv = set(last.get(key) or [])
        cv = set(current.get(key) or [])
        wv = list(want.get(key) or [])
        for item in sorted(lv - set(wv)):
            if item in cv:
                args.append(f"-{TAGS[key]}-={item}")
        new = [i for i in wv if i not in lv and i not in cv]
        args += [f"-{TAGS[key]}+={i}" for i in new]
        # What ImageSorter holds: its old values still wanted and still there, and the new ones.
        kept = [i for i in wv if (i in lv and i in cv) or i in new]
        if kept:
            held[key] = kept
    return args, held


# -- going through the library ----------------------------------------------------------------------

def _files(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT f.file_id, f.volume_id, f.rel_path, f.name, f.content_id, v.last_mount FROM files f"
        " JOIN volumes v USING (volume_id) WHERE f.status='present' AND f.content_id IS NOT NULL"
        " AND v.is_online=1 AND v.last_mount IS NOT NULL").fetchall()


def _sidecar_rel(rows: list[sqlite3.Row]) -> dict[int, str]:
    raw = defaultdict(int)
    for r in rows:
        stem, ext = os.path.splitext(r["rel_path"])
        if ext.lower() in RAW_EXTS:
            raw[(r["volume_id"], stem.casefold())] += 1
    out = {}
    for r in rows:
        stem = os.path.splitext(r["rel_path"])[0]
        d = r["rel_path"].rsplit("/", 1)[0] + "/" if "/" in r["rel_path"] else ""
        out[r["file_id"]] = d + sidecar_name(r["name"], raw[(r["volume_id"], stem.casefold())] > 1)
    return out


def _hash(rel: str, d: dict | None) -> str:
    return hashlib.sha1(json.dumps([rel, d], sort_keys=True, ensure_ascii=False).encode()).hexdigest()


class Writer:
    """Keeps the sidecars up to date in the background (Settings → XMP sidecars)."""

    def __init__(self, db_path):
        self.db_path = db_path
        self._lock = threading.Lock()
        self._run = threading.Lock()
        self._cancel = threading.Event()
        self._state = {"running": False, "phase": None, "done": 0, "total": 0, "written": 0, "failed": 0,
                       "finished_at": None, "error": None}

    def snapshot(self) -> dict:
        with self._lock:
            return dict(self._state)

    def busy(self) -> bool:
        return self._run.locked()

    def _set(self, **kw) -> None:
        with self._lock:
            self._state.update(kw)

    def cancel(self) -> None:
        self._cancel.set()

    def start(self, *, force: bool = False, remove: bool = False, wait: bool = False) -> bool:
        if not self._run.acquire(blocking=wait):
            return False
        self._cancel.clear()
        self._set(running=True, phase="remove" if remove else "write", done=0, total=0, written=0, failed=0,
                  error=None)

        def go() -> None:
            try:
                with closing(connect(self.db_path)) as conn:
                    if remove:
                        remove_all(conn, self)
                    else:
                        sync(conn, self, force=force)
            except Exception as e:  # noqa: BLE001 - shown in Settings
                log.exception("XMP sidecars")
                self._set(error=str(e))
            finally:
                self._set(running=False, finished_at=time.time())
                self._run.release()

        if wait:
            go()
        else:
            threading.Thread(target=go, name="xmp", daemon=True).start()
        return True


def sync(conn: sqlite3.Connection, w: Writer | None = None, *, force: bool = False) -> dict:
    """Write what changed since the last time. force: also try again the ones that failed."""
    if not setting_bool(conn, SETTING, False):
        return {"written": 0}
    what = what_of(conn)
    rows = _files(conn)
    rels = _sidecar_rel(rows)
    want = desired(conn, what)
    state = {r["file_id"]: r for r in conn.execute("SELECT * FROM xmp_state")}
    todo = []
    for r in rows:
        rel = rels[r["file_id"]]
        d = want.get(r["content_id"])
        h = _hash(rel, d)
        s = state.get(r["file_id"])
        if s is not None and s["hash"] == h and not (force and s["error"]):
            continue
        if s is None and d is None:
            continue            # nothing to say, and no sidecar of ours: nothing to do
        todo.append((r, rel, d, h, s))
    stats = {"written": 0, "failed": 0, "removed": 0}
    if w:
        w._set(total=len(todo))
    exe = tools.find_exiftool(get_setting(conn, "exiftool"))
    for start in range(0, len(todo), BATCH):
        if w and w._cancel.is_set():
            break
        _do_batch(conn, exe, todo[start:start + BATCH], stats)
        if w:
            w._set(done=min(len(todo), start + BATCH), written=stats["written"], failed=stats["failed"])
    _forget_gone(conn, {r["file_id"] for r in rows}, stats)
    return stats


def _do_batch(conn: sqlite3.Connection, exe: str | None, batch: list, stats: dict) -> None:
    saves = []
    foreign = []
    for r, rel, d, h, s in batch:
        path = join_rel(r["last_mount"], rel)
        last = json.loads(s["written"]) if s is not None and s["written"] else {}
        if d is None and not last and not (s is not None and s["created"]):
            saves.append((r, rel, h, None, 0, None, None))      # nothing to say, and nothing of ours there
            continue
        try:
            st = _stat(path)
            ours = (s is not None and s["created"] and st is not None and s["sidecar"] == rel
                    and st.st_size == s["size"] and st.st_mtime_ns == s["mtime_ns"])
            if st is None and d is None:
                saves.append((r, rel, h, None, 0, None, None))
            elif st is None:
                _write_new(path, xml_of(d))
                st = _stat(path)
                saves.append((r, rel, h, d, 1, st, None))
                stats["written"] += 1
            elif ours and d is None:
                os.remove(long_path(path))
                saves.append((r, rel, h, None, 0, None, None))
                stats["removed"] += 1
            elif ours:
                _write_ours(path, xml_of(d))
                saves.append((r, rel, h, d, 1, _stat(path), None))
                stats["written"] += 1
            else:
                foreign.append((r, rel, d, h, s, path, last))
        except OSError as e:
            saves.append((r, rel, h, last or None, s["created"] if s is not None else 0, None, _why(e)))
            stats["failed"] += 1
    if foreign:
        _merge_foreign(exe, foreign, saves, stats)
    now = time.time()
    with transaction(conn):
        conn.executemany(
            "INSERT OR REPLACE INTO xmp_state(file_id, volume_id, sidecar, hash, written, created, size, mtime_ns,"
            " error, at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            [(r["file_id"], r["volume_id"], rel, h, json.dumps(held, ensure_ascii=False) if held else None, created,
              st.st_size if st else None, st.st_mtime_ns if st else None, err, now)
             for r, rel, h, held, created, st, err in saves])


def _why(e: OSError) -> str:
    if isinstance(e, PermissionError) or getattr(e, "errno", None) == 30:
        return "read-only"
    return str(e)


def _merge_foreign(exe: str | None, foreign: list, saves: list, stats: dict, *, removing: bool = False) -> None:
    if not exe:
        for r, rel, d, h, s, path, last in foreign:
            saves.append((r, rel, h, last or None, 0, None, "ExifTool is needed to change a sidecar another program made."))
            stats["failed"] += 1
        return
    current = read_current(exe, [p for *_, p, _ in foreign])
    groups: list[list[str]] = []
    plans = []
    for r, rel, d, h, s, path, last in foreign:
        cur = current.get(os.path.normcase(os.path.abspath(path)))
        if cur is None:
            saves.append((r, rel, h, last or None, 0, None, "ExifTool could not read this sidecar."))
            stats["failed"] += 1
            continue
        ops, held = merge(last, cur, d or {})
        if any("\n" in a or "\r" in a for a in [*ops, path]):
            saves.append((r, rel, h, last or None, 0, None, "Odd characters in the name."))
            stats["failed"] += 1
            continue
        if ops:
            groups.append(["-overwrite_original", *ops, path])
        plans.append((r, rel, h, s, path, held, bool(ops)))
    if groups:
        args = [a for i, g in enumerate(groups) for a in ([] if i == 0 else ["-execute"]) + g]
        proc = _run_exiftool(exe, args, 60 + 2 * len(plans))
        if proc.returncode not in (0, 1):
            log.info("exiftool: %s", proc.stderr.decode("utf-8", "replace")[:500])
    for r, rel, h, s, path, held, changed in plans:
        st = _stat(path)
        if st is None:
            saves.append((r, rel, h, None, 0, None, "The sidecar went away."))
            stats["failed"] += 1
            continue
        if changed and s is not None and s["size"] == st.st_size and s["mtime_ns"] == st.st_mtime_ns:
            saves.append((r, rel, h, s["written"] and json.loads(s["written"]), s["created"], st,
                          "ExifTool could not change this sidecar."))
            stats["failed"] += 1
            continue
        saves.append((r, rel, h, held or None, 0 if changed else (s["created"] if s is not None else 0), st, None))
        if changed:
            stats["removed" if removing else "written"] += 1


def _forget_gone(conn: sqlite3.Connection, present: set[int], stats: dict) -> None:
    """A photo that is gone (deleted, put in the Recycle Bin): its sidecar goes too, if it is one ImageSorter
    made that nothing changed since and the photo is really not there. Others are only forgotten."""
    gone = [s for s in conn.execute(
        "SELECT x.*, v.last_mount, v.is_online, f.rel_path AS file_rel, f.status FROM xmp_state x"
        " JOIN volumes v USING (volume_id) LEFT JOIN files f USING (file_id)")
        if s["file_id"] not in present and s["is_online"] and s["last_mount"]]
    drop = []
    for s in gone:
        if s["status"] == "present":
            continue            # present but not online is handled above; keep
        path = join_rel(s["last_mount"], s["sidecar"])
        st = _stat(path)
        photo_there = s["file_rel"] is not None and _stat(join_rel(s["last_mount"], s["file_rel"])) is not None
        if photo_there:
            continue
        if st is not None and s["created"] and st.st_size == s["size"] and st.st_mtime_ns == s["mtime_ns"]:
            try:
                os.remove(long_path(path))
                stats["removed"] += 1
            except OSError:
                continue
        drop.append((s["file_id"],))
    if drop:
        with transaction(conn):
            conn.executemany("DELETE FROM xmp_state WHERE file_id=?", drop)


def remove_all(conn: sqlite3.Connection, w: Writer | None = None) -> dict:
    """Take ImageSorter's values out of every sidecar, and delete the ones it made that nothing changed."""
    rows = conn.execute(
        "SELECT x.*, v.last_mount, v.is_online FROM xmp_state x JOIN volumes v USING (volume_id)"
        " WHERE x.written IS NOT NULL").fetchall()
    stats = {"written": 0, "failed": 0, "removed": 0}
    if w:
        w._set(total=len(rows))
    exe = tools.find_exiftool(get_setting(conn, "exiftool"))
    for start in range(0, len(rows), BATCH):
        batch = rows[start:start + BATCH]
        saves, foreign = [], []
        for s in batch:
            if not (s["is_online"] and s["last_mount"]):
                continue            # on a drive that is not connected: done when it is back (and Remove again)
            path = join_rel(s["last_mount"], s["sidecar"])
            st = _stat(path)
            last = json.loads(s["written"])
            if st is None:
                saves.append((s, None))
            elif s["created"] and st.st_size == s["size"] and st.st_mtime_ns == s["mtime_ns"]:
                try:
                    os.remove(long_path(path))
                    stats["removed"] += 1
                    saves.append((s, None))
                except OSError as e:
                    saves.append((s, _why(e)))
                    stats["failed"] += 1
            else:
                foreign.append((s, s["sidecar"], None, s["hash"], s, path, last))
        merged: list = []
        if foreign:
            _merge_foreign(exe, foreign, merged, stats, removing=True)
        with transaction(conn):
            conn.executemany("DELETE FROM xmp_state WHERE file_id=?",
                             [(s["file_id"],) for s, err in saves if err is None]
                             + [(r["file_id"],) for r, _rel, _h, held, _c, _st, err in merged if err is None])
            conn.executemany("UPDATE xmp_state SET error=? WHERE file_id=?",
                             [(err, s["file_id"]) for s, err in saves if err]
                             + [(err, r["file_id"]) for r, _rel, _h, _held, _c, _st, err in merged if err])
        if w:
            w._set(done=min(len(rows), start + BATCH), written=stats["removed"], failed=stats["failed"])
    return stats


def status(conn: sqlite3.Connection) -> dict:
    """For Settings: how many sidecars hold ImageSorter's values, and what could not be written."""
    r = conn.execute(
        "SELECT SUM(written IS NOT NULL), SUM(created=1 AND written IS NOT NULL), SUM(error IS NOT NULL),"
        " SUM(error='read-only') FROM xmp_state").fetchone()
    return {"with_values": r[0] or 0, "made": r[1] or 0, "failed": r[2] or 0, "read_only": r[3] or 0,
            "on": setting_bool(conn, SETTING, False), "what": list(what_of(conn))}
