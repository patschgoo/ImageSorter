"""The phone page: ImageSorter in the phone's browser, over Tailscale.

When turned on (Settings, Phone), a second small web server listens on this
PC's Tailscale address only (tailscale.py), never on the home network or the
internet. It serves a page made for phones (ui/m.html) and a read-only part of
the app's API: search, the timeline, a photo or video, people and places.
The only changes a phone can make are stars (favourites) and albums, and only
while "Phones may star photos and add them to albums" is on (it is by default),
and, when turned on, adding new photos and videos (Upload, below). Nothing on the
drives is ever changed or deleted from the phone.

A phone is paired once: Settings shows a QR code with a one-time code (valid for
10 minutes); the page trades it for a key of its own, which it keeps. Settings
lists the paired phones and can remove them. Only a hash of each key is stored.

Upload: with "Upload from the phone" on, a paired phone (iPhone or Android, any
browser) can send photos and videos from its gallery. They are saved as they are
(HEIC, HEVC, RAW: no converting) in "Phone uploads/<phone>" inside a library
folder chosen in Settings, then that folder is scanned. A file the library already
has (the same content, anywhere) is not saved again. Only new files are written;
nothing already there is overwritten.

The Android app (android/ in the repository) is the phone page in a window of its own,
plus a backup: new photos and videos go to the PC by themselves, also when the app is
closed. It pairs with the same QR code, sends files in pieces (a dropped connection goes
on where it stopped), asks first which photos the PC already has (by content id, worked
out on the phone the way content_id.py does), and tells the PC what it backs up, which
Settings → Phone shows next to the phone.

Syncthing: a folder that Syncthing keeps in step with the phone's camera folder
has a `.stfolder` folder in it. Such folders are checked for new files every few
minutes, so new phone photos come into the library by themselves.
"""

from __future__ import annotations

import hashlib
import os
import secrets
import shutil
import sqlite3
import threading
import time
from pathlib import Path

from imagesorter import __version__
from imagesorter.db import get_setting, set_setting, setting_bool, transaction
from imagesorter.updates import version_key

DEFAULT_PORT = 47380
PAIR_MINUTES = 10
MAX_WRONG_CODES = 20        # wrong pairing codes before the current one stops working
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"   # no 0/O, 1/I
SYNC_CHECK_S = 120          # how often a Syncthing folder is looked at for new files
UPLOAD_DIR = "Phone uploads"
MAX_UPLOAD = 32 * 1024 ** 3  # bytes in one file (a long 4K video fits)
KEEP_FREE = 1024 ** 3       # an upload never fills the drive to the last gigabyte
BAD_NAME_CHARS = '<>:"/\\|?*'
APK_DOWNLOADS = "https://github.com/patschgoo/ImageSorter/releases/download/"
LAST_UNVERSIONED_APK = (0, 16, 1)   # releases up to this one have the APK as "ImageSorter-android.apk"


def apk_url(version: str | None = None) -> str:
    """The Android app of this PC's version on the release page (the QR code in Settings → Phone).
    The same version fits this PC; the app then updates itself to newer ones."""
    version = version or __version__
    name = "ImageSorter-android.apk" if version_key(version) <= LAST_UNVERSIONED_APK \
        else f"ImageSorter-{version}-android.apk"
    return f"{APK_DOWNLOADS}v{version}/{name}"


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


def can_upload(conn: sqlite3.Connection) -> bool:
    """May a paired phone (or a phone logged in to a NAS) add photos and videos?"""
    return setting_bool(conn, "phone_upload", False)


def upload_root(conn: sqlite3.Connection) -> int | None:
    """The library folder uploads go into (None: the first one)."""
    value = get_setting(conn, "phone_upload_root") or ""
    if value.isdigit() and conn.execute("SELECT 1 FROM roots WHERE root_id=?", (int(value),)).fetchone():
        return int(value)
    row = conn.execute("SELECT root_id FROM roots ORDER BY root_id LIMIT 1").fetchone()
    return int(row["root_id"]) if row else None


def set_upload(conn: sqlite3.Connection, on: bool | None = None, root_id: int | None = None) -> None:
    with transaction(conn):
        if on is not None:
            set_setting(conn, "phone_upload", "yes" if on else "no")
        if root_id is not None:
            if not conn.execute("SELECT 1 FROM roots WHERE root_id=?", (root_id,)).fetchone():
                raise ValueError("That folder is not in the library.")
            set_setting(conn, "phone_upload_root", str(root_id))


def root_path(conn: sqlite3.Connection, root_id: int) -> str | None:
    """Where a library folder is now (None while its drive is not connected)."""
    from imagesorter.paths import join_rel

    r = conn.execute("SELECT r.rel_path, v.last_mount, v.is_online FROM roots r JOIN volumes v USING (volume_id)"
                     " WHERE r.root_id=?", (root_id,)).fetchone()
    if r is None or not r["is_online"] or not r["last_mount"]:
        return None
    return join_rel(r["last_mount"], r["rel_path"])


