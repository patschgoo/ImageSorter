"""Job queue: which indexing steps still have to run for which media.

Every step ("stage") has a version. Bumping it (a better model, a fixed bug)
queues that step again for every file, and only that step.
Work is only handed out for files on drives that are connected right now;
the rest waits until the drive is back.
"""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from imagesorter.db import now, transaction
from imagesorter.paths import join_rel

MAX_ATTEMPTS = 3
LEASE_SECONDS = 15 * 60
RETRY_DELAY = 10 * 60   # a failed item waits this long before its next try


class StepOff(RuntimeError):
    """A step's check() raises this when the step is turned off or not possible on
    this PC (no search model yet, no Windows OCR). Not an error: it is skipped."""


class Interrupted(BaseException):
    """Raised inside a step (see check_stop) when indexing is paused in the middle of
    a long item; the batch is handed back and done again later."""


_local = threading.local()


def check_stop() -> None:
    """For steps that take long per item (speech): stop now if indexing is being paused."""
    should_stop = getattr(_local, "should_stop", None)
    if should_stop is not None and should_stop():
        raise Interrupted


@dataclass(frozen=True)
class WorkItem:
    content_id: str
    kind: str
    path: str          # a readable path on a connected drive
    rel_path: str      # the same file relative to its drive (folder names hint at the source)
    size: int


# A stage gets a batch and returns {content_id: None on success, or an error message}.
RunFn = Callable[[sqlite3.Connection, list[WorkItem]], dict[str, str | None]]


@dataclass(frozen=True)
class Stage:
    name: str
    version: int
    run: RunFn
    requires: tuple[str, ...] = ()
    kinds: tuple[str, ...] = ("photo", "video")
    batch_size: int = 50
    lane: str = "cpu"     # cpu | gpu: GPU stages run one at a time (8 GB card)
    title: str = ""
    check: Callable[[sqlite3.Connection], None] | None = None  # raises if a tool or model is missing
    # Library-wide work after the step (group faces into people, work out places);
    # it decides itself whether anything changed. Runs even when the step had nothing to do.
    after: Callable[[sqlite3.Connection], None] | None = None
    after_title: str = ""


_registry: dict[str, Stage] | None = None


def stages() -> dict[str, Stage]:
    """All stages in run order."""
    global _registry
    if _registry is None:
        from imagesorter.stages import ALL_STAGES

        _registry = {s.name: s for s in ALL_STAGES}
    return _registry


def set_stages(items: Iterable[Stage] | None) -> None:
    """Replace the registry (tests) or reset it to the built-in stages (None)."""
    global _registry
    _registry = None if items is None else {s.name: s for s in items}


def enqueue(conn: sqlite3.Connection, content_id: str, kind: str) -> None:
    """Queue every stage that applies to a new media item."""
    t = now()
    for s in stages().values():
        if kind in s.kinds:
            conn.execute(
                "INSERT OR IGNORE INTO stage_state(content_id, stage, version, status, updated_at)"
                " VALUES (?,?,?,'pending',?)",
                (content_id, s.name, s.version, t),
            )


def sync_versions(conn: sqlite3.Connection) -> dict[str, int]:
    """Queue stages that are new or have a new version. Returns {stage: rows queued}."""
    queued: dict[str, int] = {}
    t = now()
    with transaction(conn):
        for s in stages().values():
            n = conn.execute(
                "UPDATE stage_state SET version=?, status='pending', attempts=0, error=NULL,"
                " lease_until=NULL, updated_at=? WHERE stage=? AND version<>?",
                (s.version, t, s.name, s.version),
            ).rowcount
            kinds = ",".join("?" * len(s.kinds))
            n += conn.execute(
                "INSERT OR IGNORE INTO stage_state(content_id, stage, version, status, updated_at)"
                f" SELECT content_id, ?, ?, 'pending', ? FROM media WHERE kind IN ({kinds})",
                (s.name, s.version, t, *s.kinds),
            ).rowcount
            if n:
                queued[s.name] = n
    return queued


def retry_failed(conn: sqlite3.Connection, stage: str | None = None) -> int:
    with transaction(conn):
        return conn.execute(
            "UPDATE stage_state SET status='pending', attempts=0, error=NULL, lease_until=NULL, updated_at=?"
            " WHERE status='failed' AND (? IS NULL OR stage=?)",
            (now(), stage, stage),
        ).rowcount


