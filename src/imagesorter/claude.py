"""What Claude (Claude Desktop, through the MCP bridge in mcp.py) can ask the library.

The tools only read. They answer in text (JSON) by default: dates, places, the
names of people, what is said and what happens, file names. Two things are off
until the user turns them on in Settings:

- pictures (`get_picture`): a small JPEG of a photo or a moment of a video;
- folders: the full path of a file instead of only its name.

Hidden people are left out, like in the app. Everything a tool sends is noted
in `claude_log`, which Settings shows.
"""

from __future__ import annotations

import base64
import io
import json
import logging
import os
import re
import sqlite3
import subprocess
import sys
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from imagesorter import library, places
from imagesorter.db import get_setting, set_setting, setting_bool, transaction

log = logging.getLogger(__name__)

LOG_KEEP = 500
PICTURE_SIZES = (384, 512, 768, 1024)
TRANSCRIPT_LINES = 120


class ToolError(Exception):
    """A problem to tell Claude about (shown to it as the tool's answer, not a crash)."""


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------
def settings(conn: sqlite3.Connection) -> dict:
    size = get_setting(conn, "claude_picture_px") or "512"
    return {
        "enabled": setting_bool(conn, "claude", False),
        "pictures": setting_bool(conn, "claude_pictures", False),
        "picture_px": int(size) if size.isdigit() and int(size) in PICTURE_SIZES else 512,
        "paths": setting_bool(conn, "claude_paths", False),
        "blur": setting_bool(conn, "claude_blur", True),
        "frames": setting_bool(conn, "claude_frames", False),
    }


def save_settings(conn: sqlite3.Connection, changes: dict) -> dict:
    with transaction(conn):
        for key, name in (("enabled", "claude"), ("pictures", "claude_pictures"), ("paths", "claude_paths"),
                          ("blur", "claude_blur"), ("frames", "claude_frames")):
            if key in changes:
                set_setting(conn, name, "yes" if changes[key] else "no")
        if "picture_px" in changes:
            px = int(changes["picture_px"])
            if px not in PICTURE_SIZES:
                raise ValueError("Unknown picture size.")
            set_setting(conn, "claude_picture_px", str(px))
    return settings(conn)


# ---------------------------------------------------------------------------
# The tools Claude sees
# ---------------------------------------------------------------------------
_ID = {"type": "string", "description": "The id of a photo or video, as the other tools give it."}
_FILTERS = {
    "kind": {"type": "string", "enum": ["photo", "video"], "description": "Only photos, or only videos."},
    "person": {"type": "string", "description": "Only items with this person (a name from list_people)."},
    "place": {"type": "string", "description": "Only items from this town, island, area or country (a name from list_places)."},
    "tag": {"type": "string", "description": "Only items with this tag, e.g. 'beach'."},
    "from": {"type": "string", "description": "Taken on or after this date: YYYY, YYYY-MM or YYYY-MM-DD."},
    "to": {"type": "string", "description": "Taken on or before this date: YYYY, YYYY-MM or YYYY-MM-DD."},
}

TOOLS: list[dict] = [
    {
        "name": "library_overview",
        "title": "Library overview",
        "description": "How many photos and videos the user's ImageSorter library has, from which years and "
                       "sources, and what has been indexed (smart search, faces, speech, descriptions). "
                       "Call this first to know what the other tools can find.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "search",
        "title": "Search photos and videos",
        "description": "Search the user's photos and videos on their PC. The query is matched against the "
                       "pictures themselves (smart search, any language), what is said in videos, what "
                       "happens in them, text in pictures, file names, people's names and places. Videos "
                       "come with the second that matches ('at'). Without a query, lists items by date with "
                       "the filters. Results: id, date, place, people, summary, what matched.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "What to look for, e.g. 'kids opening presents', "
                                                          "'Anna at the beach', 'someone says happy birthday'."},
                **_FILTERS,
                "sort": {"type": "string", "enum": ["best", "newest", "oldest"],
                         "description": "best (default with a query): best matches first; newest or oldest: by date."},
                "limit": {"type": "integer", "minimum": 1, "maximum": 50, "description": "At most this many (default 20)."},
            },
        },
    },
    {
        "name": "get_item",
        "title": "Details of a photo or video",
        "description": "Everything known about one photo or video: date and time, camera, place, people, "
                       "what happens (description of each part of a video with times), tags, what is said "
                       "(transcript with times), text in the picture, and its file.",
        "inputSchema": {"type": "object", "properties": {"id": _ID}, "required": ["id"]},
    },
    {
        "name": "find_similar",
        "title": "Find similar",
        "description": "Photos and videos that look like a given one (or a given second of a video).",
        "inputSchema": {
            "type": "object",
            "properties": {"id": _ID, "at": {"type": "number", "description": "Second in the video (optional)."},
                           "limit": {"type": "integer", "minimum": 1, "maximum": 50}},
            "required": ["id"],
        },
    },
    {
        "name": "list_people",
        "title": "People",
        "description": "The people the user has named in ImageSorter, with how many photos and videos each is in.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "list_places",
        "title": "Places",
        "description": "Countries and towns where the photos and videos were taken, with counts and date ranges.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "get_picture",
        "title": "Look at a photo or video moment",
        "description": "A small picture of a photo, or of a moment of a video, for looking at it. Only works if "
                       "the user allowed pictures in ImageSorter's Settings; otherwise use the text tools.",
        "inputSchema": {
            "type": "object",
            "properties": {"id": _ID, "at": {"type": "number", "description": "Second in the video (default: the middle)."}},
            "required": ["id"],
        },
    },
]
for _t in TOOLS:
    _t["annotations"] = {"readOnlyHint": True, "openWorldHint": False}