def clean_name(name: str, fallback: str = "Phone") -> str:
    """A file or folder name that is safe on Windows, a NAS and macOS: no path, no reserved characters."""
    name = (name or "").replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join("_" if c in BAD_NAME_CHARS or ord(c) < 32 else c for c in name)
    name = " ".join(name.split()).strip(" .")
    stem, dot, ext = name.rpartition(".")
    if dot and stem.upper() in {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(10)), *(f"LPT{i}" for i in range(10))}:
        name = f"_{name}"
    if len(name) > 150:
        stem, dot, ext = name.rpartition(".")
        name = (stem[:140] + dot + ext[:9]) if dot else name[:150]
    return name or fallback


class UploadError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def save_upload(conn: sqlite3.Connection, folder: str, name: str, stream, length: int,
                mtime: float | None = None) -> dict:
    """Write one file from a phone into folder (made if needed). Returns {"status": "saved" | "known", "name"}.

    The file is written under a temporary name first and only renamed once it is complete, so a
    half-sent file (the phone locked, the connection dropped) is never taken into the library.
    "known": the library already has this photo or video (the same content), so it is not kept twice."""
    name, target = _checked(folder, name, length)
    part = target / f".{secrets.token_hex(6)}.upload"
    left = length
    try:
        with open(part, "wb") as f:
            while left > 0:
                chunk = stream.read(min(1024 * 1024, left))
                if not chunk:
                    break
                f.write(chunk)
                left -= len(chunk)
        if left:
            raise UploadError(400, f"{name} did not arrive completely.")
        return _finish(conn, part, target, name, mtime)
    except OSError as e:
        raise UploadError(507 if e.errno == 28 else 500, f"Could not save {name}: {e.strerror or e}") from e
    finally:
        try:
            part.unlink()
        except OSError:
            pass


def _checked(folder: str, name: str, length: int) -> tuple[str, Path]:
    """The safe name and the folder (made if needed) for a file of `length` bytes, or UploadError."""
    from imagesorter.mediatypes import kind_of
    from imagesorter.paths import long_path

    name = clean_name(name, "")
    if not name or kind_of(name) is None:
        raise UploadError(415, f"Only photos and videos can be uploaded ({name or 'no name'}).")
    if length <= 0:
        raise UploadError(400, f"{name} is empty.")
    if length > MAX_UPLOAD:
        raise UploadError(413, f"{name} is too big (over {MAX_UPLOAD // 1024 ** 3} GB).")
    target = Path(long_path(folder))
    try:
        target.mkdir(parents=True, exist_ok=True)
        free = shutil.disk_usage(target).free
    except OSError as e:
        raise UploadError(507 if e.errno == 28 else 403, f"Cannot write to {folder}: {e.strerror or e}") from e
    if free - length < KEEP_FREE:
        raise UploadError(507, f"The drive of {folder} is almost full.")
    return name, target


def _finish(conn: sqlite3.Connection, part: Path, target: Path, name: str, mtime: float | None) -> dict:
    """A complete file under a temporary name: dropped if the library has it, else renamed to its name
    (or "name (2)", never over another file). Raises OSError; the caller removes `part` if it is left."""
    from imagesorter import content_id as cid

    if mtime and 0 < mtime < time.time() + 86400:
        os.utime(part, (mtime, mtime))
    content = cid.content_id(part)
    known = conn.execute("SELECT name FROM files WHERE content_id=? AND status='present' LIMIT 1",
                         (content,)).fetchone()
    if known is not None:
        part.unlink()
        return {"status": "known", "name": name, "as": known["name"]}
    stem, ext = os.path.splitext(name)
    final, n = target / name, 2
    while True:
        try:
            os.link(part, final)      # never replaces a file that is there
            break
        except FileExistsError:
            final, n = target / f"{stem} ({n}){ext}", n + 1
        except OSError:               # no hard links here (FAT, some NAS shares): an exclusive rename
            if final.exists():
                final, n = target / f"{stem} ({n}){ext}", n + 1
                continue
            os.replace(part, final)
            break
    return {"status": "saved", "name": final.name}


# -- the app's uploads: in pieces, so a dropped connection goes on where it stopped ----------------
PART_KEEP_S = 7 * 86400       # a piece-wise upload nobody finished is dropped after a week
_parts_lock = threading.Lock()
PIECE_SILENCE_S = 30               # a piece that gets no more bytes for this long is over (the phone is gone)
_busy_uploads: set[str] = set()    # upload ids with a piece being written right now


def _part_path(target: Path, upload_id: str) -> Path:
    if not (8 <= len(upload_id) <= 64) or not all(c.isascii() and (c.isalnum() or c in "-_") for c in upload_id):
        raise UploadError(400, "The upload id is not valid.")
    return target / f".{upload_id}.part"


