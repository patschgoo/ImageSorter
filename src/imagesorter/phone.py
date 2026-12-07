"""The phone page: ImageSorter in the phone's browser, over Tailscale.

When turned on (Settings, Phone), a second small web server listens on this
PC's Tailscale address only (tailscale.py), never on the home network or the
internet. It serves a page made for phones (ui/m.html) and a read-only part of
the app's API: search, the timeline, a photo or video, people and places.
The only changes a phone can make are stars (favourites) and albums, and only
while "Phones may star photos and add them to albums" is on (it is by default).
Nothing on the drives is ever changed from the phone.

A phone is paired once: Settings shows a QR code with a one-time code (valid for
10 minutes); the page trades it for a key of its own, which it keeps. Settings
lists the paired phones and can remove them. Only a hash of each key is stored.

Syncthing: a folder that Syncthing keeps in step with the phone's camera folder
has a `.stfolder` folder in it. Such folders are checked for new files every few
minutes, so new phone photos come into the library by themselves.
"""

from __future__ import annotations

import hashlib
import os
import secrets
import sqlite3
import threading
import time
from pathlib import Path

from imagesorter.db import get_setting, set_setting, setting_bool, transaction

DEFAULT_PORT = 47380
PAIR_MINUTES = 10
MAX_WRONG_CODES = 20        # wrong pairing codes before the current one stops working
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"   # no 0/O, 1/I
SYNC_CHECK_S = 120          # how often a Syncthing folder is looked at for new files



def enabled(conn: sqlite3.Connection) -> bool:
    return setting_bool(conn, "phone", False)


def port(conn: sqlite3.Connection) -> int:
    value = get_setting(conn, "phone_port") or ""
    return int(value) if value.isdigit() and 1024 <= int(value) <= 65535 else DEFAULT_PORT


def set_enabled(conn: sqlite3.Connection, on: bool) -> None:
    with transaction(conn):
        set_setting(conn, "phone", "yes" if on else "no")


def can_edit(conn: sqlite3.Connection) -> bool:
    """May a paired phone star photos and put them in albums?"""
    return setting_bool(conn, "phone_edit", True)


def set_can_edit(conn: sqlite3.Connection, on: bool) -> None:
    with transaction(conn):
        set_setting(conn, "phone_edit", "yes" if on else "no")


def https_wanted(conn: sqlite3.Connection) -> bool:
    """Serve the page over HTTPS too, with a Tailscale certificate (tailscale.cert), when one can be had."""
    return setting_bool(conn, "phone_https", True)


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


# -- pairing -----------------------------------------------------------------------------
class Pairing:
    """The one pairing code that is valid right now (a new one replaces it)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.code: str | None = None
        self.expires = 0.0
        self.wrong = 0

    def new(self) -> tuple[str, float]:
        with self._lock:
            self.code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(8))
            self.expires = time.time() + PAIR_MINUTES * 60
            self.wrong = 0
            return self.code, self.expires

    def use(self, code: str) -> bool:
        """True once for the right code; the code is used up."""
        code = (code or "").strip().upper().replace("-", "").replace(" ", "")
        with self._lock:
            if not self.code or time.time() > self.expires:
                return False
            if not secrets.compare_digest(code, self.code):
                self.wrong += 1
                if self.wrong >= MAX_WRONG_CODES:
                    self.code = None
                return False
            self.code = None
            return True

    def cancel(self) -> None:
        with self._lock:
            self.code = None


def add_device(conn: sqlite3.Connection, name: str) -> str:
    """Remember a phone; returns its key (only the hash is stored)."""
    key = secrets.token_urlsafe(32)
    name = " ".join((name or "").split())[:60] or "Phone"
    with transaction(conn):
        conn.execute("INSERT INTO phone_devices(name, key_hash, created_at) VALUES (?,?,?)",
                     (name, _hash(key), time.time()))
    return key


def device_for(conn: sqlite3.Connection, key: str | None) -> dict | None:
    if not key or len(key) > 200:
        return None
    row = conn.execute("SELECT device_id, name, last_seen FROM phone_devices WHERE key_hash=?", (_hash(key),)).fetchone()
    if row is None:
        return None
    if not row["last_seen"] or time.time() - row["last_seen"] > 60:
        with transaction(conn):
            conn.execute("UPDATE phone_devices SET last_seen=? WHERE device_id=?", (time.time(), row["device_id"]))
    return {"id": row["device_id"], "name": row["name"]}


def devices(conn: sqlite3.Connection) -> list[dict]:
    return [{"id": r["device_id"], "name": r["name"], "added": r["created_at"], "last_seen": r["last_seen"]}
            for r in conn.execute("SELECT * FROM phone_devices ORDER BY device_id")]


def remove_device(conn: sqlite3.Connection, device_id: int) -> bool:
    with transaction(conn):
        return conn.execute("DELETE FROM phone_devices WHERE device_id=?", (device_id,)).rowcount > 0


def qr_svg(text: str) -> str:
    import segno

    return segno.make(text, error="m").svg_inline(scale=5, border=2, dark="#111", light="#fff", omitsize=True)


# -- Syncthing ---------------------------------------------------------------------------
def synced_roots(conn: sqlite3.Connection) -> list[dict]:
    """Folders in the library that Syncthing keeps in step (they hold a .stfolder)."""
    from imagesorter.paths import join_rel, long_path

    out = []
    for r in conn.execute(
            "SELECT r.root_id, r.rel_path, v.last_mount, v.is_online FROM roots r JOIN volumes v USING (volume_id)"):
        if not r["is_online"] or not r["last_mount"]:
            continue
        path = join_rel(r["last_mount"], r["rel_path"])
        try:
            synced = Path(long_path(path), ".stfolder").is_dir()
        except OSError:
            synced = False
        if synced:
            out.append({"id": r["root_id"], "path": path})
    return out


SKIP_NAMES = (".stfolder", ".stversions", ".stignore")


def folder_mark(path: str) -> tuple[int, int, int]:
    """A cheap fingerprint of a folder (files, bytes, newest change) to see whether Syncthing
    brought something new, without asking Syncthing itself."""
    from imagesorter.paths import long_path

    count = size = newest = 0
    todo = [long_path(path)]
    while todo:
        try:
            with os.scandir(todo.pop()) as it:
                for e in it:
                    name = e.name
                    if name in SKIP_NAMES or name.startswith(".syncthing.") or name.endswith(".tmp"):
                        continue
                    try:
                        if e.is_dir(follow_symlinks=False):
                            todo.append(e.path)
                        elif e.is_file(follow_symlinks=False):
                            st = e.stat(follow_symlinks=False)
                            count += 1
                            size += st.st_size
                            newest = max(newest, st.st_mtime_ns)
                    except OSError:
                        continue
        except OSError:
            continue
    return count, size, newest
