"""ImageSorter desktop app: a window around the local server.

On Windows the window uses Edge WebView2 (built into Windows 11) through
pywebview. Elsewhere, or with --browser, the default browser is used.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import webbrowser
from logging.handlers import RotatingFileHandler
from pathlib import Path

from imagesorter import __version__
from imagesorter.paths import IS_WINDOWS, default_data_dir, moved_index

log = logging.getLogger("imagesorter")

TITLE = "ImageSorter"


def _setup_logging(data_dir: Path) -> None:
    (data_dir / "logs").mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(data_dir / "logs" / "app.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(handler)


def _ask(text: str) -> bool:
    """A question with Yes and No, before there is a window."""
    if IS_WINDOWS:
        import ctypes

        return ctypes.windll.user32.MessageBoxW(None, text, TITLE, 0x04 | 0x30) == 6   # MB_YESNO, MB_ICONWARNING; IDYES
    print(text, file=sys.stderr)
    return False


def _message_box(text: str) -> None:
    if IS_WINDOWS:
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, text, TITLE, 0x40)  # MB_ICONINFORMATION
    else:
        print(text, file=sys.stderr)


class SingleInstance:
    """Keep one app per index: two indexers on one database would fight."""

    def __init__(self, data_dir: Path):
        self.path = data_dir / "app.lock"
        self.handle = None

    def acquire(self, wait: float = 0) -> bool:
        """Take the lock; with wait, keep trying that many seconds (the app that restarts us is closing)."""
        end = time.time() + wait
        while not self._try():
            if time.time() >= end:
                return False
            time.sleep(0.5)
        return True

    def _try(self) -> bool:
        self.handle = open(self.path, "a+b")  # noqa: SIM115 - held for the app's lifetime
        try:
            if IS_WINDOWS:
                import msvcrt

                self.handle.seek(0)
                msvcrt.locking(self.handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(self.handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.handle.close()
            self.handle = None
            return False
        return True


_RUNNING = None
RUNNING_FILE = "app-running.json"   # port and key of the running app, so a second start can show its window


def _show_running(data_dir: Path) -> bool:
    """Ask the ImageSorter that is already running (maybe only in the tray) to show its window."""
    try:
        info = json.loads((data_dir / RUNNING_FILE).read_text(encoding="utf-8"))
        req = urllib.request.Request(f"http://127.0.0.1:{int(info['port'])}/api/app/show", data=b"{}", method="POST",
                                     headers={"X-Token": info["token"], "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=5):
            return True
    except (OSError, ValueError, KeyError):
        return False


def _start_again(argv: list[str]) -> None:
    """Start a new ImageSorter that waits for this one to close (after moving the index)."""
    if getattr(sys, "frozen", False):
        cmd = [sys.executable, *argv]
    else:
        cmd = [sys.executable, "-m", "imagesorter.app", *argv]
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen([*cmd, "--wait-lock", "60"], creationflags=flags, close_fds=True)


def _announce_running() -> None:
    """Hold a named mutex while the app runs.

    The installer and uninstaller look for it (AppMutex) and ask to close
    ImageSorter first, so no file of the app is in use while it is replaced.
    """
    global _RUNNING
    if IS_WINDOWS:
        import ctypes

        try:
            _RUNNING = ctypes.windll.kernel32.CreateMutexW(None, False, "ImageSorterRunning")
        except (AttributeError, OSError):
            log.warning("could not create the running marker", exc_info=True)


class JsApi:
    """Functions the page can call through window.pywebview.api (native dialogs)."""

    def __init__(self) -> None:
        self._window = None

    def _dialog(self, kind: str, **kw):
        import webview

        enum = getattr(webview, "FileDialog", None)
        if kind == "folder":
            dialog = enum.FOLDER if enum else webview.FOLDER_DIALOG
        else:
            dialog = enum.OPEN if enum else webview.OPEN_DIALOG
        result = self._window.create_file_dialog(dialog, **kw)
        if not result:
            return None
        return result[0] if isinstance(result, (list, tuple)) else result

    def pick_folder(self):
        return self._dialog("folder")

    def pick_exiftool(self):
        return self._dialog("file", file_types=("Programs (*.exe)", "All files (*.*)"))

    def pick_backup(self):
        return self._dialog("file", file_types=("ImageSorter backup (*.json)", "All files (*.*)"))

    def pick_save(self, name):
        import webview

        enum = getattr(webview, "FileDialog", None)
        dialog = enum.SAVE if enum else webview.SAVE_DIALOG
        result = self._window.create_file_dialog(dialog, save_filename=str(name or "ImageSorter backup.json"),
                                                 file_types=("ImageSorter backup (*.json)",))
        if not result:
            return None
        return result[0] if isinstance(result, (list, tuple)) else result


WINDOW_PROBE = """JSON.stringify({
  card: ((document.querySelector('#index-card') || {}).textContent || '').trim().slice(0, 120),
  api: !!(window.pywebview && window.pywebview.api && window.pywebview.api.pick_folder),
  errors: window.__errors || [],
  agent: navigator.userAgent,
})"""


def _check_window(server, report) -> None:
    """Open the real window, wait for the page to run and talk to the app, close it."""
    import webview

    seen: dict = {}

    def probe(window) -> None:
        try:
            end = time.time() + 60
            while time.time() < end:
                try:
                    seen.update(json.loads(window.evaluate_js(WINDOW_PROBE) or "{}"))
                except Exception as e:  # noqa: BLE001 - page not ready yet
                    seen["error"] = repr(e)
                if seen.get("card") and seen.get("api"):
                    break
                time.sleep(0.5)
        finally:
            window.destroy()

    api = JsApi()
    window = webview.create_window(f"{TITLE} self-check", server.url, js_api=api, width=1100, height=720)
    api._window = window
    webview.start(probe, window, private_mode=True)
    ok = bool(seen.get("card")) and bool(seen.get("api")) and not seen.get("errors")
    report.add("window", ok, json.dumps(seen)[:600])


def _window_available() -> bool:
    try:
        import webview  # noqa: F401
    except ImportError:
        return False
    return True


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="ImageSorter", description="ImageSorter desktop app")
    p.add_argument("--data-dir", type=Path, default=None)
    p.add_argument("--browser", action="store_true", help="open in the default browser instead of a window")
    p.add_argument("--port", type=int, default=0)
    p.add_argument("--check", action="store_true",
                   help="self-test: index a sample folder, open the window briefly, write check.json, exit")
    p.add_argument("--smart", action="store_true",
                   help="with --check: also test smart search (downloads the model unless IMAGESORTER_MODELS has it)")
    p.add_argument("--no-index", action="store_true", help="do not start indexing on launch")
    p.add_argument("--background", action="store_true", help="start in the tray without a window (Start with Windows)")
    p.add_argument("--wait-lock", type=float, default=0, help=argparse.SUPPRESS)
    args = p.parse_args(argv)
    if sys.stdout is None:  # windowed exe or pythonw: no console to print to
        sys.stdout = sys.stderr = open(os.devnull, "w")  # noqa: SIM115

    if args.check and args.data_dir is None:  # never touch the real library
        args.data_dir = Path(tempfile.mkdtemp(prefix="imagesorter-check-"))
    data_dir = (args.data_dir or default_data_dir()).resolve()
    moved = None if args.data_dir else moved_index()
    if moved is not None and moved.resolve() != data_dir:
        # The index was moved to a drive that is not connected now: do not start an empty one.
        _message_box(f"ImageSorter's index is in {moved}, which cannot be reached right now.\n\n"
                     "Connect that drive and start ImageSorter again.")
        return 1
    data_dir.mkdir(parents=True, exist_ok=True)
    _setup_logging(data_dir)
    log.info("ImageSorter %s starting, data in %s", __version__, data_dir)

    lock = SingleInstance(data_dir)
    if not lock.acquire(args.wait_lock):
        if not args.background and not _show_running(data_dir):
            _message_box("ImageSorter is already running.")
        return 0
    _announce_running()

    from imagesorter import damaged, relocate
    from imagesorter.server import AppServer

    relocate.finish_move(data_dir)   # after the index was moved: tidy up where it was
    try:
        server = AppServer(data_dir, port=args.port)
    except sqlite3.DatabaseError as e:
        if not damaged.is_damage(e):
            raise
        log.exception("the index is damaged")
        if not _ask(damaged.question(data_dir)):
            return 1
        kept = damaged.start_again(data_dir)
        log.warning("started a new index, the damaged one is %s", kept)
        server = AppServer(data_dir, port=args.port)
    server.start()
    running_file = data_dir / RUNNING_FILE
    try:
        running_file.write_text(json.dumps({"port": server.port, "token": server.token}), encoding="utf-8")
    except OSError:
        log.warning("could not write %s", running_file)
    try:
        if args.check:
            from imagesorter import selfcheck

            report = selfcheck.run(server, data_dir, smart=args.smart)
            if not args.browser and _window_available():
                _check_window(server, report)
            report.save(data_dir / "check.json")
            print(json.dumps({"ok": report.ok, "steps": report.steps}, indent=2))
            return 0 if report.ok else 1

        if not args.no_index:
            with server.db() as conn:
                if conn.execute("SELECT COUNT(*) FROM roots").fetchone()[0]:
                    server.indexer.start()  # quick check for new files on every start

        restart: list[list[str]] = []
        if not args.browser and _window_available():
            _run_window(server, data_dir, args, restart)
        else:
            quit_now = threading.Event()
            server.quit_app = quit_now.set
            server.restart_app = lambda: (restart.append([]), quit_now.set())
            if not args.background:
                webbrowser.open(server.url)
            print(f"ImageSorter is running at {server.url}\nPress Ctrl+C to quit.")
            try:
                while not quit_now.wait(1):
                    pass
            except KeyboardInterrupt:
                pass
        if restart:
            _start_again(["--data-dir", str(relocate.current_data_dir())] if args.data_dir else [])
        return 0
    finally:
        log.info("shutting down")
        server.stop()
        try:
            running_file.unlink(missing_ok=True)
        except (OSError, NameError):
            pass


def _work_area() -> tuple[float, float, float, float] | None:
    """(left, top, width, height) of the main screen without the taskbar, in the window's units (96 dpi)."""
    if not IS_WINDOWS:
        return None
    import ctypes
    from ctypes import wintypes

    try:
        user32 = ctypes.windll.user32
        r = wintypes.RECT()
        if not user32.SystemParametersInfoW(0x30, 0, ctypes.byref(r), 0):       # SPI_GETWORKAREA
            return None
        scale = (user32.GetDpiForSystem() or 96) / 96
        return r.left / scale, r.top / scale, (r.right - r.left) / scale, (r.bottom - r.top) / scale
    except (OSError, AttributeError):
        return None