TOOL_NAMES = {t["name"] for t in TOOLS}


# ---------------------------------------------------------------------------
# Running a tool
# ---------------------------------------------------------------------------
@dataclass
class Result:
    content: list[dict]
    items: int = 0
    pictures: int = 0
    is_error: bool = False

    def as_mcp(self) -> dict:
        return {"content": self.content, "isError": self.is_error}


def _text(data) -> list[dict]:
    return [{"type": "text", "text": data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, indent=1)}]


def call(app, name: str, args: dict | None) -> Result:
    """Run a tool for Claude, with the user's switches; note what was sent."""
    args = args if isinstance(args, dict) else {}
    with app.db() as conn:
        st = settings(conn)
        if not st["enabled"]:
            res = Result(_text("Claude's access is turned off in ImageSorter (Settings, Ask Claude). "
                               "Ask the user to turn it on there."), is_error=True)
        elif name not in TOOL_NAMES:
            res = Result(_text(f"Unknown tool {name!r}."), is_error=True)
        else:
            try:
                res = HANDLERS[name](app, conn, st, args)
            except ToolError as e:
                res = Result(_text(str(e)), is_error=True)
            except Exception as e:  # noqa: BLE001 - Claude gets a short answer, the log the rest
                log.exception("Claude tool %s failed", name)
                res = Result(_text(f"ImageSorter could not do this: {type(e).__name__}: {e}"), is_error=True)
        note(conn, name, args, res)
    return res


def note(conn: sqlite3.Connection, tool: str, args: dict, res: Result) -> None:
    sent = sum(len(c.get("text", "")) + len(c.get("data", "")) for c in res.content)
    with transaction(conn):
        conn.execute(
            "INSERT INTO claude_log(at, tool, request, items, pictures, bytes, error) VALUES (?,?,?,?,?,?,?)",
            (datetime.now(timezone.utc).isoformat(timespec="seconds"), tool,
             json.dumps(args, ensure_ascii=False)[:500], res.items, res.pictures, sent, int(res.is_error)),
        )
        conn.execute("DELETE FROM claude_log WHERE log_id <= (SELECT MAX(log_id) FROM claude_log) - ?", (LOG_KEEP,))


def shared(conn: sqlite3.Connection, limit: int = 50) -> list[dict]:
    rows = conn.execute("SELECT * FROM claude_log ORDER BY log_id DESC LIMIT ?", (limit,)).fetchall()
    return [{"at": r["at"], "tool": r["tool"], "request": json.loads(r["request"] or "{}"), "items": r["items"],
             "pictures": r["pictures"], "bytes": r["bytes"], "error": bool(r["error"])} for r in rows]


def clear_log(conn: sqlite3.Connection) -> None:
    with transaction(conn):
        conn.execute("DELETE FROM claude_log")


# ---------------------------------------------------------------------------
# Building blocks
# ---------------------------------------------------------------------------
def _cid(value) -> str:
    v = str(value or "").strip().lower()
    v = v[3:] if v.startswith("c1:") else v
    if not re.fullmatch(r"[0-9a-f]{32}", v):
        raise ToolError("Not an id from ImageSorter. Use the ids that search gives.")
    return "c1:" + v


def _media(conn, cid: str) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM media WHERE content_id=?", (cid,)).fetchone()
    if row is None:
        raise ToolError("There is no photo or video with this id in the library.")
    return row


def _when(taken: str | None) -> str | None:
    """'2024-05-01T12:30:45.120' -> '2024-05-01 12:30'."""
    if not taken:
        return None
    return taken[:16].replace("T", " ")


PLACE_HOW = {
    "nearby": "probably: from a photo with GPS taken close in time",
    "stay": "probably: the photos with GPS before and after it were taken there",
    "folder": "probably: from the folder's name",
    "mates": "probably: most photos in its folder were taken there",
}


def _place_text(p: dict | None) -> str | None:
    text = places.text_of(p)
    if not text:
        return None
    return text + (f" ({PLACE_HOW[p['how']]})" if p.get("how") in PLACE_HOW else "")