def part_size(folder: str, upload_id: str) -> int:
    """How much of a piece-wise upload has arrived (0: nothing yet)."""
    from imagesorter.paths import long_path

    try:
        return _part_path(Path(long_path(folder)), upload_id).stat().st_size
    except FileNotFoundError:
        return 0
    except OSError as e:
        raise UploadError(500, f"Cannot read {folder}: {e.strerror or e}") from e


def part_state(folder: str, upload_id: str) -> tuple[int, bool]:
    """How much of a piece-wise upload has arrived, and whether a piece of it is still being received."""
    from imagesorter.paths import long_path

    with _parts_lock:
        busy = str(_part_path(Path(long_path(folder)), upload_id)) in _busy_uploads
    return part_size(folder, upload_id), busy


def save_piece(conn: sqlite3.Connection, folder: str, upload_id: str, name: str, offset: int, total: int,
               stream, length: int, mtime: float | None = None) -> dict:
    """Add `length` bytes at `offset` to the upload `upload_id` (a file of `total` bytes).
    Returns {"status": "partial", "have": n} until the last piece, then what save_upload returns.
    A piece that does not start where the last one ended is refused with the size there is (409),
    so the app sends from there; the stream is then not read."""
    name, target = _checked(folder, name, total)
    part = _part_path(target, upload_id)
    key = str(part)
    with _parts_lock:
        _drop_old_parts(target)
        have = part.stat().st_size if part.exists() else 0
        # The same piece sent twice at once (a retry, or Share and Backup together) must not be
        # appended twice: the second one waits for the first and then hears where to go on.
        if key in _busy_uploads or offset != have or length < 0 or offset + length > total:
            raise PieceError(have)
        _busy_uploads.add(key)
    left, done = length, False
    try:
        with open(part, "ab") as f:
            while left > 0:
                chunk = stream.read(min(1024 * 1024, left))
                if not chunk:
                    break
                f.write(chunk)
                left -= len(chunk)
        have = part.stat().st_size
        if have < total:
            return {"status": "partial", "have": have}
        done = True
        if have > total:
            raise UploadError(400, f"{name} arrived with more bytes than it has.")
        return _finish(conn, part, target, name, mtime)
    except OSError as e:
        raise UploadError(507 if e.errno == 28 else 500, f"Could not save {name}: {e.strerror or e}") from e
    finally:
        if done:
            try:
                part.unlink()
            except OSError:
                pass
        with _parts_lock:
            _busy_uploads.discard(key)


class PieceError(UploadError):
    def __init__(self, have: int):
        super().__init__(409, "This piece does not follow the last one.")
        self.have = have


def _drop_old_parts(target: Path) -> None:
    now = time.time()
    try:
        for p in target.glob(".*.part"):
            try:
                if now - p.stat().st_mtime > PART_KEEP_S:
                    p.unlink()
            except OSError:
                pass
    except OSError:
        pass


def known_ids(conn: sqlite3.Connection, ids: list[str]) -> list[str]:
    """Which of these content ids (content_id.py; the app works them out the same way) the library has."""
    ids = [i for i in ids if isinstance(i, str) and i.startswith("c1:") and len(i) <= 40][:1000]
    found: list[str] = []
    for n in range(0, len(ids), 400):
        batch = ids[n:n + 400]
        found += [r[0] for r in conn.execute(
            f"SELECT DISTINCT content_id FROM files WHERE status='present' AND content_id IN ({','.join('?' * len(batch))})",
            batch)]
    return found


# -- what the app reports ------------------------------------------------------------------
def set_backup(conn: sqlite3.Connection, device_id: int, app: str, on: bool, summary: str) -> None:
    with transaction(conn):
        conn.execute("INSERT INTO phone_backup(device_id, app, backup_on, summary) VALUES (?,?,?,?)"
                     " ON CONFLICT(device_id) DO UPDATE SET app=excluded.app, backup_on=excluded.backup_on,"
                     " summary=excluded.summary",
                     (device_id, " ".join(app.split())[:40], 1 if on else 0, " ".join(summary.split())[:120]))


def note_upload(conn: sqlite3.Connection, device_id: int) -> None:
    with transaction(conn):
        conn.execute("INSERT INTO phone_backup(device_id, last_upload, uploads) VALUES (?,?,1)"
                     " ON CONFLICT(device_id) DO UPDATE SET last_upload=excluded.last_upload, uploads=uploads+1",
                     (device_id, time.time()))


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
    return [{"id": r["device_id"], "name": r["name"], "added": r["created_at"], "last_seen": r["last_seen"],
             "app": r["app"], "backup": bool(r["backup_on"]), "summary": r["summary"],
             "last_upload": r["last_upload"], "uploads": r["uploads"] or 0}
            for r in conn.execute("SELECT d.*, b.app, b.backup_on, b.summary, b.last_upload, b.uploads"
                                  " FROM phone_devices d LEFT JOIN phone_backup b USING (device_id) ORDER BY device_id")]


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
