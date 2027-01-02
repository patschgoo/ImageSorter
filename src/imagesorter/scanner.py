"""Find photos and videos under the folders you added, and notice changes.

A scan only reads file names, sizes and dates, plus a fingerprint (content
ID) of new or changed files. Unchanged files cost nothing. A drive that is
not connected is skipped and everything on it stays searchable. A drive that
is unplugged while it is being scanned is left as it was at that moment: what
was read is kept, nothing is marked missing or unreadable, and the rest is
scanned when the drive is back.
"""

from __future__ import annotations

import os
import sqlite3
import stat
from collections.abc import Callable
from dataclasses import dataclass, field

from imagesorter import edits, jobs
from imagesorter.content_id import content_id as default_hasher
from imagesorter.db import now, transaction
from imagesorter.mediatypes import kind_of
from imagesorter.paths import IS_WINDOWS, join_rel, long_path, rel_key
from imagesorter.volumes import VolumeResolver

BIN_MARKER = ".imagesorter-bin"   # in the bin folder ImageSorter makes on drives without a Recycle Bin
SKIP_DIRS = {
    "$recycle.bin", "system volume information", "recycler", "$windows.~bt", "$windows.~ws",
    "windows", "program files", "program files (x86)", "programdata", "appdata",
    "node_modules", "@eadir", "#recycle", "#snapshot", ".thumbnails", ".trash", ".trashes",
    ".stversions", ".stfolder", ".spotlight-v100", ".fseventsd", "lost+found",
}
TEMP_SUFFIXES = (".tmp", ".part", ".partial", ".crdownload", ".download", ".!qb", ".opdownload")

FILE_ATTRIBUTE_HIDDEN = 0x2
FILE_ATTRIBUTE_SYSTEM = 0x4
FILE_ATTRIBUTE_REPARSE_POINT = 0x400
FILE_ATTRIBUTE_OFFLINE = 0x1000
FILE_ATTRIBUTE_RECALL_ON_OPEN = 0x40000
FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS = 0x400000
LINK_TAGS = (0xA0000003, 0xA000000C)  # IO_REPARSE_TAG_MOUNT_POINT, IO_REPARSE_TAG_SYMLINK
CLOUD_ONLY = FILE_ATTRIBUTE_OFFLINE | FILE_ATTRIBUTE_RECALL_ON_OPEN | FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS

COMMIT_EVERY = 200
UNPLUGGED_NOTE = "drive was disconnected during the scan; the rest is scanned when it is back"


@dataclass
class ScanStats:
    roots_scanned: int = 0
    roots_offline: int = 0
    seen: int = 0              # media files found on disk
    added: int = 0             # new paths
    changed: int = 0           # same path, different content
    unchanged: int = 0
    returned: int = 0          # were missing, are back
    known_content: int = 0     # new path, content already indexed (copy or move)
    moved: int = 0             # old path gone, same content found elsewhere
    missing: int = 0           # gone, no copy found
    cloud_only: int = 0        # OneDrive/Dropbox placeholders not downloaded
    skipped_dirs: int = 0
    errors: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def merge(self, other: ScanStats) -> None:
        for name, value in vars(other).items():
            if isinstance(value, list):
                getattr(self, name).extend(value)
            else:
                setattr(self, name, getattr(self, name) + value)


class DriveGone(Exception):
    """The drive being scanned was disconnected in the middle of the scan."""


@dataclass
class _Found:
    rel: str
    name: str
    size: int
    mtime_ns: int
    kind: str


@dataclass
class ScanOptions:
    honor_nomedia: bool = True     # Android: a folder with .nomedia is hidden from galleries
    skip_cloud_only: bool = True   # do not download OneDrive/Dropbox placeholders
    allow_empty: bool = False      # allow a scan that finds nothing to mark everything missing
    exclude: tuple[str, ...] = ()  # absolute folders to leave out (the index's own cache)


def _norm(path: str) -> str:
    return os.path.normcase(os.path.abspath(path))


