"""Queries over the library shared by the timeline and smart search."""

from __future__ import annotations

import re
import sqlite3

from imagesorter.paths import join_rel
from imagesorter.volumes import describe

PRESENT = "EXISTS (SELECT 1 FROM files f WHERE f.content_id=m.content_id AND f.status='present')"
# Only the file's own modified time (or nothing) says when: often the day it was copied, not taken.
# These are shown at the end as "No date" and left out of dates, years and date ranges.
# An original with an edit of it present is stacked behind the edit (edits.py): the edit is shown.
NOT_STACKED = ("NOT EXISTS (SELECT 1 FROM edit_pairs e JOIN files f ON f.content_id=e.edited AND f.status='present'"
               " WHERE e.original=m.content_id)")
UNDATED = "(m.time_source IS NULL OR m.time_source='mtime')"
DATED = f"NOT {UNDATED}"
NEWEST_FIRST = f"{UNDATED}, m.taken_sort DESC"
OLDEST_FIRST = f"{UNDATED}, m.taken_sort ASC"


def like(term: str) -> str:
    return "%" + like_prefix(term)


def like_prefix(text: str) -> str:
    """A LIKE pattern (with ESCAPE '\\') for values that start with text."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def fts_term(term: str) -> str:
    """One search word as an FTS5 prefix query ("rech" finds "Rechnung")."""
    return '"' + term.replace('"', '""') + '"*'


def terms_of(text: str | None) -> list[str]:
    return [t for t in (text or "").split() if t][:8]


def filter_sql(q: dict, terms: list[str] | None = None) -> tuple[str, list]:
    """WHERE clause for the timeline filters (kind, source, year) and words.

    Every word must match the file or folder name, camera, app, date, the
    text found in the picture, what is said in the video or its description.
    """
    where = [PRESENT]
    args: list = []
    if str(q.get("originals") or "") not in ("1", "yes", "true"):
        where.append(NOT_STACKED)
    kind = q.get("kind")
    if kind in ("photo", "video"):
        where.append("m.kind=?")
        args.append(kind)
    source = q.get("source")
    if source == "unknown":
        where.append("m.source_app IS NULL")
    elif source:
        where.append("m.source_app=?")
        args.append(source)
    else:
        where.append("(m.source_app IS NULL OR m.source_app<>'sticker')")
    year = q.get("year", "")
    if year == "unknown":
        where.append(UNDATED)
    elif re.fullmatch(r"\d{4}", year or ""):
        where.append(DATED)
        where.append("substr(m.taken_sort,1,4)=?")
        args.append(year)
    # A date range, by local date ("2024-08-01" to "2024-08-31", both included).
    start, end = q.get("from"), q.get("to")
    if any(re.fullmatch(r"\d{4}(-\d{2}(-\d{2})?)?", v or "") for v in (start, end)):
        where.append(DATED)
    if re.fullmatch(r"\d{4}(-\d{2}(-\d{2})?)?", start or ""):
        where.append("m.taken_sort >= ?")
        args.append(start)
    if re.fullmatch(r"\d{4}(-\d{2}(-\d{2})?)?", end or ""):
        where.append("m.taken_sort < ?")
        args.append(end + "\uffff")    # the whole last day (or month, or year)
    md = q.get("md")                   # this day in every year: "12-24"
    if re.fullmatch(r"\d{2}-\d{2}", md or ""):
        where.append(f"{DATED} AND substr(m.taken_sort, 6, 5)=?")
        args.append(md)
    made = q.get("made")
    if made in ("camera", "screenshot", "screen_recording", "download"):
        where.append("EXISTS (SELECT 1 FROM media_kind o WHERE o.content_id=m.content_id AND o.origin=?)")
        args.append(made)
    elif made == "unknown":
        where.append("NOT EXISTS (SELECT 1 FROM media_kind o WHERE o.content_id=m.content_id AND o.origin IS NOT NULL)")
    if str(q.get("fav") or "") in ("1", "yes", "true"):
        where.append("m.content_id IN (SELECT content_id FROM favorites)")
    for aid in _ids(q.get("album")):
        where.append("m.content_id IN (SELECT content_id FROM album_items WHERE album_id=?)")
        args.append(aid)
    for pid in _ids(q.get("person")):
        where.append("m.content_id IN (SELECT content_id FROM faces WHERE person_id=?)")
        args.append(pid)
    tags = q.get("tag") or []
    for tag in [tags] if isinstance(tags, str) else tags:
        if tag:
            where.append("m.content_id IN (SELECT content_id FROM media_tags WHERE tag=?)")
            args.append(str(tag).lower())
    for gid in _ids(q.get("place")):
        where.append("m.content_id IN (SELECT content_id FROM media_place WHERE place_id=?)")
        args.append(gid)
    for gid in _ids(q.get("city")):        # a big city with its districts (from a name in the search)
        from imagesorter import places

        sql, a = places.city_sql(gid)
        where.append(f"m.content_id IN (SELECT content_id FROM media_place WHERE {sql})")
        args += a
    when = q.get("when")                   # "June 2023" in the search: taken then, or a folder or file called so
    if isinstance(when, tuple):
        names = " AND ".join("f.rel_path LIKE ? ESCAPE '\\'" for _ in when[1].split())
        where.append(f"(({DATED} AND substr(m.taken_sort, 1, ?)=?) OR EXISTS"
                     f" (SELECT 1 FROM files f WHERE f.content_id=m.content_id AND {names}))")
        args += [len(when[0]), when[0], *(like(w) for w in when[1].split())]
    areas = q.get("area") or []
    for area in [areas] if isinstance(areas, str) else areas:
        if area:
            where.append("m.content_id IN (SELECT content_id FROM media_place WHERE area=?)")
            args.append(str(area))
    countries = q.get("country") or []
    for cc in [countries] if isinstance(countries, str) else countries:
        if re.fullmatch(r"[A-Z]{2}", cc or ""):
            where.append("m.content_id IN (SELECT content_id FROM media_place WHERE cc=?)")
            args.append(cc)
    box = q.get("bbox")
    if box:
        try:
            s_, w_, n_, e_ = (float(v) for v in str(box).split(","))
        except ValueError:
            s_ = None
        if s_ is not None:
            where.append("m.content_id IN (SELECT content_id FROM media_place WHERE lat BETWEEN ? AND ? AND lon BETWEEN ? AND ?)")
            args += [s_, n_, w_, e_]
    for term in terms or []:
        p = like(term)
        where.append(
            "(EXISTS (SELECT 1 FROM files f WHERE f.content_id=m.content_id AND f.rel_path LIKE ? ESCAPE '\\')"
            " OR m.make LIKE ? ESCAPE '\\' OR m.model LIKE ? ESCAPE '\\' OR m.source_app LIKE ? ESCAPE '\\'"
            " OR m.taken_sort LIKE ? ESCAPE '\\'"
            " OR m.content_id IN (SELECT content_id FROM media_text WHERE media_text MATCH ?)"
            " OR m.content_id IN (SELECT s.content_id FROM speech_text JOIN speech s ON s.line_id=speech_text.rowid"
            "  WHERE speech_text MATCH ?)"
            " OR m.content_id IN (SELECT d.content_id FROM description_text JOIN descriptions d"
            "  ON d.desc_id=description_text.rowid WHERE description_text MATCH ?)"
            " OR m.content_id IN (SELECT fc.content_id FROM faces fc JOIN persons ps USING (person_id)"
            "  WHERE ps.name LIKE ? ESCAPE '\\')"
            " OR m.content_id IN (SELECT content_id FROM media_place"
            "  WHERE city LIKE ? ESCAPE '\\' OR area LIKE ? ESCAPE '\\' OR region LIKE ? ESCAPE '\\'"
            "  OR country LIKE ? ESCAPE '\\'))"
        )
        args += [p] * 5 + [fts_term(term)] * 3 + [p] * 5
    return " AND ".join(where), args


def _ids(value) -> list[int]:
    """Ids from a query value: '12', 12, or a list of them."""
    if value in (None, ""):
        return []
    items = value if isinstance(value, (list, tuple)) else [value]
    out = []
    for v in items:
        try:
            out.append(int(v))
        except (TypeError, ValueError):
            continue
    return out


TILE_COLUMNS = """
    m.content_id, m.kind, m.taken_sort, m.time_source, m.source_app, m.width, m.height, m.duration_s,
    (SELECT o.origin FROM media_kind o WHERE o.content_id=m.content_id) AS origin,
    EXISTS (SELECT 1 FROM files f JOIN volumes v USING (volume_id)
             WHERE f.content_id=m.content_id AND f.status='present' AND v.is_online=1) AS online,
    EXISTS (SELECT 1 FROM stage_state s
             WHERE s.content_id=m.content_id AND s.stage='thumbs' AND s.status='done') AS thumb,
    EXISTS (SELECT 1 FROM edit_pairs e JOIN files f ON f.content_id=e.original AND f.status='present'
             WHERE e.edited=m.content_id) AS stacked