def _people_in(conn, cids: list[str]) -> dict[str, list[str]]:
    """Named, not hidden people per item."""
    out: dict[str, list[str]] = {}
    for start in range(0, len(cids), 500):
        part = cids[start:start + 500]
        for r in conn.execute(
            "SELECT DISTINCT f.content_id, p.name FROM faces f JOIN persons p ON p.person_id=f.person_id"
            f" WHERE p.name IS NOT NULL AND p.name<>'' AND p.hidden=0 AND f.content_id IN ({','.join('?' * len(part))})",
            part,
        ):
            out.setdefault(r[0], []).append(r[1])
    return out


def _file(app, conn, cid: str, st: dict) -> dict:
    primary, files = app.primary_path(conn, cid)
    path = primary or (files[0]["path"] if files else "")
    name = re.split(r"[\\/]", path)[-1] if path else ""
    out = {"file": path if st["paths"] else name, "drive_connected": primary is not None}
    if st["paths"] and len(files) > 1:
        out["copies"] = [f["path"] for f in files[1:]]
    return out


def _items(app, conn, st: dict, cids: list[str], extra: dict[str, dict] | None = None) -> list[dict]:
    if not cids:
        return []
    marks = ",".join("?" * len(cids))
    rows = {r["content_id"]: r for r in conn.execute(
        f"SELECT content_id, kind, taken_local, taken_sort, time_source, duration_s, source_app FROM media WHERE content_id IN ({marks})",
        cids)}
    plc = {r["content_id"]: dict(r) for r in conn.execute(
        f"SELECT content_id, city, area, region, country, cc, how FROM media_place WHERE content_id IN ({marks})", cids)}
    summary = {r[0]: r[1] for r in conn.execute(
        f"SELECT content_id, text FROM descriptions WHERE t0 IS NULL AND content_id IN ({marks})", cids)}
    tags: dict[str, list[str]] = {}
    for r in conn.execute(f"SELECT content_id, tag FROM media_tags WHERE content_id IN ({marks}) ORDER BY rowid", cids):
        tags.setdefault(r[0], []).append(r[1])
    who = _people_in(conn, cids)
    out = []
    for cid in cids:
        r = rows.get(cid)
        if r is None:
            continue
        undated = r["time_source"] in (None, "mtime")
        it = {"id": cid.split(":", 1)[1], "kind": r["kind"],
              "taken": None if undated else _when(r["taken_local"] or r["taken_sort"])}
        if undated and r["taken_sort"]:     # the file date is often when it was copied: not a date to answer with
            it["file_date_only"] = r["taken_sort"][:10]
        if r["kind"] == "video" and r["duration_s"]:
            it["length_s"] = round(r["duration_s"], 1)
        if r["source_app"] and r["source_app"] != "camera":
            it["from"] = r["source_app"]
        if (p := _place_text(plc.get(cid))):
            it["place"] = p
        if who.get(cid):
            it["people"] = who[cid]
        if summary.get(cid):
            it["summary"] = summary[cid]
        if tags.get(cid):
            it["tags"] = tags[cid][:8]
        it.update(_file(app, conn, cid, st))
        if extra and cid in extra:
            it.update(extra[cid])
        out.append(it)
    return out


def _filters(conn, args: dict) -> dict:
    """Tool arguments -> the app's filter keys (person and place names to ids)."""
    f: dict = {}
    if args.get("kind") in ("photo", "video"):
        f["kind"] = args["kind"]
    for k in ("from", "to"):
        v = str(args.get(k) or "").strip()
        if v:
            if not re.fullmatch(r"\d{4}(-\d{2}(-\d{2})?)?", v):
                raise ToolError(f"'{k}' must look like 2024, 2024-08 or 2024-08-15.")
            f[k] = v
    if args.get("tag"):
        f["tag"] = str(args["tag"]).strip().lower()
    if args.get("person"):
        name = str(args["person"]).strip()
        ids = [r[0] for r in conn.execute(
            "SELECT person_id FROM persons WHERE hidden=0 AND name IS NOT NULL AND lower(name)=lower(?)", (name,))]
        if not ids:
            named = [r[0] for r in conn.execute(
                "SELECT name FROM persons WHERE hidden=0 AND name IS NOT NULL AND name<>'' ORDER BY name LIMIT 50")]
            raise ToolError(f"No person named {name!r}. Named people: {', '.join(named) or 'none yet'}.")
        f["person"] = ids[0]
    if args.get("place"):
        name = str(args["place"]).strip().lower()
        known = places.names_in_library(conn)
        if name not in known:
            raise ToolError(f"No photos or videos from {args['place']!r} in the library. Use list_places for the names.")
        kind, value = known[name]
        f[kind if kind in ("place", "area") else "country"] = value
    return f


