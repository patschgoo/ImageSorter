"""Runs scanning and the indexing steps in a background thread for the app.

The app window polls `Indexer.snapshot()` to show progress. `stop()` ends at
the next safe point; finished work is kept and the rest continues next time.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from pathlib import Path

from imagesorter import jobs
from imagesorter.db import connect, setting_bool
from imagesorter.scanner import ScanOptions, ScanStats, scan_all
from imagesorter.volumes import VolumeResolver, refresh_volumes

log = logging.getLogger(__name__)

PHASE_LABELS = {
    "idle": "Up to date",
    "scan": "Looking for new files",
    "metadata": "Reading dates and places",
    "thumbs": "Making previews",
    "visual": "Making pictures searchable",
    "text": "Reading text in pictures",
    "faces": "Finding faces",
    "speech": "Listening to what is said",
    "sounds": "Listening to sounds",
    "understand": "Describing videos and photos",
    "frames": "Keeping video frames",
}


class Stopped(BaseException):
    """Raised inside a progress callback to end a run early (like Ctrl+C)."""


def scan_options(conn, data_dir: Path, allow_empty: bool = False) -> ScanOptions:
    return ScanOptions(
        honor_nomedia=setting_bool(conn, "honor_nomedia", True),
        skip_cloud_only=setting_bool(conn, "skip_cloud_only", True),
        allow_empty=allow_empty,
        exclude=(str(data_dir),),
    )


def reachable_pending(conn, stage: jobs.Stage) -> int:
    """Items this step can do now: waiting, on a connected drive, earlier steps done."""
    req = ",".join("?" * len(stage.requires)) or "NULL"
    return conn.execute(
        "SELECT COUNT(*) FROM stage_state s WHERE s.stage=? AND s.status IN ('pending','running')"
        " AND (s.lease_until IS NULL OR s.lease_until <= ?) AND EXISTS"
        " (SELECT 1 FROM files f JOIN volumes v USING (volume_id)"
        "  WHERE f.content_id=s.content_id AND f.status='present' AND v.is_online=1)"
        f" AND NOT EXISTS (SELECT 1 FROM stage_state r WHERE r.content_id=s.content_id AND r.stage IN ({req})"
        "  AND r.status <> 'done')",
        (stage.name, time.time(), *stage.requires),
    ).fetchone()[0]


class Indexer:
    def __init__(self, db_path: Path, resolver_factory: Callable[[], VolumeResolver]):
        self.db_path = Path(db_path)
        self.resolver_factory = resolver_factory
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._again = threading.Event()
        self._finishing = False   # the worker decided to end; a new start needs a new thread
        self._thread: threading.Thread | None = None
        self._roots: set[int] | None = None     # the next run scans only these folders (None: all)
        self._state = {
            "running": False, "phase": "idle", "label": PHASE_LABELS["idle"],
            "done": 0, "total": 0, "found": 0, "failed": 0,
            "started_at": None, "finished_at": None, "summary": None,
            "problems": [], "skipped_steps": [], "generation": 0,
        }

    # -- public API ----------------------------------------------------------
    def snapshot(self) -> dict:
        with self._lock:
            return dict(self._state, problems=list(self._state["problems"]))

    def start(self, root_ids: list[int] | None = None) -> bool:
        """Start a run. If one is running, another run follows it (new folder added).
        With `root_ids`, only those folders are scanned (the AI steps run as always)."""
        with self._lock:
            want = set(root_ids) if root_ids is not None else None
            if self._thread and self._thread.is_alive() and not self._finishing:
                self._stop.clear()   # Continue right after Pause: the running pass goes on
                if self._again.is_set():
                    self._roots = None if want is None or self._roots is None else self._roots | want
                else:
                    self._roots = want
                self._again.set()
                return False
            self._roots = want
            self._stop.clear()
            self._again.clear()
            self._finishing = False
            prev = self._thread if self._thread and self._thread.is_alive() else None
            self._thread = threading.Thread(target=self._loop, args=(prev,), name="indexer", daemon=True)
            self._state.update(running=True, started_at=time.time(), problems=[], skipped_steps=[])
            self._thread.start()
            return True

    def stop(self, wait: float = 0) -> None:
        self._again.clear()
        self._stop.set()
        if wait and self._thread:
            self._thread.join(wait)

    def is_running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    # -- worker ----------------------------------------------------------------
    def _set(self, **kw) -> None:
        with self._lock:
            if "phase" in kw:
                kw.setdefault("label", PHASE_LABELS.get(kw["phase"], kw["phase"]))
            self._state.update(kw)
            self._state["generation"] += 1

    def _loop(self, prev: threading.Thread | None = None) -> None:
        if prev is not None:   # the last run was just ending when this one was asked for
            prev.join()
            self._set(running=True)
        try:
            while True:
                self._run_once()
                with self._lock:   # decided under the lock, so a start() now is not lost
                    if self._stop.is_set() or not self._again.is_set():
                        self._finishing = True
                        break
                    self._again.clear()
        finally:
            with self._lock:
                last = self._thread is threading.current_thread()
            if last:
                self._set(running=False, phase="idle", done=0, total=0, finished_at=time.time())

    def _run_once(self) -> None:
        conn = connect(self.db_path)
        problems: list[str] = []
        summary: dict = {}
        try:
            resolver = self.resolver_factory()
            refresh_volumes(conn, resolver)
            self._set(phase="scan", done=0, total=0, found=0, failed=0)

            def scan_progress(stats: ScanStats, rel: str) -> None:
                self._set(found=stats.seen, done=stats.added + stats.changed)
                if self._stop.is_set():
                    raise Stopped

            with self._lock:
                roots, self._roots = self._roots, None
            stats = scan_all(conn, resolver, options=scan_options(conn, self.db_path.parent), progress=scan_progress,
                             root_ids=sorted(roots) if roots is not None else None)
            problems += stats.errors[:50] + stats.notes
            summary.update(found=stats.seen, added=stats.added, missing=stats.missing, offline=stats.roots_offline)

            jobs.sync_versions(conn)
            skipped = []
            for stage in jobs.stages().values():
                if self._stop.is_set():
                    raise Stopped
                if stage.check:
                    try:
                        stage.check(conn)
                    except Exception as e:  # noqa: BLE001 - shown in the app
                        skipped.append({"step": stage.name, "reason": str(e).splitlines()[0],
                                        "off": isinstance(e, jobs.StepOff)})
                        continue
                total = reachable_pending(conn, stage)
                self._set(phase=stage.name, done=0, failed=0, total=total)
                if total:

                    def progress(st, rs) -> None:
                        self._set(done=rs.done + rs.failed, failed=rs.failed)
                        if self._stop.is_set():
                            raise Stopped

                    rs = jobs.run_stage(conn, stage, progress=progress, should_stop=self._stop.is_set)
                    summary[stage.name] = {"done": rs.done, "failed": rs.failed}
                if stage.after and not self._stop.is_set():
                    self._set(phase=stage.name + "_after", label=stage.after_title or stage.title, done=0, total=0)
                    try:
                        stage.after(conn)
                    except Exception as e:  # noqa: BLE001 - shown in the app, indexing goes on
                        log.exception("%s failed", stage.after_title)
                        problems.append(f"{stage.after_title or stage.name}: {e}")
            self._set(skipped_steps=skipped)
        except (Stopped, jobs.Interrupted):
            summary["stopped"] = True
        except Exception as e:  # noqa: BLE001 - keep the app alive, show the problem
            log.exception("indexing failed")
            problems.append(f"Indexing stopped because of an error: {e}")
        finally:
            conn.close()
            self._set(summary=summary, problems=problems)
            _free_indexing_models()


def _free_indexing_models() -> None:
    """After a run, give back the memory of the models only indexing needs: the description model
    (1.5 to 1.8 GB, on the graphics card when there is one) and Whisper. They load again when the
    next run (or Ask) needs them. The smart-search and sound models stay: searches use them."""
    try:
        from imagesorter.stages import speech, understand

        understand.release()
        speech.release()
    except Exception:  # noqa: BLE001 - freeing memory must never stop the app
        log.debug("could not release the models", exc_info=True)