def storable(name: str) -> bool:
    try:
        name.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _skip_file(name: str) -> bool:
    low = name.lower()
    return (
        low.startswith((".", "~$"))
        or low.endswith(TEMP_SUFFIXES)
        or ".syncthing." in low
        or low.endswith(".tmp.jpg")
    )


def _walk(mount: str, root_rel: str, opts: ScanOptions, stats: ScanStats,
          progress: Callable[[ScanStats, str], None] | None,
          drive_gone: Callable[[], bool] | None = None) -> tuple[list[_Found], list[str]]:
    """Return media files under the root and the folders that could not be read.
    Raises DriveGone if a folder cannot be read because the drive went away."""
    found: list[_Found] = []
    failed: list[str] = []
    bad_names: list[str] = []
    excluded = {_norm(p) for p in opts.exclude}
    stack = [root_rel]
    while stack:
        rel_dir = stack.pop()
        abs_dir = join_rel(mount, rel_dir)
        if excluded and _norm(abs_dir) in excluded:
            stats.skipped_dirs += 1
            continue
        try:
            with os.scandir(long_path(abs_dir)) as it:
                entries = list(it)
        except OSError as e:
            if drive_gone is not None and drive_gone():
                raise DriveGone(mount) from e
            failed.append(rel_dir)
            stats.errors.append(f"cannot read folder {abs_dir}: {e.strerror or e}")
            continue

        if any(e.name == BIN_MARKER for e in entries):
            stats.skipped_dirs += 1          # ImageSorter's bin on a USB stick or memory card
            continue
        if opts.honor_nomedia and rel_dir != root_rel and any(e.name.lower() == ".nomedia" for e in entries):
            stats.skipped_dirs += 1
            continue

        subdirs: list[str] = []
        for entry in entries:
            name = entry.name
            rel = f"{rel_dir}/{name}" if rel_dir else name
            if not storable(name):
                # Linux allows any bytes in a name; one that is not UTF-8 (often from an old disk) cannot be
                # kept in the index. Leave it out and say so, instead of failing the whole folder.
                try:
                    if kind_of(name) is not None or entry.is_dir(follow_symlinks=False):
                        bad_names.append(name)
                except OSError:
                    pass
                continue
            try:
                if entry.is_symlink() or getattr(entry, "is_junction", lambda: False)():
                    continue
                if entry.is_dir(follow_symlinks=False):
                    low = name.lower()
                    if low in SKIP_DIRS or low.startswith("."):
                        stats.skipped_dirs += 1
                        continue
                    if IS_WINDOWS:
                        st = entry.stat(follow_symlinks=False)
                        attrs = st.st_file_attributes
                        if attrs & (FILE_ATTRIBUTE_HIDDEN | FILE_ATTRIBUTE_SYSTEM):
                            stats.skipped_dirs += 1
                            continue
                        if attrs & FILE_ATTRIBUTE_REPARSE_POINT and getattr(st, "st_reparse_tag", 0) in LINK_TAGS:
                            continue  # junction or folder link: avoid loops and double counting
                    subdirs.append(rel)
                    continue
                if not entry.is_file(follow_symlinks=False) or _skip_file(name):
                    continue
                kind = kind_of(name)
                if kind is None:
                    continue
                st = entry.stat(follow_symlinks=False)
                if IS_WINDOWS:
                    attrs = st.st_file_attributes
                    if attrs & FILE_ATTRIBUTE_SYSTEM:
                        continue
                    if opts.skip_cloud_only and attrs & CLOUD_ONLY:
                        stats.cloud_only += 1
                        continue
                if not stat.S_ISREG(st.st_mode) or st.st_size == 0:
                    continue
                found.append(_Found(rel, name, st.st_size, st.st_mtime_ns, kind))
                stats.seen += 1
                if progress and stats.seen % 500 == 0:
                    progress(stats, rel)
            except OSError as e:
                stats.errors.append(f"cannot read {join_rel(mount, rel)}: {e.strerror or e}")
        stack.extend(reversed(sorted(subdirs, key=str.lower)))
    if bad_names:
        shown = os.fsencode(bad_names[0]).decode("utf-8", "replace")
        stats.errors.append(f"Left out because of characters in the name that cannot be read: {shown}"
                            + (f" and {len(bad_names) - 1} more" if len(bad_names) > 1 else "")
                            + ". Rename it, and it is added at the next check.")
    return found, failed


