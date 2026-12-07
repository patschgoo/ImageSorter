"""Move the index to another drive (Settings -> Your library index -> Move…).

The index, previews, faces, kept video frames and AI models are copied to the chosen
folder (the database with SQLite's own backup, so it is consistent), then
index-location.txt in the usual place (%LOCALAPPDATA%\\ImageSorter) points to the new one
and ImageSorter starts again from there. The old copy is deleted at that start, only once
the new one opened. Nothing of your photos and videos is touched.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import sqlite3
import threading
import time
from pathlib import Path

from imagesorter.paths import INDEX_POINTER, base_data_dir, default_data_dir

log = logging.getLogger(__name__)

DB = "index.sqlite"
MOVED = "moved-away.json"          # in base_data_dir(): the old folder to tidy up at the next start
NOT_COPIED = {DB, DB + "-wal", DB + "-shm", "app.lock", "app-running.json", INDEX_POINTER, MOVED}
KEEP_IN_BASE = {INDEX_POINTER, MOVED}


class MoveError(Exception):
    pass


def current_data_dir() -> Path:
    return default_data_dir()


def _size(folder: Path) -> int:
    total = 0
    for root, _dirs, files in os.walk(folder):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total


def target_for(chosen: str | Path) -> Path:
    """The folder the index goes to: ImageSorter inside the chosen one."""
    chosen = Path(chosen).expanduser()
    if not chosen.is_absolute():
        raise MoveError("Choose a folder.")
    return chosen if chosen.name.lower() == "imagesorter" else chosen / "ImageSorter"


def check_target(data_dir: Path, target: Path) -> None:
    data_dir, target = data_dir.resolve(), target.resolve()
    if target == data_dir:
        raise MoveError("The index is already there.")
    if data_dir in target.parents:
        raise MoveError("Choose a folder outside the index's current folder.")
    if target in data_dir.parents:
        raise MoveError("Choose a folder that is not around the index's current folder.")
    base = base_data_dir().resolve()
    if target.exists():
        left = {p.name for p in target.iterdir()} - (KEEP_IN_BASE if target == base else set())
        if left:
            raise MoveError(f"{target} is not empty. Choose an empty folder or a drive.")
    parent = target.parent
    while not parent.exists() and parent != parent.parent:
        parent = parent.parent
    if not parent.exists():
        raise MoveError("That folder cannot be reached.")
    need = _size(data_dir)
    free = shutil.disk_usage(parent).free
    if free < need * 1.05 + 200_000_000:
        raise MoveError(f"Not enough space there: the index needs {need / 1e9:.1f} GB, {free / 1e9:.1f} GB are free.")


class Mover:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.state: dict = {"phase": "idle"}

    @property
    def busy(self) -> bool:
        return self.state.get("phase") == "copying"

    def snapshot(self) -> dict:
        with self._lock:
            return dict(self.state)

    def _set(self, **kw) -> None:
        with self._lock:
            self.state.update(kw)

    def start(self, data_dir: Path, chosen: str, before=None) -> Path:
        if Path(data_dir).resolve() != default_data_dir().resolve():
            raise MoveError("This ImageSorter was started with its own index folder (--data-dir), so it cannot move it.")
        target = target_for(chosen)
        check_target(Path(data_dir), target)
        with self._lock:
            if self.state.get("phase") == "copying":
                raise MoveError("The index is being moved already.")
            self.state = {"phase": "copying", "done": 0, "total": _size(Path(data_dir)), "target": str(target)}
        threading.Thread(target=self._run, args=(Path(data_dir), target, before), name="move-index", daemon=True).start()
        return target

    def _run(self, data_dir: Path, target: Path, before) -> None:
        try:
            if before:
                before()
            copy_index(data_dir, target, progress=lambda n: self._set(done=n))
            point_to(target, data_dir)
            self._set(phase="done")
            log.info("index copied to %s", target)
        except Exception as e:  # noqa: BLE001 - shown in Settings
            log.warning("moving the index failed", exc_info=True)
            _clear_failed_copy(target)
            self._set(phase="failed", error=str(e) if isinstance(e, MoveError) else f"Moving did not work: {e}")


def _clear_failed_copy(target: Path) -> None:
    """Remove a half-made copy. Moving back to the usual folder must keep its pointer to the real index."""
    base = base_data_dir().resolve()
    if target.resolve() != base:
        shutil.rmtree(target, ignore_errors=True)
        return
    for p in target.iterdir():
        if p.name in KEEP_IN_BASE:
            continue
        if p.is_dir() and not p.is_symlink():
            shutil.rmtree(p, ignore_errors=True)
        else:
            p.unlink(missing_ok=True)


def copy_index(data_dir: Path, target: Path, progress=lambda n: None) -> None:
    target.mkdir(parents=True, exist_ok=True)
    done = 0
    src = sqlite3.connect(data_dir / DB)
    try:
        dst = sqlite3.connect(target / DB)
        with dst:
            src.backup(dst)
        dst.close()
    finally:
        src.close()
    done += (target / DB).stat().st_size
    progress(done)
    for root, dirs, files in os.walk(data_dir):
        rel = Path(root).relative_to(data_dir)
        (target / rel).mkdir(parents=True, exist_ok=True)
        for f in files:
            if rel == Path(".") and f in NOT_COPIED:
                continue
            src_file = Path(root) / f
            try:
                shutil.copy2(src_file, target / rel / f)
            except OSError:
                if rel.parts[:1] == ("webview",) or rel.parts[:1] == ("logs",):
                    continue        # the window's own files in use: made again
                raise
            done += src_file.stat().st_size
            progress(done)


def point_to(target: Path, old: Path) -> None:
    base = base_data_dir()
    base.mkdir(parents=True, exist_ok=True)
    pointer = base / INDEX_POINTER
    if target.resolve() == base.resolve():
        pointer.unlink(missing_ok=True)              # moved back to the usual place
    else:
        tmp = pointer.with_suffix(".tmp")
        tmp.write_text(str(target), encoding="utf-8")
        os.replace(tmp, pointer)
    (base / MOVED).write_text(json.dumps({"from": str(old), "to": str(target), "at": time.time()}), encoding="utf-8")


def finish_move(data_dir: Path) -> None:
    """At start, after a move: delete the old copy, in the background."""
    record = base_data_dir() / MOVED
    try:
        moved = json.loads(record.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    old = Path(moved.get("from", ""))
    if Path(moved.get("to", "")).resolve() != Path(data_dir).resolve() or not old.is_absolute():
        return                                       # not started from the new place (yet)
    record.unlink(missing_ok=True)

    def tidy() -> None:
        base = base_data_dir().resolve()
        if not (old / DB).exists() and old.resolve() != base:
            return
        for p in old.iterdir():
            if old.resolve() == base and p.name in KEEP_IN_BASE:
                continue
            try:
                shutil.rmtree(p) if p.is_dir() else p.unlink()
            except OSError:
                log.warning("could not delete %s of the old index", p)
        if old.resolve() != base:
            try:
                old.rmdir()
            except OSError:
                pass
        log.info("deleted the old index in %s", old)

    threading.Thread(target=tidy, name="tidy-old-index", daemon=True).start()