def _limit(args: dict, default: int = 20) -> int:
    try:
        return max(1, min(50, int(args.get("limit") or default)))
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------
def library_overview(app, conn, st, args) -> Result:
    base = library.PRESENT
    kinds = dict(conn.execute(f"SELECT m.kind, COUNT(*) FROM media m WHERE {base} GROUP BY m.kind").fetchall())
    first, last = conn.execute(
        f"SELECT MIN(m.taken_sort), MAX(m.taken_sort) FROM media m WHERE {base} AND {library.DATED}").fetchone()
    sources = conn.execute(
        f"SELECT COALESCE(m.source_app,'unknown'), COUNT(*) FROM media m WHERE {base} GROUP BY 1 ORDER BY 2 DESC").fetchall()
    years = conn.execute(
        f"SELECT substr(m.taken_sort,1,4), COUNT(*) FROM media m WHERE {base} AND {library.DATED}"
        " GROUP BY 1 ORDER BY 1").fetchall()
    one = lambda sql: conn.execute(sql).fetchone()[0]  # noqa: E731
    data = {
        "photos": kinds.get("photo", 0), "videos": kinds.get("video", 0),
        "first_date": (first or "")[:10] or None, "last_date": (last or "")[:10] or None,
        "per_year": dict(years), "sources": dict(sources),
        "indexed": {
            "smart_search": app.search.ready(conn),
            "named_people": one("SELECT COUNT(*) FROM persons WHERE hidden=0 AND name IS NOT NULL AND name<>''"),
            "with_place": one("SELECT COUNT(*) FROM media_place"),
            "videos_with_speech_written_down": one("SELECT COUNT(DISTINCT content_id) FROM speech"),
            "described": one("SELECT COUNT(DISTINCT content_id) FROM descriptions"),
            "with_text_read": one("SELECT COUNT(*) FROM media_text"),
        },
        "pictures_allowed": st["pictures"],
        "today": datetime.now().date().isoformat(),
    }
    return Result(_text(data))


def search(app, conn, st, args) -> Result:
    text = str(args.get("query") or "").strip()
    filters = _filters(conn, args)
    limit = _limit(args)
    sort = args.get("sort") or ("best" if text else "newest")
    if sort not in ("best", "newest", "oldest"):
        raise ToolError("sort must be best, newest or oldest.")
    extra: dict[str, dict] = {}
    weak = False
    if text and app.search.ranks(conn):
        hits, weak = app.search.find(conn, text, filters=filters)
        if weak:
            hits = hits[:limit]       # only "closest": no clear match, so no point in ordering by date
        elif sort != "best":
            taken = dict(conn.execute(
                f"SELECT content_id, taken_sort FROM media WHERE content_id IN ({','.join('?' * len(hits))})",
                [h.content_id for h in hits]).fetchall()) if hits else {}
            hits = sorted(hits, key=lambda h: taken.get(h.content_id) or "", reverse=sort == "newest")
        total = len(hits)
        for x in hits[:limit]:
            m: dict = {"why": x.why}
            if x.at is not None:
                m["at_s"] = x.at
            if x.said:
                m["said"] = x.said
            if x.seen:
                m["seen"] = x.seen
            extra[x.content_id] = {"match": m}
        cids = [x.content_id for x in hits[:limit]]
    else:
        from imagesorter.search import split_names

        terms: list[str] = []
        if text:     # no smart search, speech or descriptions: words in names, dates and text in pictures
            found = split_names(conn, text)
            if found.people or found.places:
                filters = {**filters, **found.filters()}
                terms = library.terms_of(found.rest)
            else:
                terms = library.terms_of(text)
        where, wargs = library.filter_sql(filters, terms)
        total = conn.execute(f"SELECT COUNT(*) FROM media m WHERE {where}", wargs).fetchone()[0]
        cids = [r[0] for r in conn.execute(
            f"SELECT m.content_id FROM media m WHERE {where}"
            f" ORDER BY {library.OLDEST_FIRST if sort == 'oldest' else library.NEWEST_FIRST} LIMIT ?", [*wargs, limit])]
    items = _items(app, conn, st, cids, extra)
    data = {"total": total, "shown": len(items), "items": items}
    if weak:
        data["note"] = "No clear matches; these are only the closest pictures."
    if not items:
        data["note"] = "Nothing found." + ("" if app.search.ranks(conn) else
                                           " Smart search is not on, so only file names, dates and places are searched.")
    return Result(_text(data), items=len(items))


def get_item(app, conn, st, args) -> Result:
    from imagesorter import people
    from imagesorter.stages import speech as speech_stage
    from imagesorter.stages import understand as understand_stage

    cid = _cid(args.get("id"))
    m = _media(conn, cid)
    it = _items(app, conn, st, [cid])[0]
    it["taken_how"] = m["time_source"]
    if m["tz_offset_min"] is not None:
        it["utc_offset_min"] = m["tz_offset_min"]
    cam = " ".join(x for x in (m["make"], m["model"]) if x)
    if cam:
        it["camera"] = cam
    if m["width"]:
        it["size_px"] = f"{m['width']}x{m['height']}"
    faces = [f for f in people.faces_in(conn, cid) if not f["hidden"]]
    unnamed = sum(1 for f in faces if not f["name"])
    if unnamed:
        it["unnamed_faces"] = unnamed
    u = understand_stage.of(conn, cid)
    if u:
        if u["parts"]:
            it["parts"] = [{"from_s": p["t0"], "to_s": p["t1"], "what_happens": p["text"]} for p in u["parts"]]
        it["tags"] = u["tags"]
    if m["kind"] == "video":
        lines = speech_stage.lines_of(conn, cid)
        if lines:
            it["said"] = [{"at_s": ln["t0"], "text": ln["text"]} for ln in lines[:TRANSCRIPT_LINES]]
            if len(lines) > TRANSCRIPT_LINES:
                it["said_more"] = f"{len(lines) - TRANSCRIPT_LINES} more lines not shown"
    text = library.picture_text(conn, cid)
    if text:
        it["text_in_picture"] = text[:4000]
    return Result(_text(it), items=1)