def _under(key: str, prefix: str) -> bool:
    return not prefix or key == prefix or key.startswith(prefix + "/")


def _write_hashed(conn: sqlite3.Connection, volume_id: int, existing: dict, hashed: list, stats: ScanStats) -> None:
    """Write one chunk of hashed files in a short transaction."""
    with transaction(conn):
        for f, cid, error in hashed:
            key = rel_key(f.rel)
            row = existing.get(key)

            if cid is not None:
                known = conn.execute("SELECT 1 FROM media WHERE content_id=?", (cid,)).fetchone()
                if known:
                    if row is None or row["content_id"] != cid:
                        stats.known_content += 1
                else:
                    conn.execute(
                        "INSERT INTO media(content_id, kind, size, created_at) VALUES (?,?,?,?)",
                        (cid, f.kind, f.size, now()),
                    )
                    jobs.enqueue(conn, cid, f.kind)

            if row is None:
                stats.added += 1
                conn.execute(
                    "INSERT INTO files(volume_id, rel_path, rel_key, name, size, mtime_ns, kind, content_id,"
                    " status, error, first_seen_at, updated_at) VALUES (?,?,?,?,?,?,?,?, 'present', ?, ?, ?)",
                    (volume_id, f.rel, key, f.name, f.size, f.mtime_ns, f.kind, cid, error, now(), now()),
                )
            else:
                if row["content_id"] and cid and row["content_id"] != cid:
                    stats.changed += 1
                    edits.note_replaced(conn, row["content_id"], cid)    # edited and saved over itself
                elif row["status"] != "present":
                    stats.returned += 1
                else:
                    stats.unchanged += 1
                conn.execute(
                    "UPDATE files SET rel_path=?, name=?, size=?, mtime_ns=?, kind=?, content_id=?,"
                    " status='present', error=?, updated_at=? WHERE file_id=?",
                    (f.rel, f.name, f.size, f.mtime_ns, f.kind, cid, error, now(), row["file_id"]),
                )


