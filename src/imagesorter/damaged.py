"""When index.sqlite cannot be read any more (a disk error, a power cut, a half-copied file).

The app then asks whether to start a new index. The damaged one is kept next to it, the previews and
AI models stay, and what was entered by hand comes back from the newest weekly backup (backup.py).
"""

from __future__ import annotations

import logging
import os
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from imagesorter import backup
from imagesorter.db import connect

log = logging.getLogger(__name__)

DB = "index.sqlite"


def is_damage(e: BaseException) -> bool:
    """Damage, not a locked file, a full disk or an index from a newer version."""
    return isinstance(e, sqlite3.DatabaseError) and any(
        s in str(e).lower() for s in ("malformed", "not a database", "unsupported file format"))


def newest_backup(data_dir: Path) -> tuple[Path, dict] | None:
    for path in sorted((Path(data_dir) / backup.AUTO_DIR).glob("imagesorter-backup-*.json"), reverse=True):
        try:
            return path, backup.parse(path.read_bytes())
        except (OSError, backup.BackupError):
            log.warning("cannot read the backup %s", path)
    return None


def question(data_dir: Path) -> str:
    found = newest_backup(data_dir)
    if found:
        day = time.strftime("%Y-%m-%d", time.localtime(found[0].stat().st_mtime))
        back = f"Names, stars, albums and places set by hand come back from the backup of {day}."
    else:
        back = "There is no backup of names, stars and albums, so they start empty."
    return ("ImageSorter's index is damaged and cannot be opened. Your photos and videos are not affected.\n\n"
            f"Start a new index? You then add your photo folders again and ImageSorter reads them once more. {back}\n\n"
            f"The damaged index is kept in {data_dir}.")


def start_again(data_dir: Path) -> Path:
    """Put the damaged index aside, make a new one and restore the newest backup into it."""
    data_dir = Path(data_dir)
    found = newest_backup(data_dir)
    stem = f"index-damaged-{time.strftime('%Y-%m-%d-%H%M%S')}.sqlite"
    for end in ("-wal", "-shm", ""):
        if (data_dir / (DB + end)).exists():
            os.replace(data_dir / (DB + end), data_dir / (stem + end))
    if found:
        with closing(connect(data_dir / DB)) as conn:
            try:
                backup.restore(conn, found[1])
            except Exception:  # noqa: BLE001 - a new index without it is better than none
                log.exception("the backup %s was not restored", found[0])
    return data_dir / stem
