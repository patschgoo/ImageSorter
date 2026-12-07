"""Favourites and albums.

Both are kept by content (the c1: id), not by file, so they stay when a file is moved,
renamed or copied to another drive, and they are part of the backup file (backup.py).
"""

from __future__ import annotations

import sqlite3
import time

from imagesorter.db import transaction
from imagesorter.library import PRESENT

NAME_MAX = 80


class AlbumError(ValueError):
    pass


def _clean_name(name) -> str:
    name = " ".join(str(name or "").split())[:NAME_MAX]
    if not name:
        raise AlbumError("Give the album a name.")
    return name


# -- favourites -----------------------------------------------------------------------------

def set_favorite(conn: sqlite3.Connection, cids: list[str], on: bool) -> int:
    with transaction(conn):
        if on:
            conn.executemany("INSERT OR IGNORE INTO favorites(content_id, added_at) VALUES (?, ?)",
                             [(c, time.time()) for c in cids])
        else:
            conn.executemany("DELETE FROM favorites WHERE content_id=?", [(c,) for c in cids])
    return len(cids)


def is_favorite(conn: sqlite3.Connection, cid: str) -> bool:
    return conn.execute("SELECT 1 FROM favorites WHERE content_id=?", (cid,)).fetchone() is not None


def favorite_count(conn: sqlite3.Connection) -> int:
    return conn.execute(
        f"SELECT COUNT(*) FROM favorites fv JOIN media m USING (content_id) WHERE {PRESENT}").fetchone()[0]


# -- albums ---------------------------------------------------------------------------------

def albums(conn: sqlite3.Connection) -> list[dict]:
    """Every album with how many items it has and a cover (its newest item)."""
    rows = conn.execute(
        f"""SELECT a.album_id, a.name, a.created_at,
                   (SELECT COUNT(*) FROM album_items ai JOIN media m USING (content_id)
                     WHERE ai.album_id=a.album_id AND {PRESENT}) AS n,
                   (SELECT m.content_id FROM album_items ai JOIN media m USING (content_id)
                     WHERE ai.album_id=a.album_id AND {PRESENT} ORDER BY m.taken_sort DESC LIMIT 1) AS cover
            FROM albums a ORDER BY a.name COLLATE NOCASE"""
    ).fetchall()
    return [{"id": r["album_id"], "name": r["name"], "count": r["n"],
             "cover": r["cover"].split(":", 1)[1] if r["cover"] else None} for r in rows]


def album(conn: sqlite3.Connection, album_id: int) -> dict:
    r = conn.execute("SELECT album_id, name FROM albums WHERE album_id=?", (album_id,)).fetchone()
    if r is None:
        raise KeyError(album_id)
    return {"id": r["album_id"], "name": r["name"]}


def create(conn: sqlite3.Connection, name: str) -> int:
    name = _clean_name(name)
    with transaction(conn):
        same = conn.execute("SELECT album_id FROM albums WHERE name=? COLLATE NOCASE", (name,)).fetchone()
        if same:
            return same[0]
        return conn.execute("INSERT INTO albums(name, created_at) VALUES (?, ?)", (name, time.time())).lastrowid


def find_or_make(conn: sqlite3.Connection, album_id, name, was, may_make: bool) -> int | None:
    """The PC album for an album the phone app keeps (phone_marks in server.py).

    By its number when it still exists: renamed to `name` when the phone renamed it and the PC still has
    the name the phone had (`was`), so a rename on the PC wins. Otherwise by name, made new when
    `may_make` (there are photos to put in); None when it is gone and there is nothing to put in.
    """
    name = _clean_name(name)
    if isinstance(album_id, int) and not isinstance(album_id, bool):
        r = conn.execute("SELECT name FROM albums WHERE album_id=?", (album_id,)).fetchone()
        if r is not None:
            if was and r["name"] == " ".join(str(was).split())[:NAME_MAX] and r["name"] != name:
                rename(conn, album_id, name)
            return album_id
    if may_make:
        return create(conn, name)
    same = conn.execute("SELECT album_id FROM albums WHERE name=? COLLATE NOCASE", (name,)).fetchone()
    return same[0] if same else None


def rename(conn: sqlite3.Connection, album_id: int, name: str) -> None:
    name = _clean_name(name)
    album(conn, album_id)
    with transaction(conn):
        conn.execute("UPDATE albums SET name=? WHERE album_id=?", (name, album_id))


def delete(conn: sqlite3.Connection, album_id: int) -> None:
    """Delete the album, not the photos and videos in it."""
    with transaction(conn):
        conn.execute("DELETE FROM album_items WHERE album_id=?", (album_id,))
        conn.execute("DELETE FROM albums WHERE album_id=?", (album_id,))


def add(conn: sqlite3.Connection, album_id: int, cids: list[str]) -> int:
    album(conn, album_id)
    with transaction(conn):
        before = conn.total_changes
        conn.executemany("INSERT OR IGNORE INTO album_items(album_id, content_id, added_at) VALUES (?, ?, ?)",
                         [(album_id, c, time.time()) for c in cids])
        return conn.total_changes - before


def remove(conn: sqlite3.Connection, album_id: int, cids: list[str]) -> int:
    with transaction(conn):
        before = conn.total_changes
        conn.executemany("DELETE FROM album_items WHERE album_id=? AND content_id=?", [(album_id, c) for c in cids])
        return conn.total_changes - before


def albums_of(conn: sqlite3.Connection, cid: str) -> list[dict]:
    rows = conn.execute(
        "SELECT a.album_id, a.name FROM album_items ai JOIN albums a USING (album_id)"
        " WHERE ai.content_id=? ORDER BY a.name COLLATE NOCASE", (cid,)).fetchall()
    return [{"id": r["album_id"], "name": r["name"]} for r in rows]