def _window_place(area: tuple[float, float, float, float] | None) -> dict:
    """The window's size and place: 1360x860 in the middle, or all of a smaller screen."""
    if area is None:
        return {"width": 1360, "height": 860, "min_size": (960, 620)}
    left, top, width, height = area
    w, h = min(1360, int(width)), min(860, int(height))
    return {"width": w, "height": h, "min_size": (min(960, w), min(620, h)),
            "x": int(left + (width - w) / 2), "y": int(top + (height - h) / 2)}


def _run_window(server, data_dir: Path, args, restart: list) -> None:
    """The app window. With Start with Windows on, closing it keeps ImageSorter in the tray."""
    import webview

    from imagesorter import autostart
    from imagesorter.tray import Tray

    tray = Tray(on_open=lambda: show(), on_check=server.indexer.start, on_quit=lambda: quit_app())
    in_tray = (args.background or autostart.is_on()) and tray.start()
    api = JsApi()
    window = webview.create_window(
        TITLE, server.url, js_api=api, **_window_place(_work_area()),
        background_color="#0E1013", text_select=False, hidden=bool(args.background and in_tray),
    )
    api._window = window
    quitting = threading.Event()

    def show() -> None:
        window.show()
        window.restore()

    def quit_app() -> None:
        quitting.set()
        tray.stop()
        window.destroy()

    def on_closing():
        if tray.running and not quitting.is_set():
            window.hide()        # stays in the tray; Quit in the tray menu closes it
            return False
        return None

    window.events.closing += on_closing
    server.quit_app = quit_app
    server.restart_app = lambda: (restart.append([]), quit_app())
    server.show_app = show
    server.tray_start = lambda: tray.running or tray.start()
    server.tray_stop = tray.stop
    webview.start(private_mode=False, storage_path=str(data_dir / "webview"))
    tray.stop()


if __name__ == "__main__":
    raise SystemExit(main())
