"""Runs scanning and the indexing steps in a background thread for the app.

The app window polls `Indexer.snapshot()` to show progress. `stop()` ends at
the next safe point; finished work is kept and the rest continues next time.
A drive unplugged during a run is skipped for the rest of it; the indexer then
watches for it and starts again for that drive once it is back.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from pathlib import Path

from imagesorter import jobs, power
from imagesorter.db import connect, setting_bool
from imagesorter.scanner import UNPLUGGED_NOTE, ScanOptions, ScanStats, scan_all
from imagesorter.volumes import VolumeResolver, describe, refresh_volumes

log = logging.getLogger(__name__)

PHASE_LABELS = {
    "idle": "Up to date",
    "scan": "Looking for new files",
    "metadata": "Reading dates and places",
    "origin": "Telling photos from screenshots and downloads",
    "thumbs": "Making previews",
    "hashes": "Looking for duplicates",
    "quality": "Finding the best shots",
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
    WATCH_EVERY_S = 30.0           # how often to look for a drive that went away during a run
    WATCH_FOR_S = 7 * 24 * 3600.0  # and for how long

    def __init__(self, db_path: Path, resolver_factory: Callable[[], VolumeResolver]):
        self.db_path = Path(db_path)
        self.resolver_factory = resolver_factory
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._again = threading.Event()
        self._finishing = False   # the worker decided to end; a new start needs a new thread
        self._thread: threading.Thread | None = None
        self._roots: set[int] | None = None     # the next run scans only these folders (None: all)
        self._waiting: set[int] = set()         # drives unplugged during a run, watched until back
        self._watch_cancel = threading.Event()
        self._watcher: threading.Thread | None = None
        self._state = {
            "running": False, "phase": "idle", "label": PHASE_LABELS["idle"],
            "done": 0, "total": 0, "found": 0, "failed": 0,
            "started_at": None, "finished_at": None, "summary": None,
            "problems": [], "skipped_steps": [], "generation": 0, "game": None,
        }

    # -- public API ----------------------------------------------------------
    def snapshot(self) -> dict:
        with self._lock:
            out = dict(self._state, problems=list(self._state["problems"]))
        out["compute"] = _compute_status()
        return out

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
            self._watch_cancel.clear()
            self._stop.clear()
            self._again.clear()
            self._finishing = False
            prev = self._thread if self._thread and self._thread.is_alive() else None
            self._thread = threading.Thread(target=self._loop, args=(prev,), name="indexer", daemon=True)
            self._state.update(running=True, started_at=time.time(), problems=[], skipped_steps=[])
            self._thread.start()
            return True

    def stop(self, wait: float = 0) -> None:
        self._watch_cancel.set()   # paused: do not start again by itself when a drive comes back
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
            conn = connect(self.db_path)
            try:
                keep_awake = setting_bool(conn, "keep_awake", True)
            finally:
                conn.close()
        except Exception:  # noqa: BLE001 - the run itself shows what is wrong with the index
            keep_awake = True
        try:
            with power.awake(keep_awake):
                self._runs()
        finally:
            with self._lock:
                last = self._thread is threading.current_thread()
            if last:
                self._set(running=False, phase="idle", done=0, total=0, finished_at=time.time(), game=None)

    def _runs(self) -> None:
        while True:
            self._run_once()
            with self._lock:   # decided under the lock, so a start() now is not lost
                if self._stop.is_set() or not self._again.is_set():
                    self._finishing = True
                    break
                self._again.clear()

    def _before_gpu_batch(self, stage: jobs.Stage, for_games: bool) -> None:
        """Before each graphics-card batch: wait for a game, and try the card again when it failed
        a while ago (the models load anew and take the card if it works)."""
        if for_games:
            self._hold_for_games(stage)
        try:
            from imagesorter.ai import runtime

            if runtime.gpu_retry_due():
                log.info("trying the graphics card again for %s", stage.name)
                release_models()
        except ImportError:
            pass

    @staticmethod
    def _gpu_trouble(message: str) -> bool:
        """A graphics-card step failed: if the card broke, switch to the processor (True)."""
        try:
            from imagesorter.ai import runtime
        except ImportError:
            return False
        if runtime.gpu_down() or not runtime.is_gpu_error(message):
            return False
        runtime.gpu_failed(message)
        release_models()
        return True

    def _hold_for_games(self, stage: jobs.Stage) -> None:
        """Settings → Pause for games: before a graphics-card batch, wait while a game runs."""
        why = power.game_running()
        if not why:
            return
        log.info("a game is running (%s): %s waits", why, stage.name)
        _free_indexing_models()
        try:
            from imagesorter.ai import runtime

            runtime.release_all()      # the smart-search model too: the game gets the card's memory
        except Exception:  # noqa: BLE001 - freeing memory must never stop indexing
            log.debug("could not release the models", exc_info=True)
        self._set(game=why)
        try:
            while why:
                if self._stop.wait(power.GAME_CHECK_EVERY_S):
                    raise Stopped
                why = power.game_running()
        finally:
            self._set(game=None)
        log.info("the game is closed: %s goes on", stage.name)

    def _run_once(self) -> None:
        conn = connect(self.db_path)
        problems: list[str] = []
        summary: dict = {}
        offline_before: set[int] | None = None
        try:
            resolver = self.resolver_factory()
            refresh_volumes(conn, resolver)
            offline_before = _offline(conn)
            self._set(phase="scan", done=0, total=0, found=0, failed=0)

            def scan_progress(stats: ScanStats, rel: str) -> None:
                self._set(found=stats.seen, done=stats.added + stats.changed)
                if self._stop.is_set():
                    raise Stopped

            with self._lock:
                roots, self._roots = self._roots, None
            stats = scan_all(conn, resolver, options=scan_options(conn, self.db_path.parent), progress=scan_progress,
                             root_ids=sorted(roots) if roots is not None else None)
            problems += stats.errors[:50] + [n for n in stats.notes if not n.endswith(UNPLUGGED_NOTE)]
            summary.update(found=stats.seen, added=stats.added, missing=stats.missing, offline=stats.roots_offline)

            jobs.sync_versions(conn)
            jobs.retry_stale_failed(conn)
            _reread_basic_metadata(conn)
            for_games = setting_bool(conn, "pause_for_games", True)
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

                    try:
                        rs = jobs.run_stage(conn, stage, progress=progress, should_stop=self._stop.is_set,
                                            resolver=resolver,
                                            hold=lambda st: self._before_gpu_batch(st, for_games),
                                            gpu_trouble=self._gpu_trouble)
                    except jobs.StepOff as e:     # its model does not load: the files wait, the rest goes on
                        skipped.append({"step": stage.name, "reason": str(e).splitlines()[0], "off": False})
                        problems.append(str(e).splitlines()[0])
                        continue
                    summary[stage.name] = {"done": rs.done, "failed": rs.failed}
                    if rs.waiting:
                        summary[stage.name]["waiting"] = rs.waiting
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
            try:
                if offline_before is not None:   # drives that went away during this run
                    problems += self._drives_gone(conn, _offline(conn) - offline_before)
            except Exception:  # noqa: BLE001 - only a note, and the watcher
                log.exception("could not note the disconnected drives")
            conn.close()
            self._set(summary=summary, problems=problems)
            _free_indexing_models()

    # -- drives unplugged during a run -------------------------------------------
    def _drives_gone(self, conn, gone: set[int]) -> list[str]:
        """Note the drives and watch for them: when one is back, index it again."""
        if not gone:
            return []
        notes = [
            f"{describe(row)} was disconnected during indexing. Its files are not marked as failed: "
            "they are done when it is connected again."
            for row in conn.execute(
                f"SELECT * FROM volumes WHERE volume_id IN ({','.join('?' * len(gone))}) ORDER BY volume_id",
                sorted(gone),
            )
        ]
        with self._lock:
            self._waiting |= gone
            if self._watcher is None or not self._watcher.is_alive():
                self._watcher = threading.Thread(target=self._watch, name="drive-watch", daemon=True)
                self._watcher.start()
        return notes

    def waiting_drives(self) -> set[int]:
        with self._lock:
            return set(self._waiting)

    def _watch(self) -> None:
        """Look every WATCH_EVERY_S for the drives in _waiting; start a run for those that are back."""
        until = time.time() + self.WATCH_FOR_S
        try:
            while not self._watch_cancel.wait(self.WATCH_EVERY_S) and time.time() < until:
                with self._lock:
                    waiting = set(self._waiting)
                    if not waiting:
                        self._watcher = None   # decided under the lock: a drive noted now starts a new watcher
                        return
                try:
                    roots = self._roots_back(waiting)
                except Exception:  # noqa: BLE001 - try again next time
                    log.exception("checking for drives that came back failed")
                    continue
                if roots is not None:
                    log.info("a drive is back, indexing it again")
                    self.start(roots)
        finally:
            with self._lock:
                if self._watcher is threading.current_thread():
                    self._waiting.clear()   # paused or waited long enough: the next run finds them anyway
                    self._watcher = None

    def _roots_back(self, waiting: set[int]) -> list[int] | None:
        """Folders on waiting drives that are connected again (those drives stop being waited for),
        or None when none is back."""
        resolver = self.resolver_factory()
        conn = connect(self.db_path)
        try:
            back = set()
            for row in conn.execute(
                f"SELECT volume_id, guid, serial FROM volumes WHERE volume_id IN ({','.join('?' * len(waiting))})",
                sorted(waiting),
            ).fetchall():
                if resolver.locate(row["guid"], row["serial"]):
                    back.add(row["volume_id"])
            if not back:
                return None
            roots = [r[0] for r in conn.execute(
                f"SELECT root_id FROM roots WHERE volume_id IN ({','.join('?' * len(back))}) ORDER BY root_id",
                sorted(back),
            )]
        finally:
            conn.close()
        with self._lock:
            self._waiting -= back
        return roots


def _offline(conn) -> set[int]:
    return {r[0] for r in conn.execute("SELECT volume_id FROM volumes WHERE is_online=0")}


def _compute_status() -> dict:
    try:
        from imagesorter.ai import runtime

        return runtime.compute_status()
    except ImportError:
        return {"fallback": False}


def _reread_basic_metadata(conn) -> int:
    """Files read without ExifTool (basic reading) are read again once ExifTool is there."""
    try:
        from imagesorter.stages import metadata

        metadata.fill_lengths(conn)
        return metadata.requeue_basic(conn)
    except Exception:  # noqa: BLE001 - only a better reading later; never stop indexing for it
        log.debug("could not queue the files read without ExifTool", exc_info=True)
        return 0


def release_models() -> None:
    """Unload every model, so the next batch loads them anew (on the graphics card if it works)."""
    _free_indexing_models()
    try:
        from imagesorter.ai import runtime
        from imagesorter.stages import sounds

        sounds.release()
        runtime.release_all()
    except Exception:  # noqa: BLE001 - freeing memory must never stop indexing
        log.debug("could not release the models", exc_info=True)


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