def claim(conn: sqlite3.Connection, stage: Stage, limit: int, lease_s: float = LEASE_SECONDS) -> list[WorkItem]:
    """Take up to `limit` items whose prerequisites are done and whose file is reachable."""
    t = now()
    req = ",".join("?" * len(stage.requires)) or "NULL"
    with transaction(conn):
        rows = conn.execute(
            f"""
            SELECT s.content_id, m.kind, m.size,
                   (SELECT v.last_mount || char(31) || f.rel_path
                      FROM files f JOIN volumes v USING (volume_id)
                     WHERE f.content_id = s.content_id AND f.status = 'present' AND v.is_online = 1
                     ORDER BY f.file_id LIMIT 1) AS loc
              FROM stage_state s JOIN media m USING (content_id)
             WHERE s.stage = ?
               AND s.status IN ('pending', 'running') AND (s.lease_until IS NULL OR s.lease_until <= ?)
               AND NOT EXISTS (SELECT 1 FROM stage_state r
                                WHERE r.content_id = s.content_id AND r.stage IN ({req})
                                  AND r.status <> 'done')
               AND loc IS NOT NULL
             ORDER BY s.updated_at, s.content_id
             LIMIT ?
            """,
            (stage.name, t, *stage.requires, limit),
        ).fetchall()
        items: list[WorkItem] = []
        for r in rows:
            mount, rel = r["loc"].split("\x1f", 1)
            items.append(WorkItem(r["content_id"], r["kind"], join_rel(mount, rel), rel, r["size"]))
            conn.execute(
                "UPDATE stage_state SET status='running', attempts=attempts+1, lease_until=?, updated_at=?"
                " WHERE content_id=? AND stage=?",
                (t + lease_s, t, r["content_id"], stage.name),
            )
    return items


def complete(
    conn: sqlite3.Connection, stage: Stage, results: dict[str, str | None], retry_delay: float | None = None
) -> tuple[int, int]:
    """Record results. Failed items are retried later, up to MAX_ATTEMPTS times. Returns (done, failed)."""
    t = now()
    delay = RETRY_DELAY if retry_delay is None else retry_delay
    done = failed = 0
    with transaction(conn):
        for cid, error in results.items():
            if error is None:
                conn.execute(
                    "UPDATE stage_state SET status='done', error=NULL, lease_until=NULL, updated_at=?"
                    " WHERE content_id=? AND stage=? AND status='running'",  # not if set back meanwhile
                    (t, cid, stage.name),
                )
                done += 1
            else:
                conn.execute(
                    "UPDATE stage_state SET status=CASE WHEN attempts>=? THEN 'failed' ELSE 'pending' END,"
                    " error=?, lease_until=?, updated_at=? WHERE content_id=? AND stage=? AND status='running'",
                    (MAX_ATTEMPTS, error[:2000], t + delay, t, cid, stage.name),
                )
                failed += 1
    return done, failed


def release(conn: sqlite3.Connection, stage: Stage, content_ids: Iterable[str]) -> None:
    """Hand claimed items back untouched (for example after Ctrl+C)."""
    with transaction(conn):
        for cid in content_ids:
            conn.execute(
                "UPDATE stage_state SET status='pending', attempts=MAX(attempts-1, 0), lease_until=NULL"
                " WHERE content_id=? AND stage=? AND status='running'",
                (cid, stage.name),
            )


@dataclass
class RunStats:
    done: int = 0
    failed: int = 0
    batches: int = 0


def run_stage(
    conn: sqlite3.Connection,
    stage: Stage,
    *,
    limit: int | None = None,
    progress: Callable[[Stage, RunStats], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
) -> RunStats:
    """Run one stage until nothing reachable is left (or `limit` items are processed).

    should_stop lets a step stop in the middle of an item (see check_stop).
    """
    stats = RunStats()
    _local.should_stop = should_stop
    try:
        _run_batches(conn, stage, stats, limit, progress)
    finally:
        _local.should_stop = None
    return stats


def _run_batches(conn, stage: Stage, stats: RunStats, limit: int | None, progress) -> None:
    while limit is None or stats.done + stats.failed < limit:
        size = stage.batch_size if limit is None else min(stage.batch_size, limit - stats.done - stats.failed)
        batch = claim(conn, stage, size)
        if not batch:
            break
        try:
            results = stage.run(conn, batch)
        except BaseException as e:
            if isinstance(e, Exception):
                results = {item.content_id: f"{type(e).__name__}: {e}" for item in batch}
            else:  # Ctrl+C or shutdown: give the batch back
                release(conn, stage, [item.content_id for item in batch])
                raise
        missing = [i.content_id for i in batch if i.content_id not in results]
        for cid in missing:
            results[cid] = "stage returned no result"
        d, f = complete(conn, stage, results)
        stats.done += d
        stats.failed += f
        stats.batches += 1
        if progress:
            progress(stage, stats)


def progress_table(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT stage, status, COUNT(*) AS n FROM stage_state GROUP BY stage, status ORDER BY stage, status"
    ).fetchall()