def find_similar(app, conn, st, args) -> Result:
    cid = _cid(args.get("id"))
    _media(conn, cid)
    if not app.search.ready(conn):
        raise ToolError("Smart search is not turned on in ImageSorter, so similar pictures cannot be found.")
    at = args.get("at")
    hits, weak = app.search.find(conn, like=(cid, float(at) if at is not None else None))
    hits = [h for h in hits if h.content_id != cid][:_limit(args)]
    extra = {h.content_id: {"match": {"at_s": h.at}} for h in hits if h.at is not None}
    items = _items(app, conn, st, [h.content_id for h in hits], extra)
    data = {"items": items, **({"note": "Nothing looks very close; these are the most alike."} if weak else {})}
    return Result(_text(data), items=len(items))


def list_people(app, conn, st, args) -> Result:
    from imagesorter import people

    everyone = people.people(conn)
    named = [{"name": p["name"], "items": p["items"]} for p in everyone if p["name"]]
    data = {"people": named, "unnamed_groups": sum(1 for p in everyone if not p["name"])}
    if not everyone:
        data["note"] = "Finding people is not turned on, or no faces were found yet."
    return Result(_text(data), items=len(named))


def list_places(app, conn, st, args) -> Result:
    span = {r[0]: (r[1], r[2]) for r in conn.execute(
        "SELECT mp.place_id, MIN(m.taken_sort), MAX(m.taken_sort) FROM media_place mp JOIN media m USING (content_id)"
        " GROUP BY mp.place_id")}
    out = []
    for c in places.summary(conn):
        towns = []
        for t in c["towns"][:40]:
            a, b = span.get(t["id"], (None, None))
            towns.append({"town": t["name"], "region": t["region"], "items": t["count"],
                          "first": (a or "")[:10] or None, "last": (b or "")[:10] or None})
        entry = {"country": c["name"], "items": c["count"], "towns": towns}
        if c["areas"]:
            entry["islands_and_areas"] = [{"name": a["name"], "items": a["count"]} for a in c["areas"][:20]]
        if c["vague"]:
            entry["town_unknown"] = c["vague"]
        out.append(entry)
    data = {"countries": out} if out else {"countries": [], "note": "No photos with a location yet."}
    return Result(_text(data), items=sum(c["items"] for c in out))


def get_picture(app, conn, st, args) -> Result:
    if not st["pictures"]:
        raise ToolError("The user has not allowed pictures to be sent (ImageSorter Settings, Ask Claude). "
                        "Use get_item for a description instead.")
    from PIL import Image

    from imagesorter import tools
    from imagesorter.imaging import open_photo
    from imagesorter.stages.thumbs import thumb_path

    cid = _cid(args.get("id"))
    m = _media(conn, cid)
    px = st["picture_px"]
    faces = None
    if st["blur"]:
        faces = face_model(app.data_dir)
        if faces is None:
            raise ToolError("Faces of people without a name are blurred in pictures, and that needs ImageSorter's "
                            "face models: the user can turn on People in ImageSorter, or turn off blurring "
                            "(Settings, Ask Claude). Use get_item for a description instead.")
    work_px = max(px, BLUR_DETECT_PX) if faces else px    # small faces are found better in a bigger picture
    primary, _ = app.primary_path(conn, cid)
    img = None
    at = None
    if primary is not None:
        try:
            if m["kind"] == "video":
                from imagesorter.stages.understand import grab

                ffmpeg = tools.find_ffmpeg(get_setting(conn, "ffmpeg"))
                dur = float(m["duration_s"] or 0)
                at = float(args["at"]) if args.get("at") is not None else dur / 2
                at = max(0.0, min(at, max(dur - 0.1, 0.0)))
                if ffmpeg:
                    img = grab(ffmpeg, primary, at, width=work_px)
            else:
                img = open_photo(primary, work_px, tools.find_exiftool(get_setting(conn, "exiftool")))
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
            log.warning("picture for Claude failed: %s", cid, exc_info=True)
            img, at = None, None
    note_text = None
    if img is None and m["kind"] == "video":
        from imagesorter.stages import frames

        found = frames.nearest(app.data_dir, cid, float(args["at"]) if args.get("at") is not None else None)
        if found is not None:
            at, path = found
            with Image.open(path) as f:
                img = f.convert("RGB")
            times = ", ".join(f"{t:g}" for t, _ in frames.kept(app.data_dir, cid))
            note_text = (f"The drive is not connected: this is the frame kept on this PC nearest to the time asked "
                         f"(frames are kept at {times} s)")
    if img is None:
        thumb = thumb_path(app.data_dir, cid)
        if not thumb.is_file():
            raise ToolError("The drive with this file is not connected and there is no preview of it.")
        with Image.open(thumb) as t:
            img = t.convert("RGB")
        note_text = "The drive is not connected: this is the small preview."
    img = img.convert("RGB")
    notes = [note_text] if note_text else []
    if faces is not None:
        img, blurred = blur_unnamed(conn, faces, cid, img)
        if blurred:
            notes.append(f"{blurred} face{'s' if blurred > 1 else ''} of people without a name blurred")
    img.thumbnail((px, px))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=80)
    label = f"{m['kind']} {cid.split(':', 1)[1]}" + (f" at {at:.1f} s" if at is not None else "")
    content = [{"type": "text", "text": ". ".join([label, *notes])},
               {"type": "image", "data": base64.b64encode(buf.getvalue()).decode("ascii"), "mimeType": "image/jpeg"}]
    return Result(content, items=1, pictures=1)