"""


def tile(r: sqlite3.Row) -> dict:
    return {
        "id": r["content_id"].split(":", 1)[1], "kind": r["kind"], "taken": r["taken_sort"],
        "time_source": r["time_source"], "source": r["source_app"], "w": r["width"], "h": r["height"],
        "duration": r["duration_s"], "online": bool(r["online"]), "thumb": bool(r["thumb"]),
        "made": r["origin"], "stacked": bool(r["stacked"]),
    }


def tiles_for(conn: sqlite3.Connection, content_ids: list[str]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for i in range(0, len(content_ids), 500):
        chunk = content_ids[i:i + 500]
        rows = conn.execute(
            f"SELECT {TILE_COLUMNS} FROM media m WHERE m.content_id IN ({','.join('?' * len(chunk))})", chunk
        ).fetchall()
        out.update({r["content_id"]: tile(r) for r in rows})
    return out


def picture_text(conn: sqlite3.Connection, content_id: str) -> str | None:
    row = conn.execute("SELECT text FROM media_text WHERE content_id=?", (content_id,)).fetchone()
    return row[0] if row else None


def files_of(conn: sqlite3.Connection, content_id: str) -> tuple[str | None, list[dict]]:
    """The file to open (None while its drive is not connected) and every copy of it."""
    rows = conn.execute(
        "SELECT f.rel_path, f.status, v.label, v.last_mount, v.is_online, v.fs FROM files f"
        " JOIN volumes v USING (volume_id) WHERE f.content_id=? ORDER BY f.status='present' DESC, v.is_online DESC, f.file_id",
        (content_id,),
    ).fetchall()
    files, primary = [], None
    for r in rows:
        full = join_rel(r["last_mount"] or "", r["rel_path"])
        online = bool(r["is_online"]) and r["status"] == "present"
        files.append({"path": full, "status": r["status"], "online": online, "drive": describe(r)})
        if primary is None and online:
            primary = full
    return primary, files