def scan_root(
    conn: sqlite3.Connection,
    resolver: VolumeResolver,
    root_id: int,
    *,
    options: ScanOptions | None = None,
    hasher: Callable[[str], str] = default_hasher,
    progress: Callable[[ScanStats, str], None] | None = None,
) -> ScanStats:
    opts = options or ScanOptions()
    stats = ScanStats()
    root = conn.execute(
        "SELECT r.root_id, r.rel_path, r.added_as, v.volume_id, v.guid, v.serial"
        " FROM roots r JOIN volumes v USING (volume_id) WHERE r.root_id=?",
        (root_id,),
    ).fetchone()
    if root is None:
        raise KeyError(f"no folder with id {root_id}")

    mount = resolver.locate(root["guid"], root["serial"])
    if mount is None:
        stats.roots_offline += 1
        stats.notes.append(f"{root['added_as']}: drive not connected, kept as it was")
        conn.execute("UPDATE volumes SET is_online=0 WHERE volume_id=?", (root["volume_id"],))
        return stats
    conn.execute(
        "UPDATE volumes SET is_online=1, last_mount=?, last_seen_at=? WHERE volume_id=?",
        (mount, now(), root["volume_id"]),
    )
    base = join_rel(mount, root["rel_path"])
    if not os.path.isdir(long_path(base)):
        stats.errors.append(f"{root['added_as']}: folder not found at {base}")
        return stats

    volume_id = root["volume_id"]
    root_key = rel_key(root["rel_path"])

    def drive_gone() -> bool:
        try:
            return resolver.locate(root["guid"], root["serial"]) is None
        except OSError:
            return True

    def unplugged() -> ScanStats:
        stats.roots_offline += 1
        stats.notes.append(f"{root['added_as']}: {UNPLUGGED_NOTE}")
        with transaction(conn):
            conn.execute("UPDATE volumes SET is_online=0 WHERE volume_id=?", (volume_id,))
        return stats

    errors_before = len(stats.errors)
    try:
        found, failed = _walk(mount, root["rel_path"], opts, stats, progress, drive_gone)
    except DriveGone:
        del stats.errors[errors_before:]
        return unplugged()
    failed_keys = [rel_key(f) for f in failed]

    existing = {
        r["rel_key"]: r
        for r in conn.execute(
            "SELECT file_id, rel_key, rel_path, size, mtime_ns, content_id, status FROM files"
            " WHERE volume_id=? AND (?='' OR rel_key=? OR substr(rel_key, 1, length(?)+1)=?||'/')",
            (volume_id, root_key, root_key, root_key, root_key),
        )
    }

    if not found and existing and not opts.allow_empty and any(r["status"] == "present" for r in existing.values()):
        stats.errors.append(
            f"{root['added_as']}: found no photos or videos, but the index has some there. "
            "Nothing was marked missing. If the folder really is empty now, you can remove it under Folders."
        )
        return stats

    to_hash: list[_Found] = []
    seen_keys: set[str] = set()
    t = now()
    with transaction(conn):
        for f in found:
            key = rel_key(f.rel)
            if key in seen_keys:
                # Two names that differ only in ways the key folds together (e.g. "ß" and "ss" on
                # Windows): index the first, report the second instead of failing the whole folder.
                stats.errors.append(f"skipped {f.rel}: another file here has nearly the same name")
                continue
            seen_keys.add(key)
            row = existing.get(key)
            if row is not None and row["content_id"] and row["size"] == f.size and row["mtime_ns"] == f.mtime_ns:
                stats.unchanged += 1
                if row["status"] != "present" or row["rel_path"] != f.rel:
                    if row["status"] != "present":
                        stats.returned += 1
                    conn.execute(
                        "UPDATE files SET status='present', rel_path=?, name=?, updated_at=? WHERE file_id=?",
                        (f.rel, f.name, t, row["file_id"]),
                    )
                continue
            to_hash.append(f)

    # Files are read (hashed) a chunk at a time outside any transaction, then written in a short one,
    # so a slow drive or NAS does not hold the index's write lock (stars, uploads, settings wait).
    for start in range(0, len(to_hash), COMMIT_EVERY):
        chunk = to_hash[start:start + COMMIT_EVERY]
        hashed = []
        gone = False
        for f in chunk:
            path = join_rel(mount, f.rel)
            try:
                hashed.append((f, hasher(path), None))
            except OSError as e:
                if drive_gone():
                    gone = True    # keep what was read before, leave this file and the rest alone
                    break
                error = str(e.strerror or e)
                stats.errors.append(f"cannot read {path}: {error}")
                hashed.append((f, None, error))
        _write_hashed(conn, volume_id, existing, hashed, stats)
        if gone:
            return unplugged()
        if progress:
            progress(stats, chunk[-1].rel)


    with transaction(conn):
        gone = [
            r for key, r in existing.items()
            if key not in seen_keys
            and r["status"] == "present"
            and _under(key, root_key)
            and not any(_under(key, fk) for fk in failed_keys)
        ]
        for r in gone:
            conn.execute(
                "UPDATE files SET status='missing', updated_at=? WHERE file_id=?", (now(), r["file_id"])
            )
        # A missing path whose content is present somewhere else was moved or was a copy:
        # forget the old path, the media entry and its index stay.
        moved = conn.execute(
            "DELETE FROM files WHERE status='missing' AND volume_id=? AND content_id IN"
            " (SELECT content_id FROM files WHERE status='present' AND content_id IS NOT NULL)",
            (volume_id,),
        ).rowcount
        stats.moved += moved
        stats.missing += len(gone) - min(moved, len(gone))
        conn.execute("UPDATE roots SET last_scan_at=? WHERE root_id=?", (now(), root_id))

    stats.roots_scanned += 1
    return stats


