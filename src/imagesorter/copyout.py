"""Copy out: copy photos and videos (a selection, a search, a day, an album) into a folder.

The originals are copied as they are (not the previews), sorted one of three ways:
flat (all in the folder), by date (2024/2024-08-14/…) or by place (Spain/Palma/…).
A name that is taken gets " (2)"; a file that is already there with the same content is
skipped, so copying the same thing again only adds what is new. A file gets its name only once
it is copied completely, so a full disk or a pulled cable leaves no half photo behind. Files on drives that are
not connected are skipped and counted. Nothing in the library changes.

On a NAS the browser gets a zip file instead (zip_stream).
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import sqlite3
import threading
import zipfile
from pathlib import Path

from imagesorter import library
from imagesorter.content_id import content_id

log = logging.getLogger(__name__)

PART = ".imagesorter-part"   # a copy that is not finished yet
LAYOUTS = ("flat", "date", "place")
MAX_ITEMS = 20000
_BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


class CopyError(ValueError):
    pass


def _safe(name: str | None, fallback: str) -> str:
    name = _BAD.sub("_", (name or "").strip()).strip(". ")
    return name[:80] or fallback


def plan(conn: sqlite3.Connection, cids: list[str], layout: str) -> list[dict]:
    """For each item: the file to copy (None when its drive is not connected) and the folder in the target."""
    if layout not in LAYOUTS:
        raise CopyError("Unknown layout.")
    out = []
    for i in range(0, len(cids), 500):
        chunk = cids[i:i + 500]
        marks = ",".join("?" * len(chunk))
        rows = {r["content_id"]: r for r in conn.execute(
            f"SELECT m.content_id, m.taken_sort, m.time_source, mp.country, mp.city, mp.area, mp.region"
            f" FROM media m LEFT JOIN media_place mp USING (content_id) WHERE m.content_id IN ({marks})", chunk)}
        for cid in chunk:
            r = rows.get(cid)
            if r is None:
                continue
            primary, files = library.files_of(conn, cid)
            name = os.path.basename(primary or (files[0]["path"] if files else cid.split(":", 1)[1]))
            if layout == "date":
                undated = r["time_source"] in (None, "mtime") or not r["taken_sort"]
                folder = Path("No date") if undated else Path(r["taken_sort"][:4]) / r["taken_sort"][:10]
            elif layout == "place":
                if r["country"]:
                    folder = Path(_safe(r["country"], "Somewhere")) / _safe(r["city"] or r["area"] or r["region"], "Other")
                else:
                    folder = Path("No place")
            else:
                folder = Path()
            out.append({"cid": cid, "src": primary, "folder": folder, "name": _safe(name, "file")})
    return out


def _free_name(dest_dir: Path, name: str, src: str, taken: set[str]) -> Path | None:
    """Where to copy src under this name; None when the same file is there already. The same size is
    not enough: uncompressed RAW photos all have one size, and cameras use their file names again."""
    stem, ext = os.path.splitext(name)
    size = os.path.getsize(src)
    src_id: str | None = None
    k = 1
    while True:
        candidate = dest_dir / (name if k == 1 else f"{stem} ({k}){ext}")
        key = str(candidate).lower()
        if key not in taken:
            if not candidate.exists():
                taken.add(key)
                return candidate
            if _size(candidate) == size:
                src_id = src_id or content_id(src)
                if _content(candidate) == src_id:
                    taken.add(key)
                    return None
        k += 1


def _size(path: Path) -> int | None:
    try:
        return path.stat().st_size if path.is_file() else None
    except OSError:
        return None


def _content(path: Path) -> str | None:
    """What is in a file at the target, or None when it cannot be read (then it is not taken for the same)."""
    try:
        return content_id(path)
    except OSError:
        return None


def _copy(src: str, target: Path) -> None:
    """Copy under a temporary name first; the real name appears only when everything is written."""
    part = target.with_name(target.name + PART)
    try:
        shutil.copy2(src, part)
        os.replace(part, target)
    except BaseException:
        try:
            part.unlink(missing_ok=True)
        except OSError:
            log.warning("could not remove the unfinished copy %s", part)
        raise


class Copier:
    """One copy job at a time, in the background, with progress for Settings-like display."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.state: dict = {"phase": "idle"}
        self._stop = threading.Event()

    def snapshot(self) -> dict:
        with self._lock:
            return dict(self.state)

    def _set(self, **kw) -> None:
        with self._lock:
            self.state.update(kw)

    def cancel(self) -> None:
        self._stop.set()

    def start(self, items: list[dict], target: str) -> None:
        dest = Path(target).expanduser()
        if not dest.is_absolute():
            raise CopyError("Choose a folder to copy to.")
        if not items:
            raise CopyError("Nothing to copy.")
        with self._lock:
            if self.state.get("phase") == "copying":
                raise CopyError("A copy is running already.")
            self.state = {"phase": "copying", "done": 0, "total": len(items), "copied": 0, "skipped_offline": 0,
                          "already": 0, "failed": 0, "target": str(dest)}
        self._stop.clear()
        threading.Thread(target=self._run, args=(items, dest), name="copy-out", daemon=True).start()

    def _run(self, items: list[dict], dest: Path) -> None:
        taken: set[str] = set()
        counts = {"copied": 0, "skipped_offline": 0, "already": 0, "failed": 0}
        try:
            dest.mkdir(parents=True, exist_ok=True)
            for n, it in enumerate(items, 1):
                if self._stop.is_set():
                    break
                if not it["src"]:
                    counts["skipped_offline"] += 1
                else:
                    try:
                        folder = dest / it["folder"]
                        folder.mkdir(parents=True, exist_ok=True)
                        target = _free_name(folder, it["name"], it["src"], taken)
                        if target is None:
                            counts["already"] += 1
                        else:
                            _copy(it["src"], target)
                            counts["copied"] += 1
                    except OSError:
                        log.warning("could not copy %s", it["src"], exc_info=True)
                        counts["failed"] += 1
                self._set(done=n, **counts)
            self._set(phase="stopped" if self._stop.is_set() else "done", **counts)
        except OSError as e:
            self._set(phase="failed", error=f"Copying did not work: {e}", **counts)


class _Sink:
    """A write-only stream for zipfile that sends what it gets (the response, chunk by chunk)."""

    def __init__(self, write) -> None:
        self._write = write
        self._pos = 0

    def write(self, data: bytes) -> int:
        self._write(data)
        self._pos += len(data)
        return len(data)

    def tell(self) -> int:
        return self._pos

    def flush(self) -> None:
        pass


def zip_stream(items: list[dict], write) -> int:
    """Write a zip of the items (stored, not compressed: photos and videos are compressed already)."""
    taken: set[str] = set()
    count = 0
    with zipfile.ZipFile(_Sink(write), "w", compression=zipfile.ZIP_STORED, allowZip64=True) as zf:
        for it in items:
            if not it["src"]:
                continue
            stem, ext = os.path.splitext(it["name"])
            k = 1
            while True:
                arc = (it["folder"] / (it["name"] if k == 1 else f"{stem} ({k}){ext}")).as_posix()
                if arc.lower() not in taken:
                    taken.add(arc.lower())
                    break
                k += 1
            try:
                zf.write(it["src"], arc)
                count += 1
            except OSError:
                log.warning("could not add %s to the zip", it["src"])
    return count