# ---------------------------------------------------------------------------
# Blurring the faces of people without a name
# ---------------------------------------------------------------------------
BLUR_DETECT_PX = 1024     # faces are looked for in a picture this big, then it is made smaller
BLUR_MIN_SCORE = 0.6      # lower than for People: better one blurred patch too many than a face missed
BLUR_KEEP = 0.45          # cosine to a named person's face in this item to stay sharp (People uses 0.363)


def face_model(data_dir):
    from imagesorter.ai import faces as ai_faces
    from imagesorter.ai import models as ai_models

    if not ai_models.is_ready(data_dir, ai_faces.FACES):
        return None
    return ai_faces.get_model(ai_models.model_dir(data_dir, ai_faces.FACES))


def blur_unnamed(conn: sqlite3.Connection, model, cid: str, img):
    """Blur every face in the picture that is not one of the people named in this item.

    Faces are found again in the picture that is sent (it may be another moment of a
    video than the ones People looked at) and compared with the named faces stored for
    this item. Anything not clearly a named person is blurred, hidden people included.
    Returns the picture and how many faces were blurred.
    """
    import numpy as np
    from PIL import Image, ImageDraw, ImageFilter

    found = model.detect(img, min_score=BLUR_MIN_SCORE)
    if not found:
        return img, 0
    named = [np.frombuffer(r[0], np.float16).astype(np.float32) for r in conn.execute(
        "SELECT f.vec FROM faces f JOIN persons p ON p.person_id=f.person_id"
        " WHERE f.content_id=? AND p.hidden=0 AND p.name IS NOT NULL AND p.name<>''", (cid,))]
    keep: set[int] = set()
    if named:
        known = np.stack(named)
        readable = [i for i, f in enumerate(found) if f.size >= 24]
        vecs = model.vectors(img, [found[i] for i in readable])
        for i, v in zip(readable, vecs, strict=True):
            if float((known @ v).max()) >= BLUR_KEEP:
                keep.add(i)
    out = img.copy()
    blurred = 0
    for i, f in enumerate(found):
        if i in keep:
            continue
        x, y, w, h = f.box
        # A bit more than the face (hair, ears), as an ellipse.
        x1, y1 = max(0, int(x - 0.2 * w)), max(0, int(y - 0.25 * h))
        x2, y2 = min(img.width, int(x + 1.2 * w)), min(img.height, int(y + 1.15 * h))
        if x2 - x1 < 2 or y2 - y1 < 2:
            continue
        patch = out.crop((x1, y1, x2, y2))
        # Pixelate, then blur: nothing of the face can be read back.
        small = patch.resize((max(1, patch.width // 12), max(1, patch.height // 12)))
        patch = small.resize(patch.size).filter(ImageFilter.GaussianBlur(max(2, patch.width // 10)))
        mask = Image.new("L", patch.size, 0)
        ImageDraw.Draw(mask).ellipse((0, 0, patch.width - 1, patch.height - 1), fill=255)
        out.paste(patch, (x1, y1), mask)
        blurred += 1
    return out, blurred


HANDLERS: dict[str, Callable] = {
    "library_overview": library_overview, "search": search, "get_item": get_item, "find_similar": find_similar,
    "list_people": list_people, "list_places": list_places, "get_picture": get_picture,
}


# ---------------------------------------------------------------------------
# The library without the app window (what the MCP bridge uses)
# ---------------------------------------------------------------------------
class Local:
    """Reads the index directly, so Claude can search while ImageSorter is closed.

    SQLite (WAL) lets this read while the app indexes. Only the sharing log and
    which drives are connected are written.
    """

    VOLUME_CHECK_S = 10

    def __init__(self, data_dir) -> None:
        self.data_dir = Path(data_dir)
        self.db_path = self.data_dir / "index.sqlite"
        self._conn: sqlite3.Connection | None = None
        self._search = None
        self._volumes_checked = 0.0

    def exists(self) -> bool:
        return self.db_path.is_file()

    @property
    def search(self):
        if self._search is None:
            from imagesorter.search import Search

            self._search = Search(self.data_dir)
        return self._search

    @contextmanager
    def db(self):
        from imagesorter.db import connect
        from imagesorter.volumes import default_resolver, refresh_volumes

        if self._conn is None:
            self._conn = connect(self.db_path)
        if time.monotonic() - self._volumes_checked > self.VOLUME_CHECK_S:
            self._volumes_checked = time.monotonic()
            try:
                with transaction(self._conn):
                    refresh_volumes(self._conn, default_resolver())
            except (OSError, sqlite3.Error):
                log.warning("could not check the drives", exc_info=True)
        yield self._conn

    def primary_path(self, conn, cid: str):
        return library.files_of(conn, cid)

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None


# ---------------------------------------------------------------------------
# A library on a NAS: Claude Desktop on a PC asks it through the bridge (mcp.py --nas)
# ---------------------------------------------------------------------------
KEY_ENV = "IMAGESORTER_NAS_KEY"


def _key_hash(key: str) -> str:
    import hashlib

    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def new_key(conn: sqlite3.Connection, name: str) -> str:
    """A key for one PC's Claude Desktop (only its hash is kept). It opens the Claude tools, nothing else."""
    import secrets

    key = "isk_" + secrets.token_urlsafe(32)
    name = " ".join((name or "").split())[:60] or "A PC"
    with transaction(conn):
        conn.execute("INSERT INTO claude_keys(name, key_hash, created_at) VALUES (?,?,?)", (name, _key_hash(key), time.time()))
    return key


def key_for(conn: sqlite3.Connection, key: str | None) -> dict | None:
    if not key or len(key) > 200:
        return None
    r = conn.execute("SELECT key_id, name, last_used FROM claude_keys WHERE key_hash=?", (_key_hash(key),)).fetchone()
    if r is None:
        return None
    if not r["last_used"] or time.time() - r["last_used"] > 60:
        with transaction(conn):
            conn.execute("UPDATE claude_keys SET last_used=? WHERE key_id=?", (time.time(), r["key_id"]))
    return {"id": r["key_id"], "name": r["name"]}


def keys(conn: sqlite3.Connection) -> list[dict]:
    return [{"id": r["key_id"], "name": r["name"], "added": r["created_at"], "last_used": r["last_used"]}
            for r in conn.execute("SELECT * FROM claude_keys ORDER BY key_id")]


def remove_key(conn: sqlite3.Connection, key_id: int) -> bool:
    with transaction(conn):
        return conn.execute("DELETE FROM claude_keys WHERE key_id=?", (key_id,)).rowcount > 0


class RemoteError(Exception):
    pass


class Remote:
    """The library of ImageSorter on a NAS, asked over the network with a key (no index on this PC)."""

    TIMEOUT_S = 180

    def __init__(self, url: str, key: str) -> None:
        url = (url or "").strip()
        if not url:
            raise RemoteError("No address for ImageSorter on the NAS.")
        if "://" not in url:
            url = "http://" + url
        self.url = url.rstrip("/")
        self.key = (key or "").strip()
        if not self.key:
            raise RemoteError(f"No key for {self.url}: make one in ImageSorter on the NAS (Settings, Ask Claude).")

    def _post(self, path: str, body: dict) -> dict:
        import urllib.error
        import urllib.request

        req = urllib.request.Request(self.url + path, data=json.dumps(body).encode("utf-8"), method="POST",
                                     headers={"Content-Type": "application/json", "Authorization": f"Bearer {self.key}",
                                              "User-Agent": "ImageSorter-mcp"})
        try:
            with urllib.request.urlopen(req, timeout=self.TIMEOUT_S) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            try:
                msg = json.loads(e.read().decode("utf-8")).get("error")
            except (ValueError, UnicodeDecodeError, AttributeError):
                msg = None
            if e.code == 401:
                raise RemoteError(f"ImageSorter on the NAS ({self.url}) did not accept the key: it was removed there, "
                                  "or mistyped. Make a new one in ImageSorter on the NAS (Settings, Ask Claude).") from e
            raise RemoteError(f"ImageSorter on the NAS ({self.url}) answered: {msg or e.reason}") from e
        except (OSError, ValueError) as e:
            raise RemoteError(f"Could not reach ImageSorter on the NAS at {self.url}: {getattr(e, 'reason', e)}. "
                              "Is the NAS on, and this PC in the same network (or in Tailscale)?") from e

    def tools(self) -> list[dict]:
        return self._post("/api/claude/tools", {})["tools"]

    def call(self, name: str, args: dict) -> dict:
        return self._post("/api/claude/tool", {"name": name, "arguments": args})


# ---------------------------------------------------------------------------
# Claude Desktop
# ---------------------------------------------------------------------------
SERVER_NAME = "imagesorter"
SYSTEM = "windows" if os.name == "nt" else "mac" if sys.platform == "darwin" else "linux"


def bridge_command(data_dir, nas: tuple[str, str] | None = None) -> dict:
    """How Claude Desktop starts the bridge: the entry for its mcpServers. With nas=(address, key)
    the bridge asks ImageSorter on that NAS instead of the index on this PC."""
    from imagesorter.paths import default_data_dir

    if getattr(sys, "frozen", False):
        exe = Path(sys.executable).with_name("ImageSorter-mcp.exe" if os.name == "nt" else "ImageSorter-mcp")
        entry: dict = {"command": str(exe), "args": []}
    else:
        entry = {"command": sys.executable, "args": ["-m", "imagesorter.mcp"]}
    if nas:
        entry["args"] += ["--nas", Remote(*nas).url]
        entry["env"] = {KEY_ENV: nas[1].strip()}
    elif Path(data_dir).resolve() != default_data_dir().resolve():
        entry["args"] += ["--data-dir", str(Path(data_dir).resolve())]
    return entry


def entry_nas(entry) -> str | None:
    """The NAS address a Claude Desktop entry of ours asks, or None for this PC's library."""
    args = entry.get("args") if isinstance(entry, dict) else None
    if isinstance(args, list) and "--nas" in args and args.index("--nas") + 1 < len(args):
        return args[args.index("--nas") + 1]
    return None


def desktop_configs() -> list[Path]:
    """Claude Desktop's config files on this PC, existing ones first.

    On Windows, Claude Desktop installed from the Microsoft Store (MSIX) keeps
    it in its package folder instead of %APPDATA%.
    """
    home = Path.home()
    if SYSTEM == "windows":
        roaming = Path(os.environ.get("APPDATA") or home / "AppData" / "Roaming")
        local = Path(os.environ.get("LOCALAPPDATA") or home / "AppData" / "Local")
        found = [roaming / "Claude" / "claude_desktop_config.json"]
        found += sorted((local / "Packages").glob("Claude_*/LocalCache/Roaming/Claude/claude_desktop_config.json"))
    elif SYSTEM == "mac":
        found = [home / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"]
    else:
        found = [Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config") / "Claude" / "claude_desktop_config.json"]
    return sorted(found, key=lambda p: not p.is_file())


def desktop_state(data_dir) -> dict:
    entry = bridge_command(data_dir)
    configs = []
    nas = None
    for path in desktop_configs():
        added = False
        if path.is_file():
            try:
                cfg = json.loads(path.read_text(encoding="utf-8") or "{}")
                have = (cfg.get("mcpServers") or {}).get(SERVER_NAME)
                if isinstance(have, dict) and have.get("command") == entry["command"] and entry_nas(have):
                    added, nas = True, entry_nas(have)
                else:
                    added = have == entry
            except (OSError, ValueError, AttributeError):
                pass
        configs.append({"path": str(path), "exists": path.is_file(), "added": added})
    return {
        "entry": entry,
        "snippet": json.dumps({"mcpServers": {SERVER_NAME: entry}}, indent=2),
        "configs": configs,
        "added": any(c["added"] for c in configs),
        "nas": nas,                      # Claude Desktop asks ImageSorter on this NAS, not this PC
        # Claude Desktop makes its folder when it first runs.
        "installed": any(Path(c["path"]).parent.is_dir() for c in configs),
    }


def add_to_desktop(data_dir, nas: tuple[str, str] | None = None) -> list[str]:
    """Add ImageSorter to every Claude Desktop config (keeping a backup); returns the files changed."""
    entry = bridge_command(data_dir, nas)
    paths = [p for p in desktop_configs() if p.is_file()] or desktop_configs()[:1]
    changed = []
    for path in paths:
        cfg: dict = {}
        if path.is_file():
            raw = path.read_text(encoding="utf-8")
            try:
                cfg = json.loads(raw) if raw.strip() else {}
            except ValueError as e:
                raise ValueError(f"Claude Desktop's settings file is not valid JSON, so it was not changed: {path}") from e
            if not isinstance(cfg, dict):
                raise ValueError(f"Claude Desktop's settings file looks unusual, so it was not changed: {path}")
            path.with_name(path.name + ".before-imagesorter").write_text(raw, encoding="utf-8")
        servers = cfg.get("mcpServers")
        if not isinstance(servers, dict):
            servers = cfg["mcpServers"] = {}
        servers[SERVER_NAME] = entry
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        os.replace(tmp, path)
        changed.append(str(path))
    return changed


def remove_from_desktop() -> list[str]:
    changed = []
    for path in desktop_configs():
        if not path.is_file():
            continue
        try:
            raw = path.read_text(encoding="utf-8")
            cfg = json.loads(raw) if raw.strip() else {}
        except (OSError, ValueError):
            continue
        if isinstance(cfg, dict) and isinstance(cfg.get("mcpServers"), dict) and SERVER_NAME in cfg["mcpServers"]:
            del cfg["mcpServers"][SERVER_NAME]
            tmp = path.with_name(path.name + ".tmp")
            tmp.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            os.replace(tmp, path)
            changed.append(str(path))
    return changed