def scan_all(
    conn: sqlite3.Connection,
    resolver: VolumeResolver,
    *,
    options: ScanOptions | None = None,
    hasher: Callable[[str], str] = default_hasher,
    progress: Callable[[ScanStats, str], None] | None = None,
    root_ids: list[int] | None = None,
) -> ScanStats:
    """Scan every folder of the library (or only `root_ids`)."""
    total = ScanStats()
    for row in conn.execute("SELECT root_id FROM roots ORDER BY root_id").fetchall():
        if root_ids is not None and row["root_id"] not in root_ids:
            continue
        total.merge(scan_root(conn, resolver, row["root_id"], options=options, hasher=hasher, progress=progress))
    with transaction(conn):
        prune_orphans(conn)
    return total


def add_root(conn: sqlite3.Connection, resolver: VolumeResolver, path: str) -> tuple[int, bool]:
    """Add a folder to watch. Returns (root_id, created)."""
    from imagesorter.volumes import register_volume

    # On Windows, realpath also fixes the letter case ("d:\\photos" -> "D:\\Photos").
    abs_path = os.path.realpath(path) if IS_WINDOWS else os.path.abspath(path)
    if not os.path.isdir(long_path(abs_path)):
        raise FileNotFoundError(f"not a folder: {path}")
    if not storable(abs_path):
        raise FileNotFoundError("The folder's path has characters that cannot be read. Rename the folder first.")
    info, rel = resolver.volume_of(abs_path)
    with transaction(conn):
        volume_id = register_volume(conn, info)
        row = conn.execute(
            "SELECT root_id FROM roots WHERE volume_id=? AND rel_path=?", (volume_id, rel)
        ).fetchone()
        if row:
            return int(row["root_id"]), False
        cur = conn.execute(
            "INSERT INTO roots(volume_id, rel_path, added_as, added_at) VALUES (?,?,?,?)",
            (volume_id, rel, abs_path, now()),
        )
        return int(cur.lastrowid), True


def remove_root(conn: sqlite3.Connection, root_id: int) -> int:
    """Stop watching a folder and forget its files (unless another folder covers them)."""
    root = conn.execute("SELECT volume_id, rel_path FROM roots WHERE root_id=?", (root_id,)).fetchone()
    if root is None:
        raise KeyError(f"no folder with id {root_id}")
    with transaction(conn):
        others = [
            rel_key(r["rel_path"])
            for r in conn.execute(
                "SELECT rel_path FROM roots WHERE volume_id=? AND root_id<>?", (root["volume_id"], root_id)
            )
        ]
        prefix = rel_key(root["rel_path"])
        removed = 0
        for r in conn.execute(
            "SELECT file_id, rel_key FROM files WHERE volume_id=?", (root["volume_id"],)
        ).fetchall():
            if _under(r["rel_key"], prefix) and not any(_under(r["rel_key"], o) for o in others):
                conn.execute("DELETE FROM files WHERE file_id=?", (r["file_id"],))
                removed += 1
        conn.execute("DELETE FROM roots WHERE root_id=?", (root_id,))
        prune_orphans(conn)
    return removed


def prune_orphans(conn: sqlite3.Connection) -> int:
    """Drop index entries whose content is no longer at any known path."""
    for table in ("stage_state", "vectors", "media_text"):
        conn.execute(
            f"DELETE FROM {table} WHERE content_id NOT IN"
            " (SELECT content_id FROM files WHERE content_id IS NOT NULL)"
        )
    return conn.execute(
        "DELETE FROM media WHERE content_id NOT IN (SELECT content_id FROM files WHERE content_id IS NOT NULL)"
    ).rowcount

