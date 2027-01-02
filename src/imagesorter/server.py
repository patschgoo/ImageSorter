"""Local web server behind the app window.

Listens on 127.0.0.1 only, on a random port, and every API call must carry
the session token the window was opened with. Nothing is reachable from the
network.

The phone page (phone.py) is a second, separate listener, only when turned on and
only on this PC's Tailscale address. It serves ui/m.html and a read-only part of
the API, each call carrying the key of a paired phone.
"""

from __future__ import annotations

import json
import logging
import math
import mimetypes
import os
import queue
import re
import secrets
import shutil
import socket
import ssl
import subprocess
import sys
import threading
import time
import webbrowser
from contextlib import closing, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

from imagesorter import (
    __version__,
    albums,
    ask,
    autostart,
    backup,
    claude,
    clock,
    clips,
    copyout,
    dates,
    dupes,
    edits,
    events,
    gpslog,
    kinds,
    library,
    nas,
    people,
    phone,
    pins,
    places,
    power,
    programs,
    relocate,
    sortfolders,
    tailscale,
    tools,
    trash,
    quality,
    trips,
    updates,
    xmp,
)
from imagesorter.ai import faces as ai_faces
from imagesorter.ai import models as ai_models
from imagesorter.ai import runtime as ai_runtime
from imagesorter.ai import sounds as ai_sounds
from imagesorter.ai import speech as ai_speech
from imagesorter.ai import vlm as ai_vlm
from imagesorter.db import connect, get_setting, set_setting, setting_bool, transaction
from imagesorter.imaging import BROWSER_IMAGE_EXTS, open_photo, save_webp, video_frame
from imagesorter.indexer import Indexer
from imagesorter.paths import IS_WINDOWS, join_rel, long_path, rel_key
from imagesorter.scanner import add_root, remove_root
from imagesorter.search import Search, split_names
from imagesorter.stages import faces as faces_stage
from imagesorter.stages import frames as frames_stage
from imagesorter.stages import ocr as ocr_stage
from imagesorter.stages import sounds as sounds_stage
from imagesorter.stages import speech as speech_stage
from imagesorter.stages import understand as understand_stage
from imagesorter.stages import visual
from imagesorter.stages.thumbs import thumb_path
from imagesorter.volumes import default_resolver, describe, refresh_volumes

log = logging.getLogger(__name__)
mimetypes.add_type("application/manifest+json", ".webmanifest")

UI_DIR = Path(__file__).parent / "ui"
PREVIEW_PX = 1600
HEX = r"([0-9a-f]{32})"
VIDEO_MIME = {".mts": "video/mp2t", ".m2ts": "video/mp2t", ".mkv": "video/x-matroska", ".3gp": "video/3gpp"}
# Switches in Settings, with what they are until changed.
CHOICE_SETTINGS = {"theme": ("system", "light", "dark"), "language": ("auto", "en", "de", "fr", "es", "it", "nl")}   # the first is the default
BOOL_SETTINGS = {"honor_nomedia": True, "skip_cloud_only": True, "search_gpu": True,
                 "check_hourly": True, "update_weekly": False, "show_originals": False, "online_map": True,
                 "keep_awake": True, "pause_for_games": True}
# The online map of the globe (ui/globe.js): close up, the browser asks this map service for map pieces.
# OpenTopoMap: OpenStreetMap streets on shaded terrain, free, no key. "map_tiles" in Settings takes another.
MAP_TILES = "https://{s}.tile.opentopomap.org/{z}/{x}/{y}.png"
MAP_CREDIT = "Map: © OpenStreetMap contributors, SRTM · style: © OpenTopoMap (CC-BY-SA)"
HOUR = 3600
SEARCH_PENDING = "search_download"         # setting: the search model being downloaded, to go on after a restart
RESUME_WAITS = (0, 60, 300, 900, 3600)     # seconds between the tries to go on with model downloads


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


class AppServer:
    def __init__(self, data_dir: Path, resolver_factory=default_resolver, host: str = "127.0.0.1", port: int = 0,
                 phone_host: str | None = None, server: nas.ServerMode | None = None):
        self.data_dir = Path(data_dir)
        self.server = server            # on a NAS: any address, a password, folders under server.folders
        self.db_path = self.data_dir / "index.sqlite"
        conn = connect(self.db_path)   # create / upgrade once
        try:
            ai_models.set_mirror(get_setting(conn, "model_mirror"))   # Settings → Downloads
        except ValueError:
            ai_models.set_mirror(None)
        finally:
            conn.close()
        self.resolver_factory = resolver_factory
        self.token = secrets.token_urlsafe(18)
        self.indexer = Indexer(self.db_path, resolver_factory)
        self.search = Search(self.data_dir)
        self.download_queue = ai_models.DownloadQueue()   # models are downloaded one after another
        self.downloader = ai_models.Downloader(self.data_dir, queue=self.download_queue)
        self.downloader.on_finished = self._model_downloaded
        self.face_downloader = ai_models.Downloader(self.data_dir, queue=self.download_queue)
        self.face_downloader.on_finished = lambda spec: self.indexer.start()
        self.audio_downloader = ai_models.Downloader(self.data_dir, queue=self.download_queue)
        self.audio_downloader.on_finished = lambda spec: self.indexer.start()
        self.understand_downloader = ai_models.Downloader(self.data_dir, queue=self.download_queue)
        self.understand_downloader.on_finished = lambda spec: self.indexer.start()
        self.downloaders = {"search": self.downloader, "people": self.face_downloader,
                            "speech": self.audio_downloader, "videos": self.understand_downloader}
        self.hardware: dict = {"checked": False, "gpu": False, "gpu_name": None, "ocr": None}
        self.setup = {"installing": False, "message": None}
        self.programs = programs.Installer()
        self._space: tuple[float, dict] | None = None
        self._pool: queue.LifoQueue = queue.LifoQueue()
        self._volumes_checked = 0.0
        self._volumes_lock = threading.Lock()
        # The phone page: its own listener on the Tailscale address (phone_host: another one, for tests).
        self.phone_host = phone_host
        self.phone_pairing = phone.Pairing()
        self.phone_httpd: ThreadingHTTPServer | None = None
        self.phone_error: str | None = None
        self.phone_name: str | None = None       # the Tailscale name for HTTPS when phone_host is set (tests)
        self.phone_tls: ssl.SSLContext | None = None
        self.phone_tls_name: str | None = None
        self.phone_tls_error: str | None = None
        self._tls_checked = 0.0
        self._tls_busy = False
        self._phone_lock = threading.Lock()
        self._phone_wake = threading.Event()
        self._closing = threading.Event()
        self._tailscale: tuple[float, tailscale.Status] | None = None
        self._sync_marks: dict[int, tuple] = {}
        self._sync_checked = 0.0
        self.updater = updates.Installer(self.data_dir)
        self.update_info: dict | None = None     # a newer release found by the weekly check
        self._look_at_last_update()
        self.quit_app = None                     # set by the desktop app: close ImageSorter
        self.restart_app = None                  # set by the desktop app: start it again
        self.show_app = None                     # set by the desktop app: show the window (from the tray)
        self.tray_start = None                   # set by the desktop app: show the tray icon now
        self.tray_stop = None
        self.mover = relocate.Mover()
        self.copier = copyout.Copier()
        self.clipper = clips.Exporter()
        self.sorter = sortfolders.Sorter(self.db_path, rescan=lambda root_id: self.indexer.start([root_id]))
        self._sort_plans: dict[str, tuple[float, dict]] = {}   # previews that can be started
        self.xmp = xmp.Writer(self.db_path)
        try:
            with closing(connect(self.db_path)) as conn:
                self.sorter.recover(conn)
        except Exception:  # noqa: BLE001 - the history page shows the run as it is; tried again there
            log.warning("could not look at a sort run that was cut off", exc_info=True)
        self.dupes = dupes.Finder()
        self.events = events.Events()
        self._zips: dict[str, tuple[float, list[str], str]] = {}   # NAS: prepared zip downloads
        self.httpd = ThreadingHTTPServer((host, port), _Handler)
        self.httpd.daemon_threads = True
        self.httpd.app = self  # type: ignore[attr-defined]
        self._thread: threading.Thread | None = None

    @property
    def port(self) -> int:
        return self.httpd.server_address[1]

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/?t={self.token}"

    def start(self) -> None:
        self._thread = threading.Thread(target=self.httpd.serve_forever, name="http", daemon=True)
        self._thread.start()
        threading.Thread(target=self._check_hardware, name="hardware", daemon=True).start()
        threading.Thread(target=self._phone_loop, name="phone", daemon=True).start()
        threading.Thread(target=self._keep_sorted_loop, name="keep-sorted", daemon=True).start()
        threading.Thread(target=self._xmp_loop, name="xmp-loop", daemon=True).start()
        threading.Thread(target=self._resume_loop, name="resume-downloads", daemon=True).start()
        if not self.server:   # on a NAS, nas.py looks for new files every hour, and updates come with the image
            threading.Thread(target=self._background_loop, name="background", daemon=True).start()

    def _resume_loop(self) -> None:
        """Model downloads that were cut off (ImageSorter or the PC was closed) go on at the next start.
        Tried a few times, because right after the PC starts there may be no internet yet."""
        for wait in RESUME_WAITS:
            if self._closing.wait(wait):
                return
            try:
                if not self.resume_downloads():
                    return
            except Exception:  # noqa: BLE001 - tried again next round
                log.warning("could not go on with a model download", exc_info=True)

    def resume_downloads(self) -> bool:
        """Start the downloads of what is turned on but not there yet. False when nothing is missing."""
        with self.db() as conn:
            pending = ai_models.MODELS.get(get_setting(conn, SEARCH_PENDING) or "")
            faces = faces_stage.enabled(conn) and not ai_models.is_ready(self.data_dir, ai_faces.FACES)
            audio = _audio_needs(self, conn) if speech_stage.enabled(conn) else []
            videos = understand_stage.model(conn) if understand_stage.enabled(conn) else None
            # The model for this PC differs with and without a graphics card. When the card is only missing
            # right now, another gigabyte is not downloaded without being asked.
            if audio and not get_setting(conn, "speech_model") and self._any_ready(ai_speech.MODELS):
                audio = [m for m in audio if m.id not in ai_speech.MODELS]
            if videos and (ai_models.is_ready(self.data_dir, videos)
                           or not get_setting(conn, "understand_model") and self._any_ready(ai_vlm.MODELS)):
                videos = None
        if pending and not self.downloader.is_running():
            self.use_model(pending)
        if faces:
            self.face_downloader.start(ai_faces.FACES)
        if audio:
            self.audio_downloader.start(*audio)
        if videos:
            self.understand_downloader.start(videos)
        return bool(pending or faces or audio or videos)

    def _any_ready(self, specs: dict) -> bool:
        return any(ai_models.is_ready(self.data_dir, m) for m in specs.values())

    def _background_loop(self) -> None:
        """Every hour: look for new files (Settings, on at first). Once a week: ask GitHub for a
        newer version (Settings, off at first)."""
        if self._closing.wait(60):
            return
        last_scan = time.time()
        while True:
            try:
                with self.db() as conn:
                    hourly = setting_bool(conn, "check_hourly", BOOL_SETTINGS["check_hourly"])
                    weekly = setting_bool(conn, "update_weekly", BOOL_SETTINGS["update_weekly"])
                    last_update = get_setting(conn, "update_last_check")
                    has_roots = conn.execute("SELECT 1 FROM roots LIMIT 1").fetchone() is not None
                if (hourly and has_roots and time.time() - last_scan >= HOUR and not self.mover.busy
                        and not self.sorter.busy() and not self.indexer.snapshot().get("running")):
                    last_scan = time.time()
                    self.indexer.start()
                if weekly and updates.due(last_update):
                    self.check_update_now()
                if not self.mover.busy:
                    with self.db() as conn:
                        backup.auto(conn, self.data_dir)
            except Exception:  # noqa: BLE001 - try again next round
                log.warning("background check failed", exc_info=True)
            if self._closing.wait(300):
                return

    def _keep_sorted_loop(self) -> None:
        """Clean up → Sort folders → Keep it sorted (on a PC and a NAS): every few minutes, new photos that
        are indexed get sorted the same way, each time as a run of its own in the history."""
        while not self._closing.wait(sortfolders.KEEP_EVERY_S):
            try:
                if self.indexer.snapshot().get("running") or self.mover.busy or self.sorter.busy():
                    continue
                with self.db() as conn:
                    sortfolders.keep_sorted(conn, self.sorter)
            except Exception:  # noqa: BLE001 - tried again next round
                log.warning("keeping the folders sorted failed", exc_info=True)

    def _xmp_loop(self) -> None:
        """Settings → XMP sidecars: every few minutes, the sidecars of what changed are written."""
        while not self._closing.wait(xmp.EVERY_S):
            try:
                if self.sorter.busy() or self.mover.busy or self.xmp.busy():
                    continue
                with self.db() as conn:
                    on = setting_bool(conn, xmp.SETTING, False)
                if on:
                    self.xmp.start(wait=True)
            except Exception:  # noqa: BLE001 - tried again next round
                log.warning("writing XMP sidecars failed", exc_info=True)

    def _look_at_last_update(self) -> None:
        """An update that closed ImageSorter but was not installed is offered again, with a note."""
        missing = self.updater.recover()
        if not missing:
            return
        self.update_info = {"latest": missing, "newer": True, "url": updates.RELEASES_PAGE,
                            "setup": {"name": f"ImageSorter-{missing}-setup.exe"}}   # "Update now" asks GitHub again
        try:
            with closing(connect(self.db_path)) as conn, transaction(conn):
                set_setting(conn, "update_dismissed", "")
        except Exception:  # noqa: BLE001 - only a note
            log.warning("could not show the note about the update", exc_info=True)

    def check_update_now(self) -> dict:
        info = updates.check()
        with self.db() as conn, transaction(conn):
            set_setting(conn, "update_last_check", str(time.time()))
        self.update_info = info if info.get("newer") else None
        return info

    def can_update_here(self, info: dict | None) -> bool:
        return bool(info and info.get("newer") and info.get("setup") and updates.installed_app() and self.quit_app)

    def stop(self) -> None:
        self._closing.set()
        self._phone_wake.set()
        with self._phone_lock:
            self._close_phone()
        for d in self.downloaders.values():   # all first, or the next in line would start
            d.cancel()
        for d in self.downloaders.values():
            d.cancel(wait=5)
        # Docker gives a container 10 s to end: finished work is saved, the file in hand is done again later.
        self.indexer.stop(wait=6 if self.server else 10)
        self.httpd.shutdown()
        self.httpd.server_close()
        while not self._pool.empty():
            self._pool.get_nowait().close()

    @contextmanager
    def db(self):
        try:
            conn = self._pool.get_nowait()
        except queue.Empty:
            conn = connect(self.db_path, threads=True)
        try:
            yield conn
        finally:
            self._pool.put(conn)

    # -- the phone page and Syncthing folders ------------------------------------
    def tailscale_status(self, max_age: float = 20) -> tailscale.Status:
        now = time.time()
        if self._tailscale is None or now - self._tailscale[0] > max_age:
            self._tailscale = (now, tailscale.status())
        return self._tailscale[1]

    @property
    def phone_address(self) -> tuple[str, int] | None:
        return self.phone_httpd.server_address[:2] if self.phone_httpd else None  # type: ignore[return-value]

    def phone_url(self) -> str | None:
        addr = self.phone_address
        if addr and self.phone_tls is not None and self.phone_tls_name:
            return f"https://{self.phone_tls_name}:{addr[1]}/"
        return f"http://{addr[0]}:{addr[1]}/" if addr else None

    TLS_RECHECK_S = 86400        # a certificate is asked for again once a day (Tailscale renews it)
    TLS_RETRY_S = 3600           # after a failure, once an hour (or at once with "Try again")

    def _phone_tls_soon(self, name: str | None, want: bool) -> None:
        """Get (or renew) the Tailscale certificate in the background; HTTPS works once it is there."""
        if not want or not name:
            self.phone_tls = None
            self.phone_tls_error = None if not want else "This PC has no Tailscale name (MagicDNS is off): HTTPS needs one."
            if self.phone_httpd is not None:
                self.phone_httpd.tls = None   # type: ignore[attr-defined]
            return
        wait = self.TLS_RECHECK_S if self.phone_tls is not None else self.TLS_RETRY_S
        if self._tls_busy or (name == self.phone_tls_name and time.time() - self._tls_checked < wait):
            return
        self._tls_busy = True

        def run() -> None:
            try:
                crt, key = tailscale.cert(name, self.data_dir / "phone-tls")
                ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
                ctx.load_cert_chain(crt, key)
                self.phone_tls, self.phone_tls_error = ctx, None
                log.info("phone page: HTTPS certificate for %s", name)
            except (tailscale.CertError, OSError, ssl.SSLError) as e:
                self.phone_tls, self.phone_tls_error = None, str(e)
                log.info("phone page: no HTTPS: %s", e)
            finally:
                self.phone_tls_name = name
                self._tls_checked = time.time()
                self._tls_busy = False
                httpd = self.phone_httpd
                if httpd is not None:
                    httpd.tls = self.phone_tls   # type: ignore[attr-defined]

        threading.Thread(target=run, name="phone-cert", daemon=True).start()

    def _close_phone(self) -> None:
        if self.phone_httpd is not None:
            httpd, self.phone_httpd = self.phone_httpd, None
            httpd.shutdown()
            httpd.server_close()
            log.info("phone page stopped")

    def phone_refresh(self, max_age: float = 20) -> None:
        """Start, move or stop the phone listener to match the setting and the Tailscale address."""
        with self.db() as conn:
            on, port = phone.enabled(conn) and not self.server, phone.port(conn)  # on a NAS the phone page is /m
            https = phone.https_wanted(conn)
        with self._phone_lock:
            if self._closing.is_set():
                return
            host, error, name = None, None, None
            if on:
                if self.phone_host:
                    host, name = self.phone_host, self.phone_name
                else:
                    ts = self.tailscale_status(max_age)
                    host, name = (ts.ip if ts.running else None), ts.name
                    if not host:
                        error = ts.error or ("Tailscale is not running on this PC." if ts.installed
                                             else "Tailscale is not installed on this PC.")
            if self.phone_httpd is not None and (not on or self.phone_address != (host, port)):
                self._close_phone()
                self.phone_pairing.cancel()
            if on and host and self.phone_httpd is None:
                try:
                    httpd = _PhoneHTTPServer((host, port), _PhoneHandler)
                except OSError as e:
                    error = f"Could not open the phone page on {host}:{port}: {e.strerror or e}"
                else:
                    httpd.tls = self.phone_tls if name == self.phone_tls_name else None
                    httpd.app = self  # type: ignore[attr-defined]
                    threading.Thread(target=httpd.serve_forever, name="phone-http", daemon=True).start()
                    self.phone_httpd = httpd
                    log.info("phone page on http://%s:%s/", host, port)
            self.phone_error = error
            if on and self.phone_httpd is not None:
                self._phone_tls_soon(name, https)

    def check_synced_folders(self) -> list[int]:
        """Scan the Syncthing folders that changed since the last look (the first look only notes them)."""
        with self.db() as conn:
            roots = phone.synced_roots(conn)
        changed = []
        for r in roots:
            mark = phone.folder_mark(r["path"])
            if self._sync_marks.get(r["id"], mark) != mark:
                changed.append(r["id"])
            self._sync_marks[r["id"]] = mark
        self._sync_checked = time.time()
        if changed:
            log.info("new files in synced folders %s", changed)
            self.indexer.start(changed)
        return changed

    UPLOAD_SCAN_DELAY_S = 6.0
    _originals: bool | None = None

    def originals_shown(self) -> bool:
        """Settings → Library → "Show originals next to their edits" (read once, then kept)."""
        if self._originals is None:
            with self.db() as conn:
                self._originals = setting_bool(conn, "show_originals", BOOL_SETTINGS["show_originals"])
        return self._originals

    def index_uploads_soon(self, root_id: int) -> None:
        """Scan the upload folder's library folder a few seconds after the last upload of a batch."""
        with self._phone_lock:
            timer = getattr(self, "_upload_timer", None)
            if timer is not None:
                timer.cancel()
            self._upload_timer = threading.Timer(self.UPLOAD_SCAN_DELAY_S, lambda: self.indexer.start([root_id]))
            self._upload_timer.daemon = True
            self._upload_timer.start()

    def _phone_loop(self) -> None:
        while not self._closing.is_set():
            try:
                self.phone_refresh()
                if time.time() - self._sync_checked >= phone.SYNC_CHECK_S:
                    self.check_synced_folders()
            except Exception:  # noqa: BLE001 - try again next time
                log.exception("phone check failed")
            self._phone_wake.wait(30)
            self._phone_wake.clear()

    # -- helpers -------------------------------------------------------------
    def refresh_volumes_soon(self, force: bool = False) -> None:
        """Re-check which drives are connected, at most every 10 s, without blocking."""
        if not force and time.time() - self._volumes_checked < 10:
            return
        if not self._volumes_lock.acquire(blocking=False):
            return
        self._volumes_checked = time.time()

        def work():
            try:
                with self.db() as conn:
                    refresh_volumes(conn, self.resolver_factory())
            except Exception:  # noqa: BLE001
                log.exception("volume refresh failed")
            finally:
                self._volumes_lock.release()

        if force:
            work()
        else:
            threading.Thread(target=work, daemon=True).start()

    def primary_path(self, conn, cid: str) -> tuple[str | None, list[dict]]:
        return library.files_of(conn, cid)

    def _check_hardware(self) -> None:
        """Graphics card and Windows OCR language, for Settings (takes a second, so not on the first request)."""
        try:
            self.hardware["gpu"] = ai_runtime.gpu_available()
            self.hardware["gpu_name"] = ai_runtime.best_gpu_name()
            if ocr_stage.recognize is ocr_stage.windows_ocr:
                self.hardware["ocr"] = ocr_stage.language()
        except Exception:  # noqa: BLE001 - only shown in Settings
            log.exception("hardware check failed")
        finally:
            self.hardware["checked"] = True
        self._warm_search()

    def _warm_search(self) -> None:
        try:
            with self.db() as conn:
                self.search.warm_up(conn)
        except Exception:  # noqa: BLE001 - the first search then loads it
            log.exception("loading smart search failed")

    def _model_downloaded(self, spec: ai_models.ModelSpec) -> None:
        with self.db() as conn:
            with transaction(conn):
                set_setting(conn, "search_model", spec.id)
                set_setting(conn, SEARCH_PENDING, "")
            visual.requeue(conn)
        self.indexer.start()
        threading.Thread(target=self._warm_search, name="warm-search", daemon=True).start()

    def use_model(self, spec: ai_models.ModelSpec) -> str:
        """Switch smart search to this model; download it first if needed."""
        if ai_models.is_ready(self.data_dir, spec):
            self.downloader.cancel()      # another one still downloading would take over when it is done
            self._model_downloaded(spec)
            return "ready"
        with self.db() as conn, transaction(conn):
            set_setting(conn, SEARCH_PENDING, spec.id)
        self.downloader.start(spec)   # instead of a model that is still downloading
        return "downloading"

    def install_exiftool(self) -> None:
        if self.setup["installing"]:
            return
        self.setup.update(installing=True, message="Installing ExifTool... Windows may ask for permission.")

        def work():
            ok, detail = tools.install_exiftool_with_winget()
            self.setup.update(
                installing=False,
                message="ExifTool is installed." if ok else f"Could not install ExifTool automatically. {detail}",
            )
            if ok:
                self.indexer.start()

        threading.Thread(target=work, daemon=True).start()


DRAIN_LIMIT = 1024 * 1024          # an unread request body up to this size is read and dropped
JSON_LIMIT = 512 * 1024 * 1024     # the biggest JSON body (a backup of a large library)


class _Handler(BaseHTTPRequestHandler):
    timeout = 300      # a connection that sends nothing for 5 minutes is closed
    protocol_version = "HTTP/1.1"
    server_version = "ImageSorter"
    sys_version = ""   # the Server header names no Python version

    @property
    def app(self) -> AppServer:
        return self.server.app  # type: ignore[attr-defined]

    def log_message(self, fmt, *args):  # quiet: only debug logging
        log.debug("%s - %s", self.address_string(), fmt % args)

    def do_GET(self):
        self._dispatch("GET")

    def do_HEAD(self):
        self._dispatch("HEAD")

    def do_POST(self):
        self._dispatch("POST")

    def do_DELETE(self):
        self._dispatch("DELETE")

    # -- plumbing ----------------------------------------------------------------
    _body_read = False

    def handle_one_request(self) -> None:
        self._body_read = False
        self._body_cache = {}
        super().handle_one_request()
        # A body nobody read would be taken for the next request on this connection. A small one is
        # read and dropped; for a big or odd one the connection is closed instead.
        try:
            n = int(self.headers.get("Content-Length") or 0) if getattr(self, "headers", None) else 0
        except ValueError:
            n = -1
        if n and not self._body_read and not self.close_connection:
            if 0 < n <= DRAIN_LIMIT:
                self.rfile.read(n)
                self._body_read = True
            else:
                self.close_connection = True

    def _length(self) -> int:
        """The request's Content-Length; 0 when there is none."""
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError as e:
            raise ApiError(400, "bad Content-Length") from e
        if n < 0:
            self.close_connection = True
            raise ApiError(400, "bad Content-Length")
        return n

    def _dispatch(self, method: str) -> None:
        url = urlparse(self.path)
        self.query = {k: v[-1] for k, v in parse_qs(url.query).items()}
        if url.path.startswith("/api/") and "originals" not in self.query and self.app.originals_shown():
            self.query["originals"] = "1"     # Settings → Library: originals shown next to their edits
        try:
            path = url.path
            if self.app.server is not None:
                if not self._server_gate(method, path):
                    return
            else:
                host = (self.headers.get("Host") or "").lower()
                if host not in (f"127.0.0.1:{self.app.port}", f"localhost:{self.app.port}"):
                    raise ApiError(403, "forbidden host")
                if path == "/" or path.startswith("/ui/"):
                    return self._static(path, method)
                token = self.headers.get("X-Token") or self.query.get("t")
                if not token or not secrets.compare_digest(token, self.app.token):
                    raise ApiError(403, "missing or wrong token")
            for m, pattern, fn in ROUTES + (PHONE_ROUTES if self.app.server else []):
                if m == method or (m == "GET" and method == "HEAD"):
                    match = re.fullmatch(pattern, path)
                    if match:
                        return fn(self, *match.groups())
            raise ApiError(404, "not found")
        except ApiError as e:
            self._json({"error": str(e)}, e.status)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        except Exception as e:  # noqa: BLE001
            self._internal_error("request failed", method, url.path)   # not the query: it can hold the token

    def _internal_error(self, what: str, method: str, path: str) -> None:
        """An unexpected error: the details (error, stack trace, file paths) go to the log only. The PC,
        phone or browser gets a plain message with a short code that finds the entry in the log."""
        code = secrets.token_hex(3)
        log.exception("%s [%s]: %s %s", what, code, method, path)
        self._json({"error": f"Something went wrong. The details are in ImageSorter's log (code {code}).",
                    "code": code}, 500)

    login: dict | None = None

    def _server_gate(self, method: str, path: str) -> bool:
        """Server mode (a NAS): pages and the login are open; everything else needs a logged-in browser.
        Returns False when the request was answered here."""
        if path.startswith("/ui/") and path != "/ui/index.html":
            self._static(path, method)
            return False
        if path == "/login":
            self._static("/ui/login.html", method)
            return False
        if path == "/api/server" and method == "GET":
            server_info(self)
            return False
        if path == "/api/login" and method == "POST":
            server_login(self)
            return False
        auth = self.headers.get("Authorization") or ""
        if path in ("/api/claude/tool", "/api/claude/tools") and method == "POST" and auth.startswith("Bearer "):
            # Claude Desktop on a PC (mcp.py --nas): its key opens these two, nothing else.
            with self.app.db() as conn:
                who = claude.key_for(conn, auth[7:].strip())
            if who is None:
                raise ApiError(401, "This key is not known here (removed in Settings, Ask Claude?).")
            (api_claude_tool if path.endswith("/tool") else api_claude_tools)(self)
            return False
        with self.app.db() as conn:
            self.login = nas.login_for(conn, nas.cookie_key(self.headers.get("Cookie")))
        if path in ("/", "/m", "/m/"):
            if self.login is None:
                self.send_response(303)
                self.send_header("Location", "/login" + ("?next=/m" if path != "/" else ""))
                self.send_header("Content-Length", "0")
                self.end_headers()
            else:
                self._static("/ui/m.html" if path != "/" else "/", method)
            return False
        if self.login is None:
            raise ApiError(401, "Please log in.")
        return True

    def raw_body(self, limit: int) -> bytes:
        """A file sent as the request's body (not JSON)."""
        n = self._length()
        if n > limit:
            self.close_connection = True
            raise ApiError(413, f"The file is too big (over {limit // (1024 * 1024)} MB).")
        self._body_read = True
        data = bytearray()
        while len(data) < n:
            chunk = self.rfile.read(min(4 * 1024 * 1024, n - len(data)))
            if not chunk:
                break
            data += chunk
        return bytes(data)

    def body(self) -> dict:
        if self._body_read:
            return getattr(self, "_body_cache", {})
        n = self._length()
        if not n:
            return {}
        if n > JSON_LIMIT:
            self.close_connection = True
            raise ApiError(413, "The request is too big.")
        ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if self.app.server is not None and ctype != "application/json":
            # On a NAS the login is a cookie: a plain form from another page on the same host must not
            # pass for a JSON request (a JSON content type makes the browser ask first).
            raise ApiError(415, "expected application/json")
        self._body_read = True
        try:
            data = json.loads(self.rfile.read(n).decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as e:
            raise ApiError(400, "invalid JSON") from e
        if not isinstance(data, dict):
            raise ApiError(400, "expected a JSON object")
        self._body_cache = data
        return data

    def _json(self, data, status: int = 200) -> None:
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(raw)

    def _bytes(self, raw: bytes, ctype: str, cache: str = "no-cache") -> None:
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", cache)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(raw)

    def _static(self, path: str, method: str) -> None:
        if method not in ("GET", "HEAD"):
            raise ApiError(405, "method not allowed")
        rel = "index.html" if path == "/" else path[len("/ui/"):]
        target = (UI_DIR / rel).resolve()
        if UI_DIR.resolve() not in target.parents or not target.is_file():
            raise ApiError(404, "not found")
        ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype.endswith(("javascript", "json", "svg+xml")):
            ctype += "; charset=utf-8"
        data = target.read_bytes()
        if rel in ("index.html", "m.html", "login.html"):
            # The theme and the language, so the page is drawn in them from the start (i18n.js).
            with self.app.db() as conn:
                theme, lang = _choice(conn, "theme"), _choice(conn, "language")
            nas = " data-server" if self.app.server is not None else ""      # the texts say NAS, not PC (i18n.js)
            data = data.replace(b'<html lang="en">', f'<html lang="en" data-theme-pref="{theme}" data-lang-pref="{lang}"{nas}>'.encode(), 1)
        self._bytes(data, ctype)

    def _file(self, path: str, ctype: str, cache: str = "private, max-age=3600", download: str | None = None) -> None:
        """Send a file, honouring Range requests so videos can seek. download: save it under this name."""
        try:
            f = open(long_path(path), "rb")
        except OSError as e:
            raise ApiError(404, f"cannot open file: {e.strerror or e}") from e
        with f:
            size = os.fstat(f.fileno()).st_size
            start, end, status = 0, size - 1, 200
            rng = self.headers.get("Range")
            m = re.fullmatch(r"bytes=(\d*)-(\d*)", rng.strip()) if rng else None
            if m and size:
                if m[1]:
                    start = int(m[1])
                    end = min(int(m[2]), size - 1) if m[2] else size - 1
                elif m[2]:
                    start = max(size - int(m[2]), 0)
                if start > end or start >= size:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                status = 206
            length = end - start + 1 if size else 0
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(length))
            self.send_header("Cache-Control", cache)
            if not ctype.startswith(("image/webp", "text/", "application/javascript", "application/json")):
                # A library file: never let the browser run it as a page in the app's own origin.
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Content-Security-Policy", "sandbox")
            if download:
                self.send_header("Content-Disposition", "attachment; filename*=UTF-8''" + quote(download))
            if status == 206:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.end_headers()
            if self.command == "HEAD":
                return
            f.seek(start)
            left = length
            while left > 0:
                chunk = f.read(min(1024 * 1024, left))
                if not chunk:
                    break
                self.wfile.write(chunk)
                left -= len(chunk)


class _PhoneHTTPServer(ThreadingHTTPServer):
    """The phone listener: plain HTTP and, once Tailscale gave a certificate, HTTPS on the same port.
    The first byte tells them apart (a TLS handshake starts with 0x16)."""

    daemon_threads = True
    tls: ssl.SSLContext | None = None

    def finish_request(self, request, client_address) -> None:
        ctx = self.tls
        if ctx is not None:
            try:
                request.settimeout(15)
                if request.recv(1, socket.MSG_PEEK) == b"\x16":
                    request = ctx.wrap_socket(request, server_side=True)
                request.settimeout(None)
            except (OSError, ssl.SSLError):
                return
        try:
            self.RequestHandlerClass(request, client_address, self)
        finally:
            if isinstance(request, ssl.SSLSocket):
                try:
                    request.close()
                except OSError:
                    pass


class _PhoneHandler(_Handler):
    """The phone page: any host name (Tailscale's IP or MagicDNS name), a paired phone's key
    instead of the window's token, and only the read-only routes in PHONE_ROUTES."""

    device: dict | None = None

    def _dispatch(self, method: str) -> None:
        url = urlparse(self.path)
        self.query = {k: v[-1] for k, v in parse_qs(url.query).items()}
        if url.path.startswith("/api/") and "originals" not in self.query and self.app.originals_shown():
            self.query["originals"] = "1"     # Settings → Library: originals shown next to their edits
        try:
            path = url.path
            if path == "/" or path.startswith("/ui/"):
                return self._static("/ui/m.html" if path == "/" else path, method)
            if method == "POST" and path == "/api/phone/pair":
                return phone_pair(self)
            key = self.headers.get("X-Token") or self.query.get("t")
            with self.app.db() as conn:
                self.device = phone.device_for(conn, key)
            if self.device is None:
                raise ApiError(401, "This phone is not paired with ImageSorter (or was removed).")
            for m, pattern, fn in PHONE_ROUTES:
                if m == method or (m == "GET" and method == "HEAD"):
                    match = re.fullmatch(pattern, path)
                    if match:
                        return fn(self, *match.groups())
            raise ApiError(404, "not found")
        except ApiError as e:
            self._json({"error": str(e)}, e.status)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        except Exception as e:  # noqa: BLE001
            self._internal_error("phone request failed", method, url.path)


# -- API endpoints ------------------------------------------------------------

def api_state(h: _Handler) -> None:
    app = h.app
    app.refresh_volumes_soon()
    with app.db() as conn:
        lib = conn.execute(
            f"SELECT SUM({'1' if app.originals_shown() else library.NOT_STACKED}) AS n, SUM(kind='photo') AS photos, SUM(kind='video') AS videos FROM media m"
            " WHERE EXISTS (SELECT 1 FROM files f WHERE f.content_id=m.content_id AND f.status='present')"
        ).fetchone()
        roots = conn.execute("SELECT COUNT(*) FROM roots").fetchone()[0]
        exiftool = tools.find_exiftool(get_setting(conn, "exiftool"))
        ffmpeg = tools.find_ffmpeg(get_setting(conn, "ffmpeg"))
        search = _search_state(app, conn)
        people_state = _people_state(app, conn)
        audio_state = _audio_state(app, conn)
        understand_state = _understand_state(app, conn)
        placed = conn.execute(f"SELECT COUNT(*) FROM media_place mp WHERE {places.PRESENT_PLACE}").fetchone()[0]
        dismissed = get_setting(conn, "update_dismissed")
    info = app.update_info
    h._json({
        "update": {"latest": info["latest"] if info and info["latest"] != dismissed else None,
                   "can_install": app.can_update_here(info), "install": app.updater.snapshot()},
        "move": app.mover.snapshot(),
        "copy": app.copier.snapshot(),
        "clips": _clips_state(app),
        "sort": app.sorter.snapshot(),
        "xmp": app.xmp.snapshot(),
        "search": search,
        "people": people_state,
        "audio": audio_state,
        "understand": understand_state,
        "downloads": _downloads_state(app),
        "places": {"items": placed},
        "version": __version__,
        "indexer": app.indexer.snapshot(),
        "setup": {
            "exiftool": exiftool, "ffmpeg": ffmpeg, "winget": tools.winget_available(),
            "installing": app.setup["installing"], "message": app.setup["message"],
            "windows": IS_WINDOWS,
        },
        "can_trash": app.server is None and trash.available(),
        "library": {"media": lib["n"] or 0, "photos": lib["photos"] or 0, "videos": lib["videos"] or 0, "roots": roots},
        "server": {"folders": [str(f) for f in app.server.folders], "login": h.login,
                   "password_from_env": bool(app.server.password)} if app.server else None,
    })


def _downloads_state(app: AppServer) -> dict:
    """The model downloads that run now or belong to the same go, as one: for the progress banner."""
    parts, running = [], False
    done = total = 0
    rate = None
    for key, d in app.downloaders.items():
        s = d.snapshot()
        if not s["started"] or s["started"] < app.download_queue.since and not s["error"]:
            continue
        if s["running"]:
            status = "waiting" if s["waiting"] else "now"
            running, rate = True, rate or s["rate"]
        elif s["error"]:
            status = "error"
        elif s["done"] >= s["total"]:
            status = "ready"
        else:
            continue   # cancelled
        parts.append({"key": key, "status": status, "done": s["done"], "total": s["total"], "error": s["error"]})
        if status != "error":
            done, total = done + s["done"], total + s["total"]
    speed = ai_models.last_speed(app.data_dir)
    rate = rate or speed
    return {"running": running, "done": done, "total": total, "parts": parts,
            "speed_bps": speed, "eta_s": round((total - done) / rate) if running and rate else None}


def _search_state(app: AppServer, conn) -> dict:
    spec = visual.active_model(conn)
    hw = app.hardware
    done = conn.execute("SELECT COUNT(*) FROM stage_state WHERE stage='visual' AND status='done'").fetchone()[0]
    queued = conn.execute("SELECT COUNT(*) FROM stage_state WHERE stage='visual'").fetchone()[0]
    text_done = conn.execute("SELECT COUNT(*) FROM stage_state WHERE stage='text' AND status='done'").fetchone()[0]
    return {
        "model": spec.id,
        "ready": ai_models.is_ready(app.data_dir, spec),
        "models": [
            {"id": m.id, "title": m.title, "blurb": m.blurb, "bytes": m.download_bytes, "gpu_only": m.gpu_only,
             "ready": ai_models.is_ready(app.data_dir, m)}
            for m in ai_models.MODELS.values()
        ],
        "items_done": done, "items_total": queued, "text_done": text_done,
        "download": app.downloader.snapshot(),
        "hardware_checked": hw["checked"], "gpu": hw["gpu"], "gpu_name": hw["gpu_name"],
        "use_gpu": setting_bool(conn, "search_gpu", True),
        "ocr_language": hw["ocr"], "ocr_supported": IS_WINDOWS,
        "offer_dismissed": setting_bool(conn, "search_offer_dismissed", False),
    }


def api_roots(h: _Handler) -> None:
    h.app.refresh_volumes_soon(force=True)
    with h.app.db() as conn:
        rows = conn.execute(
            "SELECT r.root_id, r.rel_path, r.added_as, r.last_scan_at, v.* FROM roots r"
            " JOIN volumes v USING (volume_id) ORDER BY r.root_id"
        ).fetchall()
        out = []
        for r in rows:
            prefix = rel_key(r["rel_path"])
            n = conn.execute(
                "SELECT COUNT(*) FROM files WHERE volume_id=? AND status='present'"
                " AND (?='' OR rel_key=? OR substr(rel_key,1,length(?)+1)=?||'/')",
                (r["volume_id"], prefix, prefix, prefix, prefix),
            ).fetchone()[0]
            current = join_rel(r["last_mount"], r["rel_path"]) if r["last_mount"] else r["added_as"]
            out.append({
                "id": r["root_id"], "path": current, "added_as": r["added_as"], "drive": describe(r),
                "online": bool(r["is_online"]), "files": n, "last_scan": r["last_scan_at"],
            })
    h._json({"roots": out})


def api_add_root(h: _Handler) -> None:
    path = str(h.body().get("path") or "").strip().strip('"')
    if not path:
        raise ApiError(400, "No folder given.")
    if not os.path.isdir(long_path(path)):
        raise ApiError(400, f"This folder does not exist: {path}")
    if h.app.server is not None and not h.app.server.allowed(path):
        raise ApiError(403, "Only folders shared with ImageSorter can be added: "
                       + ", ".join(str(f) for f in h.app.server.folders))
    with h.app.db() as conn:
        root_id, created = add_root(conn, h.app.resolver_factory(), path)
    h.app.indexer.start()
    h._json({"id": root_id, "created": created})


def api_remove_root(h: _Handler, root_id: str) -> None:
    with h.app.db() as conn:
        try:
            removed = remove_root(conn, int(root_id))
        except KeyError as e:
            raise ApiError(404, "No such folder.") from e
    h._json({"removed_files": removed})


def api_index_start(h: _Handler) -> None:
    if h.app.mover.busy:
        raise ApiError(409, "The index is being moved. Indexing starts again after the restart.")
    h.app.indexer.start()
    h._json({"ok": True})


def api_index_stop(h: _Handler) -> None:
    h.app.indexer.stop()
    h._json({"ok": True})


def api_media(h: _Handler) -> None:
    q = h.query
    offset = max(int(q.get("offset", 0) or 0), 0)
    limit = min(max(int(q.get("limit", 200) or 200), 1), 1000)
    text = (q.get("q") or "").strip()
    similar = q.get("similar")
    with h.app.db() as conn:
        smart = h.app.search.ready(conn)
        if similar or (text and h.app.search.ranks(conn)):
            return _ranked(h, conn, text, similar, offset, limit, smart)
        filters, terms, names = q, library.terms_of(text), []
        if text:
            found = split_names(conn, text)
            if found:
                filters = {**q, **found.filters()}
                terms = library.terms_of(found.rest) if found.rest else []
                names = found.labels()
        where, args = library.filter_sql(filters, terms)
        total = conn.execute(f"SELECT COUNT(*) FROM media m WHERE {where}", args).fetchone()[0]
        rows = conn.execute(
            f"SELECT {library.TILE_COLUMNS} FROM media m WHERE {where}"
            f" ORDER BY {library.NEWEST_FIRST}, m.content_id LIMIT ? OFFSET ?",
            [*args, limit, offset],
        ).fetchall()
    h._json({"total": total, "offset": offset, "items": [library.tile(r) for r in rows],
             "mode": "timeline", "smart": smart, "names": names})


def _ranked(h: _Handler, conn, text: str, similar: str | None, offset: int, limit: int, smart: bool) -> None:
    q = h.query
    if similar:
        if not re.fullmatch(r"[0-9a-f]{32}", similar):
            raise ApiError(400, "bad id")
        at = _seconds(q.get("at")) if q.get("at") not in (None, "") else None
        hits, weak = h.app.search.find(conn, like=("c1:" + similar, at), filters=q)
    else:
        hits, weak = h.app.search.find(conn, text, filters=q)
    page = hits[offset:offset + limit]
    tiles = library.tiles_for(conn, [x.content_id for x in page])
    items = [
        {**tiles[x.content_id], "score": round(x.score, 4), "at": x.at, "why": x.why,
         **({"said": x.said} if x.said else {}), **({"seen": x.seen} if x.seen else {})}
        for x in page if x.content_id in tiles
    ]
    names = h.app.search.understand(conn, text) if text and not similar else []
    h._json({"total": len(hits), "offset": offset, "items": items, "mode": "ranked", "weak": weak, "smart": smart,
             "names": names})


def api_facets(h: _Handler) -> None:
    base = library.PRESENT
    with h.app.db() as conn:
        sources = conn.execute(
            f"SELECT COALESCE(source_app,'unknown') AS s, COUNT(*) AS n FROM media m WHERE {base} GROUP BY s ORDER BY n DESC"
        ).fetchall()
        years = conn.execute(
            f"SELECT CASE WHEN {library.UNDATED} THEN 'unknown' ELSE substr(taken_sort,1,4) END AS y, COUNT(*) AS n"
            f" FROM media m WHERE {base}"
            " GROUP BY y ORDER BY y='unknown', y DESC"
        ).fetchall()
        made = conn.execute(
            f"SELECT o.origin, COUNT(*) AS n FROM media_kind o JOIN media m USING (content_id) WHERE {base}"
            " AND o.origin IS NOT NULL GROUP BY o.origin"
        ).fetchall()
        tags = conn.execute(
            f"SELECT t.tag, COUNT(*) AS n FROM media_tags t JOIN media m USING (content_id) WHERE {base}"
            " GROUP BY t.tag HAVING n >= 2 ORDER BY n DESC, t.tag LIMIT 40"
        ).fetchall()
    h._json({
        "sources": [{"key": r["s"], "count": r["n"]} for r in sources],
        "years": [{"key": r["y"], "count": r["n"]} for r in years],
        "tags": [{"key": r["tag"], "count": r["n"]} for r in tags],
        "made": {r["origin"]: r["n"] for r in made},
    })


DATE_KEYS = ("year", "from", "to", "md", "q")


def api_dates(h: _Handler) -> None:
    """Counts by date for the calendar and the date rail, with the other filters applied.

    Always: months (newest first) and the undated count. month=YYYY-MM adds its days with a
    photo to show (per=N: up to 12 pictures of each day); year=YYYY adds the count of each day
    (covers=1: and a photo of each day); around=YYYY-MM-DD gives the days
    before and after it that have pictures, and the same day in other years."""
    q = h.query
    where, args = library.filter_sql({k: v for k, v in q.items() if k not in DATE_KEYS})
    day = "substr(m.taken_sort, 1, 10)"
    out: dict = {}
    with h.app.db() as conn:
        out["months"] = [[r[0], r[1], r[2]] for r in conn.execute(
            f"SELECT substr(m.taken_sort, 1, 7) AS mo, COUNT(*), SUM(m.kind='video') FROM media m"
            f" WHERE {where} AND {library.DATED} GROUP BY mo ORDER BY mo DESC", args)]
        out["undated"] = conn.execute(f"SELECT COUNT(*) FROM media m WHERE {where} AND {library.UNDATED}", args).fetchone()[0]
        month = q.get("month") or ""
        if re.fullmatch(r"\d{4}-\d{2}", month):
            per = min(max(int(q["per"]) if (q.get("per") or "").isdigit() else 1, 1), 12)
            out["days"] = _day_covers(conn, where, args, month, per)
        year = q.get("year") or ""
        if re.fullmatch(r"\d{4}", year):
            out["year_days"] = {r[0]: r[1] for r in conn.execute(
                f"SELECT {day} AS d, COUNT(*) FROM media m WHERE {where} AND {library.DATED}"
                f" AND m.taken_sort >= ? AND m.taken_sort < ? GROUP BY d", [*args, year, year + "\uffff"])}
            if q.get("covers") == "1":
                out["year_covers"] = {d: v["cover"] for d, v in _day_covers(conn, where, args, year, 1).items()}
        around = q.get("around") or ""
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", around):
            prev = conn.execute(f"SELECT MAX({day}) FROM media m WHERE {where} AND {library.DATED} AND m.taken_sort < ?",
                                [*args, around]).fetchone()[0]
            nxt = conn.execute(f"SELECT MIN({day}) FROM media m WHERE {where} AND {library.DATED} AND m.taken_sort >= ?",
                               [*args, around + "\uffff"]).fetchone()[0]
            out["prev"], out["next"] = prev, nxt
            out["other_years"] = [{"year": r[0], "n": r[1], "videos": r[2]} for r in conn.execute(
                f"SELECT substr(m.taken_sort, 1, 4) AS y, COUNT(*), SUM(m.kind='video') FROM media m WHERE {where}"
                f" AND {library.DATED} AND substr(m.taken_sort, 6, 5)=? AND y<>? GROUP BY y ORDER BY y DESC",
                [*args, around[5:], around[:4]])]
    h._json(out)


def _day_covers(conn, where: str, args: list, prefix: str, per: int) -> dict:
    """Each day with pictures in a month or year (prefix YYYY-MM or YYYY): how many, how many videos,
    a cover (the first photo, else the first video) and, with per > 1, up to per pictures spread over
    the day from morning to evening (photos before videos), for the fullscreen calendar."""
    days: dict[str, list] = {}
    for r in conn.execute(
            f"SELECT substr(m.taken_sort, 1, 10) AS d, m.content_id, m.kind FROM media m WHERE {where}"
            f" AND {library.DATED} AND m.taken_sort >= ? AND m.taken_sort < ? ORDER BY m.taken_sort, m.content_id",
            [*args, prefix, prefix + "\uffff"]):
        days.setdefault(r[0], []).append((r[1].split(":", 1)[1], r[2]))
    out = {}
    for d, rows in days.items():
        photos = [i for i, k in rows if k != "video"]
        videos = [i for i, k in rows if k == "video"]
        pool = photos + videos
        e = {"n": len(rows), "videos": len(videos), "cover": pool[0]}
        if per > 1:
            if len(pool) <= per:
                e["covers"] = pool
            else:
                src = photos if len(photos) >= per else pool
                e["covers"] = [src[round(i * (len(src) - 1) / (per - 1))] for i in range(per)]
        out[d] = e
    return out


def _media_row(conn, hexid: str):
    row = conn.execute("SELECT * FROM media WHERE content_id=?", ("c1:" + hexid,)).fetchone()
    if row is None:
        raise ApiError(404, "Not in the library.")
    return row


def api_media_detail(h: _Handler, hexid: str) -> None:
    with h.app.db() as conn:
        m = _media_row(conn, hexid)
        primary, files = h.app.primary_path(conn, m["content_id"])
        thumb = thumb_path(h.app.data_dir, m["content_id"]).is_file()
        text = library.picture_text(conn, m["content_id"])
        faces = people.faces_in(conn, m["content_id"])
        place = places.place_of(conn, m["content_id"])
        said = speech_stage.lines_of(conn, m["content_id"]) if m["kind"] == "video" else []
        heard = conn.execute("SELECT has_audio, speech_s, lang FROM media_audio WHERE content_id=?",
                             (m["content_id"],)).fetchone()
        understood = understand_stage.of(conn, m["content_id"])
        date_guess = dates.guess_of(conn, m["content_id"]) if m["time_source"] == "nearby" else None
        time_fix = clock.fix_of(conn, m["content_id"])
        favorite = albums.is_favorite(conn, m["content_id"])
        made = conn.execute("SELECT origin, why, host, how FROM media_kind WHERE content_id=?", (m["content_id"],)).fetchone()
        in_albums = albums.albums_of(conn, m["content_id"])
        stack = edits.versions(conn, m["content_id"])
        best = quality.info(conn, m["content_id"]) if m["kind"] == "photo" else None
    if primary is None:
        preview = {"type": "offline"}
    elif m["kind"] == "video":
        preview = {"type": "video", "url": f"/file/{hexid}"}
    elif os.path.splitext(primary)[1].lower() in BROWSER_IMAGE_EXTS:
        preview = {"type": "image", "url": f"/file/{hexid}"}
    else:
        preview = {"type": "image", "url": f"/preview/{hexid}"}
    gps = {"lat": m["gps_lat"], "lon": m["gps_lon"], "alt": m["gps_alt"]} if m["gps_lat"] is not None else None
    h._json({
        "id": hexid, "kind": m["kind"], "size": m["size"],
        "taken_local": m["taken_local"], "tz_offset_min": m["tz_offset_min"], "taken_utc": m["taken_utc"],
        "time_source": m["time_source"], "date_guess": date_guess, "time_fix": time_fix, "gps": gps, "make": m["make"], "model": m["model"],
        "width": m["width"], "height": m["height"], "duration": m["duration_s"], "mime": m["mime"],
        "source": m["source_app"], "files": files, "preview": preview, "thumb": thumb, "text": text,
        "faces": faces, "place": place, "favorite": favorite, "albums": in_albums, "versions": stack,
        "quality": best,
        # A JPEG copy for Download / Share on the phone, when the file itself may not open there.
        "jpeg_copy": bool(primary and m["kind"] == "photo" and os.path.splitext(primary)[1].lower() not in BROWSER_IMAGE_EXTS),
        "made": dict(made) if made and (made["origin"] or made["how"] == "hand") else None,
        "speech": said,
        "understood": understood,
        "audio": {"has_audio": bool(heard["has_audio"]), "speech_s": heard["speech_s"], "lang": heard["lang"]}
        if heard else None,
    })


def _open_with_system(path: str) -> None:
    if IS_WINDOWS:
        os.startfile(path)  # type: ignore[attr-defined]  # noqa: S606
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])


def api_media_action(h: _Handler, hexid: str, action: str) -> None:
    with h.app.db() as conn:
        m = _media_row(conn, hexid)
        primary, files = h.app.primary_path(conn, m["content_id"])
    wanted = h.body().get("path")
    if wanted:      # one copy of several (Clean up → Copies): only a path the index has for this item
        match = [f["path"] for f in files if f["path"] == wanted and f["online"]]
        if not match:
            raise ApiError(409, "That copy is not connected or no longer there.")
        primary = match[0]
    if action == "map":
        if m["gps_lat"] is None:
            raise ApiError(400, "No location for this file.")
        lat, lon = m["gps_lat"], m["gps_lon"]
        url = f"https://www.openstreetmap.org/?mlat={lat}&mlon={lon}#map=15/{lat}/{lon}"
        if h.app.server is None:
            webbrowser.open(url)
        return h._json({"ok": True, "url": url})       # on a NAS the browser opens it
    if h.app.server is not None:
        raise ApiError(400, "Files on the NAS cannot be opened from here: download them instead.")
    if primary is None:
        raise ApiError(409, "The drive with this file is not connected.")
    if action == "open":
        _open_with_system(primary)
    elif IS_WINDOWS:
        subprocess.Popen(["explorer", f"/select,{primary}"])
    else:
        _open_with_system(os.path.dirname(primary))
    h._json({"ok": True})


def serve_thumb(h: _Handler, hexid: str) -> None:
    path = thumb_path(h.app.data_dir, "c1:" + hexid)
    if not path.is_file():
        raise ApiError(404, "no preview yet")
    h._file(str(path), "image/webp", cache="private, max-age=86400")


def serve_file(h: _Handler, hexid: str) -> None:
    with h.app.db() as conn:
        m = _media_row(conn, hexid)
        primary, _ = h.app.primary_path(conn, m["content_id"])
    if primary is None:
        raise ApiError(409, "drive not connected")
    ext = os.path.splitext(primary)[1].lower()
    ctype = VIDEO_MIME.get(ext) or m["mime"] or mimetypes.guess_type(primary)[0] or "application/octet-stream"
    if not ctype.startswith(("image/", "video/", "audio/")) or "svg" in ctype or "xml" in ctype:
        ctype = "application/octet-stream"     # the type ExifTool read from the content, not something to render
    h._file(primary, ctype, download=os.path.basename(primary) if h.query.get("download") else None)


def serve_preview(h: _Handler, hexid: str) -> None:
    dest = h.app.data_dir / "previews" / hexid[:2] / f"{hexid}.webp"
    if not dest.is_file():
        with h.app.db() as conn:
            m = _media_row(conn, hexid)
            primary, _ = h.app.primary_path(conn, m["content_id"])
            exiftool = tools.find_exiftool(get_setting(conn, "exiftool"))
        if primary is None or m["kind"] != "photo":
            raise ApiError(404, "no preview")
        save_webp(open_photo(primary, PREVIEW_PX, exiftool), dest, PREVIEW_PX, quality=85)
    h._file(str(dest), "image/webp", cache="private, max-age=86400")


JPEG_COPY_KEEP_S = 24 * 3600


def serve_jpeg(h: _Handler, hexid: str) -> None:
    """A full-size JPEG copy of a photo the phone cannot open as it is (HEIC, RAW, TIFF): Download and Share
    on the phone page. Kept a day in <data>/jpeg, so a download and a share of the same one make it once."""
    folder = h.app.data_dir / "jpeg"
    dest = folder / f"{hexid}.jpg"
    with h.app.db() as conn:
        m = _media_row(conn, hexid)
        primary, _ = h.app.primary_path(conn, m["content_id"])
        exiftool = tools.find_exiftool(get_setting(conn, "exiftool"))
    if primary is None:
        raise ApiError(409, "drive not connected")
    if m["kind"] != "photo":
        raise ApiError(404, "only photos have a JPEG copy")
    if not dest.is_file():
        folder.mkdir(parents=True, exist_ok=True)
        now = time.time()
        for old in folder.glob("*.jpg"):      # tidy up the copies of other days
            try:
                if now - old.stat().st_mtime > JPEG_COPY_KEEP_S:
                    old.unlink()
            except OSError:
                pass
        img = open_photo(primary, 100_000, exiftool)
        if img.mode == "RGBA":
            img = img.convert("RGB")
        exif = img.getexif()
        exif.pop(0x0112, None)               # already turned upright
        tmp = dest.with_name(f"{hexid}.{secrets.token_hex(4)}.tmp")
        img.save(tmp, "JPEG", quality=92, exif=exif.tobytes())
        os.replace(tmp, dest)
    name = os.path.splitext(os.path.basename(primary))[0] + ".jpg"
    h._file(str(dest), "image/jpeg", cache="private, max-age=3600", download=name if h.query.get("download") else None)


def _seconds(value: str) -> float:
    try:
        t = float(value)
    except ValueError as e:
        raise ApiError(400, "bad time") from e
    if not math.isfinite(t):
        raise ApiError(400, "bad time")
    return max(0.0, t)


def serve_frame(h: _Handler, hexid: str) -> None:
    """A video frame at ?at= seconds (the matching moment of a search), cached."""
    t = round(_seconds(h.query.get("at", "0")), 1)
    dest = h.app.data_dir / "frames" / hexid[:2] / f"{hexid}_{int(t * 10)}.webp"
    if not dest.is_file():
        with h.app.db() as conn:
            m = _media_row(conn, hexid)
            primary, _ = h.app.primary_path(conn, m["content_id"])
            ffmpeg = tools.find_ffmpeg(get_setting(conn, "ffmpeg"))
        if primary is None and m["kind"] == "video":    # drive unplugged: a frame kept on this PC, if any
            found = frames_stage.nearest(h.app.data_dir, m["content_id"], t)
            if found is not None:
                return h._file(str(found[1]), "image/webp", cache="private, max-age=600")
        if primary is None or m["kind"] != "video":
            return serve_thumb(h, hexid)
        save_webp(video_frame(primary, ffmpeg, m["duration_s"], 800, at=t), dest, 400)
    h._file(str(dest), "image/webp", cache="private, max-age=86400")


def _spec(model_id: str | None) -> ai_models.ModelSpec:
    spec = ai_models.MODELS.get(model_id or "")
    if spec is None:
        raise ApiError(400, "Unknown model.")
    return spec


def api_search_model(h: _Handler) -> None:
    """Turn on smart search with this model (downloads it if needed)."""
    body = h.body()
    with h.app.db() as conn:
        spec = _spec(body.get("model") or visual.active_model(conn).id)
    h._json({"status": h.app.use_model(spec)})


def api_search_cancel(h: _Handler) -> None:
    _stop_download(h.app, "search")
    h._json({"ok": True})


def api_search_remove(h: _Handler, model_id: str) -> None:
    spec = _spec(model_id)
    if h.app.downloader.is_running() and h.app.downloader.snapshot()["model"] == spec.id:
        raise ApiError(409, "This model is downloading. Cancel the download first.")
    ai_runtime.release_all()
    ai_models.remove(h.app.data_dir, spec)
    h._json({"ok": True})


def api_search_dismiss(h: _Handler) -> None:
    with h.app.db() as conn, transaction(conn):
        set_setting(conn, "search_offer_dismissed", "yes")
    h._json({"ok": True})


def api_settings(h: _Handler) -> None:
    with h.app.db() as conn:
        values = {k: setting_bool(conn, k, default) for k, default in BOOL_SETTINGS.items()}
        values["exiftool"] = get_setting(conn, "exiftool") or ""
        values["map_tiles"] = get_setting(conn, "map_tiles") or ""
        values["model_mirror"] = get_setting(conn, "model_mirror") or ""
        for k, allowed in CHOICE_SETTINGS.items():
            values[k] = _choice(conn, k)
    values["start_with_windows"] = autostart.is_on()
    values["start_with_windows_available"] = autostart.available()
    values["data_dir"] = str(h.app.data_dir)
    h._json(values)


def _choice(conn, key: str) -> str:
    value = get_setting(conn, key)
    return value if value in CHOICE_SETTINGS[key] else CHOICE_SETTINGS[key][0]


def api_set_setting(h: _Handler) -> None:
    body = h.body()
    key, value = body.get("key"), body.get("value")
    if key == "start_with_windows":
        try:
            autostart.set_on(bool(value))
        except OSError as e:
            raise ApiError(400, str(e)) from e
        app = h.app
        if value and app.tray_start:
            app.tray_start()           # the tray icon from now on: closing the window keeps ImageSorter running
        elif not value and app.tray_stop:
            app.tray_stop()
        h._json({"ok": True})
        return
    with h.app.db() as conn:
        if key in BOOL_SETTINGS:
            stored = "yes" if value else "no"
        elif key in CHOICE_SETTINGS:
            if value not in CHOICE_SETTINGS[key]:
                raise ApiError(400, "Unknown choice.")
            stored = value
        elif key == "exiftool":
            stored = str(value or "").strip().strip('"')
            if stored and not os.path.isfile(stored):
                raise ApiError(400, "That file does not exist.")
        elif key == "model_mirror":
            try:
                stored = ai_models.check_mirror(str(value or ""))
            except ValueError as e:
                raise ApiError(400, str(e)) from e
        elif key == "map_tiles":
            stored = str(value or "").strip()
            if stored and not (re.match(r"https?://[^\s\"'<>]+$", stored) and all(part in stored for part in ("{z}", "{x}", "{y}"))):
                raise ApiError(400, "A map address starts with https:// and has {z}, {x} and {y} in it.")
        else:
            raise ApiError(400, "Unknown setting.")
        with transaction(conn):
            set_setting(conn, key, stored)
    if key == "show_originals":
        h.app._originals = None
    if key == "model_mirror":
        ai_models.set_mirror(stored)
    if key == "search_gpu":
        ai_runtime.reset_gpu_health()
        ai_runtime.release_all()  # the next picture batch loads the model on the chosen device
    h._json({"ok": True})


def api_models_status(h: _Handler) -> None:
    """Settings → Downloads: every model, whether it is here and works, and where it comes from."""
    app = h.app
    out = []
    for spec in ai_models.all_specs().values():
        out.append({"id": spec.id, "title": spec.title, "bytes": spec.download_bytes,
                    "ready": ai_models.is_ready(app.data_dir, spec), "broken": ai_models.broken(spec.id)})
    h._json({"models": out, "mirror": ai_models._mirror or "", "backup": ai_models.MIRROR_RELEASE,
             "compute": ai_runtime.compute_status()})


def api_models_import(h: _Handler) -> None:
    """Add model files the user downloaded by hand: every model whose files are in the folder.
    Only files with exactly the expected size and SHA-256 are taken."""
    body = h.body()
    folder = str(body.get("folder") or "").strip().strip('"')
    if not folder or not os.path.isdir(folder):
        raise ApiError(400, "That folder does not exist.")
    want = body.get("model")
    specs = ai_models.all_specs()
    if want and want not in specs:
        raise ApiError(400, "Unknown model.")
    results = []
    for spec in ([specs[want]] if want else specs.values()):
        try:
            r = ai_models.import_folder(h.app.data_dir, spec, Path(folder))
        except OSError as e:
            raise ApiError(400, str(e)) from e
        if want or r["added"]:
            results.append({**r, "title": spec.title})
    if any(r["ready"] for r in results):
        h.app.indexer.start()       # the steps that waited for these models
    h._json({"results": results})


def api_update_check(h: _Handler) -> None:
    """Runs when the user clicks "Check for updates"."""
    try:
        info = h.app.check_update_now()
    except updates.UpdateError as e:
        raise ApiError(502, str(e)) from e
    h._json({**info, "can_install": h.app.can_update_here(info), "install": h.app.updater.snapshot()})


def api_update_install(h: _Handler) -> None:
    """Update now: download the new setup, check it, close ImageSorter and run the setup."""
    app = h.app
    try:
        info = app.check_update_now()
    except updates.UpdateError as e:
        raise ApiError(502, str(e)) from e
    if not info.get("newer"):
        raise ApiError(400, "You already have the newest version.")
    if not app.can_update_here(info):
        raise ApiError(400, "This copy of ImageSorter cannot update itself. Download the setup from the release page.")

    def ready(path: Path) -> None:
        app.updater.launch(path)
        time.sleep(0.5)
        app.quit_app()

    app.updater.start(info["setup"], ready)
    h._json({"ok": True, "install": app.updater.snapshot()})


def api_update_dismiss(h: _Handler) -> None:
    with h.app.db() as conn, transaction(conn):
        set_setting(conn, "update_dismissed", str(h.body().get("version") or ""))
    h._json({"ok": True})


def api_update_open(h: _Handler) -> None:
    webbrowser.open(updates.safe_page(h.body().get("url")))
    h._json({"ok": True})


def api_install_exiftool(h: _Handler) -> None:
    if not tools.winget_available():
        raise ApiError(400, "Automatic install needs winget (Windows 10/11 App Installer).")
    h.app.install_exiftool()
    h._json({"ok": True})


# -- set up everything ---------------------------------------------------------

FEATURE_SETTINGS = {"people": "faces", "speech": "audio", "videos": "understand"}   # smart search has no switch


def _stop_download(app: AppServer, key: str) -> None:
    """Cancel a feature's download, and turn the feature off so that it does not start again by itself."""
    app.downloaders[key].cancel()
    with app.db() as conn, transaction(conn):
        if key == "search":
            set_setting(conn, SEARCH_PENDING, "")
        else:
            set_setting(conn, FEATURE_SETTINGS[key], "no")


def api_setup_start(h: _Handler) -> None:
    """Turn on several AI features at once; what they need is downloaded one after another."""
    app = h.app
    wanted = h.body().get("features")
    if not isinstance(wanted, list) or not wanted or any(k not in app.downloaders for k in wanted):
        raise ApiError(400, "Unknown feature.")
    status = {}
    with app.db() as conn:
        with transaction(conn):
            set_setting(conn, "search_offer_dismissed", "yes")
            for key, setting in FEATURE_SETTINGS.items():
                if key in wanted:
                    set_setting(conn, setting, "yes")
        search = ai_models.MODELS.get(get_setting(conn, SEARCH_PENDING) or "") or visual.active_model(conn)
        if "search" in wanted:
            status["search"] = app.use_model(search)
        if "people" in wanted:
            status["people"] = _start_people(app)
        if "speech" in wanted:
            status["speech"] = _start_audio(app, conn)
        if "videos" in wanted:
            status["videos"] = _start_understand(app, conn)
    h._json({"status": status})


def api_setup_cancel(h: _Handler) -> None:
    """Stop every model download that runs, waits or failed. What is there of them is kept."""
    app = h.app
    now = {key: d.snapshot() for key, d in app.downloaders.items()}
    # Last in line first, so that none of the waiting ones starts meanwhile.
    for key in sorted((k for k, s in now.items() if s["running"] or s["error"]), key=lambda k: not now[k]["waiting"]):
        _stop_download(app, key)
    with app.db() as conn:
        if any(s["running"] for s in now.values()) and not ai_models.is_ready(app.data_dir, visual.active_model(conn)):
            with transaction(conn):
                set_setting(conn, "search_offer_dismissed", "")   # the set-up card is offered again
    h._json({"ok": True})


# -- people -------------------------------------------------------------------

def _people_state(app: AppServer, conn) -> dict:
    spec = ai_faces.FACES
    counts = conn.execute(
        "SELECT SUM(status='done'), COUNT(*) FROM stage_state WHERE stage='faces'"
    ).fetchone()
    return {
        "enabled": faces_stage.enabled(conn),
        "ready": ai_models.is_ready(app.data_dir, spec),
        "bytes": spec.download_bytes,
        "download": app.face_downloader.snapshot(),
        "items_done": counts[0] or 0, "items_total": counts[1] or 0,
        "faces": conn.execute("SELECT COUNT(*) FROM faces").fetchone()[0],
        "grouping": app.indexer.snapshot().get("phase") == "faces_after",
    }


def api_people(h: _Handler) -> None:
    with h.app.db() as conn:
        everyone = people.people(conn, include_hidden=h.query.get("hidden") == "1")
        state = _people_state(h.app, conn)
    shown = [p for p in everyone if p["name"] or p["items"] >= people.SHOW_FROM]
    rest = [p for p in everyone if not (p["name"] or p["items"] >= people.SHOW_FROM)]
    h._json({**state, "people": shown, "few": rest})


def _start_people(app: AppServer) -> str:
    if not ai_models.is_ready(app.data_dir, ai_faces.FACES):
        app.face_downloader.start(ai_faces.FACES)
        return "downloading"
    app.indexer.start()
    return "on"


def api_people_enable(h: _Handler) -> None:
    on = bool(h.body().get("on", True))
    if not on:
        _stop_download(h.app, "people")
        return h._json({"status": "off"})
    with h.app.db() as conn, transaction(conn):
        set_setting(conn, "faces", "yes")
    h._json({"status": _start_people(h.app)})


def _audio_needs(app: AppServer, conn) -> list:
    """The models "Search what is said and heard" needs and does not have yet."""
    return [m for m in (speech_stage.speech_model(conn), ai_sounds.CLAP) if not ai_models.is_ready(app.data_dir, m)]


def _audio_state(app: AppServer, conn) -> dict:
    spec = speech_stage.speech_model(conn)
    counts = {
        r[0]: (r[1] or 0, r[2] or 0) for r in conn.execute(
            "SELECT stage, SUM(status='done'), COUNT(*) FROM stage_state WHERE stage IN ('speech', 'sounds') GROUP BY stage")
    }
    gpu = app.hardware["gpu"]
    choices = [m for m in ai_speech.MODELS.values() if gpu or not m.gpu_only]
    if gpu:   # with a graphics card, the large model runs there; the processor version is not offered
        choices = [m for m in choices if m.id != ai_speech.TURBO.id]
    need = _audio_needs(app, conn)
    return {
        "enabled": speech_stage.enabled(conn),
        "ready": not need,
        "model": spec.id,
        "models": [{"id": m.id, "title": m.title, "blurb": m.blurb, "bytes": m.download_bytes,
                    "ready": ai_models.is_ready(app.data_dir, m)} for m in choices],
        "bytes": sum(m.download_bytes for m in need),
        "download": app.audio_downloader.snapshot(),
        "speech_done": counts.get("speech", (0, 0))[0], "speech_total": counts.get("speech", (0, 0))[1],
        "sounds_done": counts.get("sounds", (0, 0))[0], "sounds_total": counts.get("sounds", (0, 0))[1],
        "lines": conn.execute("SELECT COUNT(*) FROM speech").fetchone()[0],
        "videos_with_speech": conn.execute("SELECT COUNT(*) FROM media_audio WHERE speech_s > 0").fetchone()[0],
    }


def _start_audio(app: AppServer, conn) -> str:
    need = _audio_needs(app, conn)
    if need:
        app.audio_downloader.start(*need)   # instead of a model that is still downloading
        return "downloading"
    app.audio_downloader.cancel()           # all there: a model chosen before is not needed any more
    app.indexer.start()
    return "on"


def api_audio_enable(h: _Handler) -> None:
    on = bool(h.body().get("on", True))
    app = h.app
    if not on:
        _stop_download(app, "speech")
        return h._json({"status": "off"})
    with app.db() as conn:
        with transaction(conn):
            set_setting(conn, "audio", "yes")
        h._json({"status": _start_audio(app, conn)})


def api_audio_model(h: _Handler) -> None:
    """Switch the speech model: everything is written down again with the new one."""
    model = str(h.body().get("model") or "")
    if model not in ai_speech.MODELS:
        raise ApiError(400, "Unknown model.")
    app = h.app
    with app.db() as conn:
        with transaction(conn):
            set_setting(conn, "speech_model", model)
        speech_stage.release()
        speech_stage.requeue(conn)
        status = _start_audio(app, conn) if speech_stage.enabled(conn) else "off"
    h._json({"status": status})


def api_audio_cancel(h: _Handler) -> None:
    _stop_download(h.app, "speech")
    h._json({"ok": True})


def api_audio_forget(h: _Handler) -> None:
    """Delete everything written down and every sound vector, and turn it off."""
    h.app.indexer.stop(wait=10)
    with h.app.db() as conn, transaction(conn):
        conn.execute("DELETE FROM speech")
        conn.execute("DELETE FROM sound_vectors")
        conn.execute("DELETE FROM media_audio")
        conn.execute("UPDATE stage_state SET status='pending', attempts=0, error=NULL WHERE stage IN ('speech', 'sounds')")
        set_setting(conn, "audio", "no")
    h._json({"ok": True})


def api_audio_remove_models(h: _Handler) -> None:
    """Free the disk space of the speech and sound models (turns it off)."""
    h.app.audio_downloader.cancel(wait=5)
    h.app.indexer.stop(wait=10)
    speech_stage.release()
    sounds_stage.release()
    with h.app.db() as conn, transaction(conn):
        set_setting(conn, "audio", "no")
    for m in (*ai_speech.MODELS.values(), ai_sounds.CLAP):
        ai_models.remove(h.app.data_dir, m)
    h._json({"ok": True})


def _understand_state(app: AppServer, conn) -> dict:
    spec = understand_stage.model(conn)
    done, total, described = conn.execute(
        "SELECT SUM(s.status='done'), COUNT(*), (SELECT COUNT(DISTINCT content_id) FROM descriptions)"
        " FROM stage_state s WHERE s.stage='understand'"
        " AND (s.content_id IN (SELECT content_id FROM media WHERE kind='video') OR ?)",
        (int(understand_stage.photos_too(conn)),),
    ).fetchone()
    ready = ai_models.is_ready(app.data_dir, spec)
    return {
        "enabled": understand_stage.enabled(conn),
        "ready": ready,
        "photos": understand_stage.photos_too(conn),
        "language": understand_stage.language(conn),
        "languages": understand_stage.LANGUAGES,
        "model": spec.id,
        "models": [{"id": m.id, "title": m.title, "blurb": m.blurb, "bytes": m.download_bytes,
                    "ready": ai_models.is_ready(app.data_dir, m)} for m in ai_vlm.MODELS.values()],
        "bytes": 0 if ready else spec.download_bytes,
        "download": app.understand_downloader.snapshot(),
        "done": done or 0, "total": total or 0, "described": described or 0,
        "tags": conn.execute("SELECT COUNT(DISTINCT tag) FROM media_tags").fetchone()[0],
    }


def _start_understand(app: AppServer, conn) -> str:
    spec = understand_stage.model(conn)
    if not ai_models.is_ready(app.data_dir, spec):
        app.understand_downloader.start(spec)   # instead of a model that is still downloading
        return "downloading"
    app.understand_downloader.cancel()          # it is there: a model chosen before is not needed any more
    app.indexer.start()
    return "on"


def api_understand_enable(h: _Handler) -> None:
    on = bool(h.body().get("on", True))
    app = h.app
    if not on:
        _stop_download(app, "videos")
        understand_stage.release()
        return h._json({"status": "off"})
    with app.db() as conn:
        with transaction(conn):
            set_setting(conn, "understand", "yes")
        h._json({"status": _start_understand(app, conn)})


def api_understand_photos(h: _Handler) -> None:
    """Describe photos too (or not). Turning it on queues the photos without a description."""
    on = bool(h.body().get("on", True))
    with h.app.db() as conn:
        with transaction(conn):
            set_setting(conn, "understand_photos", "yes" if on else "no")
        if on:
            understand_stage.requeue(conn, "photo")
            if understand_stage.enabled(conn):
                h.app.indexer.start()
    h._json({"ok": True})


def api_understand_model(h: _Handler) -> None:
    """Switch the model: everything is described again with the new one."""
    model = str(h.body().get("model") or "")
    if model not in ai_vlm.MODELS:
        raise ApiError(400, "Unknown model.")
    app = h.app
    with app.db() as conn:
        with transaction(conn):
            set_setting(conn, "understand_model", model)
        understand_stage.release()
        understand_stage.requeue(conn)
        status = _start_understand(app, conn) if understand_stage.enabled(conn) else "off"
    h._json({"status": status})


def api_understand_language(h: _Handler) -> None:
    """Write descriptions and tags in another language: everything is described again."""
    lang = str(h.body().get("language") or "")
    if lang not in understand_stage.LANGUAGES:
        raise ApiError(400, "Unknown language.")
    with h.app.db() as conn:
        if lang == understand_stage.language(conn):
            return h._json({"status": "same"})
        with transaction(conn):
            set_setting(conn, "understand_lang", lang)
        understand_stage.requeue(conn)
        status = _start_understand(h.app, conn) if understand_stage.enabled(conn) else "off"
    h._json({"status": status})


def api_understand_cancel(h: _Handler) -> None:
    _stop_download(h.app, "videos")
    h._json({"ok": True})


def api_understand_forget(h: _Handler) -> None:
    """Delete every description and tag, and turn it off."""
    h.app.indexer.stop(wait=10)
    with h.app.db() as conn:
        understand_stage.forget(conn)
        with transaction(conn):
            set_setting(conn, "understand", "no")
    h._json({"ok": True})


def api_understand_remove(h: _Handler) -> None:
    """Free the disk space of the models (turns it off; the descriptions stay)."""
    h.app.understand_downloader.cancel(wait=5)
    h.app.indexer.stop(wait=10)
    understand_stage.release()
    with h.app.db() as conn, transaction(conn):
        set_setting(conn, "understand", "no")
    for m in ai_vlm.MODELS.values():
        ai_models.remove(h.app.data_dir, m)
    h._json({"ok": True})


def api_people_cancel(h: _Handler) -> None:
    _stop_download(h.app, "people")
    h._json({"ok": True})


def api_people_forget(h: _Handler) -> None:
    """Delete every face, person and name, and turn finding people off."""
    import shutil

    h.app.indexer.stop(wait=10)
    with h.app.db() as conn:
        people.forget_all(conn)
        with transaction(conn):
            set_setting(conn, "faces", "no")
    shutil.rmtree(h.app.data_dir / "faces", ignore_errors=True)
    h._json({"ok": True})


def _pid(value: str) -> int:
    return int(value)


def api_person(h: _Handler, pid: str) -> None:
    with h.app.db() as conn:
        try:
            h._json(people.person(conn, _pid(pid)))
        except KeyError:
            raise ApiError(404, "This person is no longer in the library.") from None


def api_person_change(h: _Handler, pid: str) -> None:
    body = h.body()
    with h.app.db() as conn:
        try:
            if "name" in body:
                people.rename(conn, _pid(pid), str(body.get("name") or ""))
            if "hidden" in body:
                people.set_hidden(conn, _pid(pid), bool(body["hidden"]))
            if body.get("merge_into"):
                people.merge(conn, _pid(pid), int(body["merge_into"]))
                return h._json(people.person(conn, int(body["merge_into"])))
            h._json(people.person(conn, _pid(pid)))
        except (KeyError, ValueError):
            raise ApiError(404, "This person is no longer in the library.") from None


def api_face_change(h: _Handler, face_id: str) -> None:
    """{"not": true}: this face is not that person. {"person": id} or {"name": "Anna"}: it is."""
    body = h.body()
    with h.app.db() as conn:
        try:
            if body.get("not"):
                people.not_this_person(conn, int(face_id))
                return h._json({"ok": True})
            pid = people.put_face(conn, int(face_id), int(body["person"]) if body.get("person") else None,
                                  body.get("name"))
            h._json({"ok": True, "person": pid})
        except (KeyError, ValueError):
            raise ApiError(404, "This face or person is no longer in the library.") from None


def serve_face(h: _Handler, face_id: str) -> None:
    path = faces_stage.face_path(h.app.data_dir, int(face_id))
    if not path.is_file():
        raise ApiError(404, "No picture of this face.")
    h._file(str(path), "image/webp", cache="private, max-age=86400")


# -- places -------------------------------------------------------------------

def online_map(conn) -> dict | None:
    """The map service the globe may ask for map pieces close up, or None with the online map off."""
    if not setting_bool(conn, "online_map", BOOL_SETTINGS["online_map"]):
        return None
    own = get_setting(conn, "map_tiles") or ""
    usual = {"url": MAP_TILES, "credit": MAP_CREDIT, "maxZoom": 17}
    # One's own service first; if it never answers, the globe takes the usual one (backup).
    return {"url": own, "credit": "", "maxZoom": 19, "backup": usual} if own else usual


def api_places(h: _Handler) -> None:
    q = h.query
    with h.app.db() as conn:
        where, args = library.filter_sql({k: q[k] for k in ("kind", "source", "year", "person") if q.get(k)})
        h._json({
            "countries": places.summary(conn),
            "points": places.points(conn, where, tuple(args)),
            "with_gps": conn.execute(f"SELECT COUNT(*) FROM media m WHERE {library.PRESENT} AND m.gps_lat IS NOT NULL").fetchone()[0],
            "map": online_map(conn),
        })


def api_places_find(h: _Handler) -> None:
    """Places by name. With where=1 each has lat and lon too (the globe flies there)."""
    gaz = places.gazetteer()
    found = gaz.find(str(h.query.get("q") or ""))
    if h.query.get("where"):
        for d in found:
            at = gaz.where(d)
            if at:
                d["lat"], d["lon"] = round(at[0], 4), round(at[1], 4)
    h._json({"places": found})


def api_places_near(h: _Handler) -> None:
    """What is at ?lat=&lon=: the town, region and country, for naming a pin."""
    try:
        lat, lon = float(h.query.get("lat", "")), float(h.query.get("lon", ""))
    except ValueError as e:
        raise ApiError(400, "lat and lon are needed.") from e
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ApiError(400, "lat and lon are needed.")
    h._json(pins.near(lat, lon))


# -- pins: places you want to go (pins.py) -------------------------------------------------

def api_pins(h: _Handler) -> None:
    with h.app.db() as conn:
        h._json({"pins": pins.pins(conn)})


def api_pin_add(h: _Handler) -> None:
    """{"lat", "lon", "name"?, "note"?}: without a name the pin is called after the town there."""
    body = h.body()
    with h.app.db() as conn:
        try:
            pin = pins.add(conn, body.get("lat"), body.get("lon"), body.get("name"), body.get("note"))
        except pins.PinError as e:
            raise ApiError(400, str(e)) from e
        h._json({"pin": pin, "pins": pins.pins(conn)})


def api_pin_change(h: _Handler, pin_id: str) -> None:
    """{"name"?, "note"?, "lat"?, "lon"?}: only what is given changes."""
    body = h.body()
    with h.app.db() as conn:
        try:
            pin = pins.change(conn, int(pin_id), name=body.get("name"), note=body.get("note"),
                              lat=body.get("lat"), lon=body.get("lon"))
        except pins.PinError as e:
            raise ApiError(400, str(e)) from e
        h._json({"pin": pin, "pins": pins.pins(conn)})


def api_pin_remove(h: _Handler, pin_id: str) -> None:
    with h.app.db() as conn:
        pins.remove(conn, int(pin_id))
        h._json({"pins": pins.pins(conn)})


# -- travel --------------------------------------------------------------------

def api_travel(h: _Handler) -> None:
    with h.app.db() as conn:
        h._json(trips.trips(conn))


def api_travel_home(h: _Handler) -> None:
    """{"home": a place from /api/places/find} or {"home": null} for automatic."""
    home = h.body().get("home")
    if isinstance(home, dict) and home.get("lat") is None and home.get("id") is not None:
        town = places.gazetteer().by_id.get(int(home["id"])) if str(home["id"]).isdigit() else None
        if town is None:
            raise ApiError(400, "Pick a town as home.")
        home = {"lat": town.lat, "lon": town.lon, "name": town.name, "cc": town.cc}
    with h.app.db() as conn:
        try:
            trips.set_home(conn, home if isinstance(home, dict) else None)
        except ValueError as e:
            raise ApiError(400, str(e)) from None
        h._json({"home": trips.get_home(conn)})


# -- events and best shots (events.py, quality.py) -------------------------------------------

def _events(h: _Handler, conn) -> list[dict]:
    return h.app.events.all(conn, h.app.dupes.groups(conn)["series"])


def _event(h: _Handler, conn, event_id: str) -> dict:
    e = events.find_event(_events(h, conn), event_id)
    if e is None:
        raise ApiError(404, "This event is no longer there (the library changed). Go back and open it again.")
    return e


def _waiting(conn, table: str, stage: str) -> int:
    """Photos a step still has to look at. The ones that cannot be read do not count, or "Still looking" never ends."""
    return conn.execute(
        f"""SELECT COUNT(*) FROM media m WHERE m.kind='photo' AND {library.PRESENT}
            AND NOT EXISTS (SELECT 1 FROM {table} x WHERE x.content_id = m.content_id)
            AND NOT EXISTS (SELECT 1 FROM stage_state s WHERE s.content_id = m.content_id
                            AND s.stage IN ('thumbs', ?) AND (s.status = 'failed' OR s.error IS NOT NULL))""", (stage,)).fetchone()[0]


def api_events(h: _Handler) -> None:
    """Every event, newest first. ?hidden=1 lists the hidden ones too."""
    with h.app.db() as conn:
        evs = _events(h, conn)
        shown = [events.summary(e) for e in evs if not e["hidden"] or h.query.get("hidden") == "1"]
        waiting = _waiting(conn, "media_quality", "quality")
        scored = conn.execute(f"SELECT COUNT(*) FROM media m JOIN media_quality USING (content_id) WHERE m.kind='photo' AND {library.PRESENT}").fetchone()[0]
        h._json({"events": shown, "counts": events.counts(evs), "photos": scored + waiting, "scored": scored,
                 "hidden": sum(1 for e in evs if e["hidden"])})


def api_event(h: _Handler, event_id: str) -> None:
    with h.app.db() as conn:
        h._json(events.detail(conn, _event(h, conn, event_id)))


def api_event_change(h: _Handler, event_id: str) -> None:
    """{"name": "..." or null (back to the worked-out name)} and/or {"hidden": true|false}."""
    body = h.body()
    with h.app.db() as conn:
        e = _event(h, conn, event_id)
        if "name" in body:
            events.rename(conn, e, body.get("name"))
        if "hidden" in body:
            events.hide(conn, e, bool(body.get("hidden")))
        h._json({"ok": True})


def api_event_album(h: _Handler, event_id: str) -> None:
    """Keep the event as a normal album (new photos of the event are added when done again)."""
    with h.app.db() as conn:
        album_id = events.keep_as_album(conn, _event(h, conn, event_id))
        h._json({"album": albums.album(conn, album_id)})


def api_burst(h: _Handler, hexid: str) -> None:
    with h.app.db() as conn:
        b = events.burst(conn, h.app.dupes.groups(conn)["series"], "c1:" + hexid)
        if b is None:
            raise ApiError(404, "This photo is not part of a burst.")
        h._json(b)


def api_best(h: _Handler, hexid: str) -> None:
    """{"pick": 1} the best of its burst, {"pick": -1} not a best shot, {"pick": 0} back to the score."""
    pick = h.body().get("pick")
    if pick not in (1, -1, 0):
        raise ApiError(400, "pick must be 1, -1 or 0")
    cid = "c1:" + hexid
    with h.app.db() as conn:
        others = []
        if pick == 1:
            for g in h.app.dupes.groups(conn)["series"]:
                if hexid in g["items"]:
                    others = ["c1:" + x for x in g["items"]]
                    break
        quality.set_hand(conn, cid, pick, others)
        h._json({"quality": quality.info(conn, cid)})


def phone_event_change(h: _Handler, event_id: str) -> None:
    _phone_may_edit(h)
    api_event_change(h, event_id)


def phone_event_album(h: _Handler, event_id: str) -> None:
    _phone_may_edit(h)
    api_event_album(h, event_id)


def phone_best(h: _Handler, hexid: str) -> None:
    _phone_may_edit(h)
    api_best(h, hexid)


def _place_scope(conn, cid: str, scope: str) -> list[str]:
    """This item, or every item in its folder (on its day)."""
    if scope not in ("day", "folder"):
        return [cid]
    f = conn.execute("SELECT volume_id, rel_path FROM files WHERE content_id=? AND status='present' ORDER BY file_id LIMIT 1",
                     (cid,)).fetchone()
    if f is None:
        return [cid]
    folder = f["rel_path"].rpartition("/")[0]
    rows = conn.execute(
        "SELECT DISTINCT f.content_id, f.rel_path, m.taken_sort, m.time_source FROM files f JOIN media m USING (content_id)"
        " WHERE f.volume_id=? AND f.status='present' AND f.rel_path LIKE ? ESCAPE '\\'",
        (f["volume_id"], library.like_prefix(folder + "/") if folder else "%")).fetchall()
    mine = conn.execute("SELECT taken_sort, time_source FROM media WHERE content_id=?", (cid,)).fetchone()
    day = (mine["taken_sort"] or "")[:10] if mine["time_source"] not in (None, "mtime") else None
    out = {cid}
    for r in rows:
        if r["rel_path"].rpartition("/")[0] != folder:
            continue                                      # only this folder, not the ones inside it
        if scope == "day" and (day is None or r["time_source"] in (None, "mtime") or (r["taken_sort"] or "")[:10] != day):
            continue
        out.add(r["content_id"])
    return sorted(out)


def api_media_place_scope(h: _Handler, hexid: str) -> None:
    threading.Thread(target=lambda: places.gazetteer().names(), daemon=True).start()   # ready for typing
    with h.app.db() as conn:
        cid = _media_row(conn, hexid)["content_id"]
        day, folder = _place_scope(conn, cid, "day"), _place_scope(conn, cid, "folder")
        f = conn.execute("SELECT rel_path FROM files WHERE content_id=? AND status='present' ORDER BY file_id LIMIT 1",
                         (cid,)).fetchone()
        h._json({"day": len(day), "folder": len(folder),
                 "folder_name": f["rel_path"].rpartition("/")[0].rpartition("/")[2] if f else None})


def api_media_place(h: _Handler, hexid: str) -> None:
    """{"place": a place from /api/places/find | {"level": "none"} | null (work it out again),
    "scope": "one" | "day" | "folder"}."""
    body = h.body()
    with h.app.db() as conn:
        cid = _media_row(conn, hexid)["content_id"]
        cids = _place_scope(conn, cid, str(body.get("scope") or "one"))
        place = body.get("place")
        try:
            n = places.set_manual(conn, cids, place if isinstance(place, dict) else None)
        except (ValueError, KeyError, TypeError):
            raise ApiError(400, "That place is not known.") from None
        h._json({"count": n, "place": places.place_of(conn, cid)})


# ---------------------------------------------------------------------------
# Claude (Claude Desktop reads the library through the MCP bridge, imagesorter.mcp)
# ---------------------------------------------------------------------------
def api_claude(h: _Handler) -> None:
    with h.app.db() as conn:
        st = claude.settings(conn)
        shared = claude.shared(conn)
        keys = claude.keys(conn) if h.app.server is not None else []
        totals = conn.execute("SELECT COUNT(*), COALESCE(SUM(items),0), COALESCE(SUM(pictures),0) FROM claude_log").fetchone()
    h._json({
        **st,
        "log": shared,
        "totals": {"calls": totals[0], "items": totals[1], "pictures": totals[2]},
        "desktop": claude.desktop_state(h.app.data_dir) if h.app.server is None else None,
        "server": h.app.server is not None,
        "keys": keys,
        "faces_ready": claude.face_model(h.app.data_dir) is not None,
        "frames_kept": frames_stage.usage(h.app.data_dir),
        "tools": [{"name": t["name"], "title": t["title"]} for t in claude.TOOLS],
    })


def api_claude_settings(h: _Handler) -> None:
    body = h.body()
    with h.app.db() as conn:
        try:
            st = claude.save_settings(conn, body)
        except (TypeError, ValueError) as e:
            raise ApiError(400, str(e)) from e
    if body.get("frames"):
        h.app.indexer.start()      # keep frames of the videos on drives that are connected now
    h._json(st)


def api_claude_frames_forget(h: _Handler) -> None:
    with h.app.db() as conn:
        frames_stage.forget(conn, h.app.data_dir)
    h._json({"ok": True, "frames_kept": frames_stage.usage(h.app.data_dir)})


def api_claude_desktop(h: _Handler) -> None:
    """Add ImageSorter to Claude Desktop's settings, or take it out. {"nas": {"url", "key"}}: Claude
    Desktop on this PC asks the library on a NAS (tried first)."""
    body = h.body()
    nas_cfg = body.get("nas")
    try:
        if body.get("remove"):
            changed = claude.remove_from_desktop()
        elif isinstance(nas_cfg, dict):
            remote = claude.Remote(str(nas_cfg.get("url") or ""), str(nas_cfg.get("key") or ""))
            answer = remote.call("library_overview", {})
            if answer.get("isError"):
                raise ApiError(400, "ImageSorter on the NAS answered: " + "".join(c.get("text", "") for c in answer.get("content", [])))
            changed = claude.add_to_desktop(h.app.data_dir, (remote.url, remote.key))
        else:
            changed = claude.add_to_desktop(h.app.data_dir)
    except claude.RemoteError as e:
        raise ApiError(400, str(e)) from e
    except (OSError, ValueError) as e:
        raise ApiError(400, str(e)) from e
    h._json({"changed": changed, "desktop": claude.desktop_state(h.app.data_dir)})


def api_claude_try(h: _Handler) -> None:
    """Run a tool as Claude would (for the self-check, and to see what Claude gets)."""
    body = h.body()
    res = claude.call(h.app, str(body.get("tool") or ""), body.get("arguments") or {})
    h._json(res.as_mcp())


def api_claude_tool(h: _Handler) -> None:
    """One tool call from the bridge on a PC (mcp.py --nas), with this library's own switches."""
    body = h.body()
    args = body.get("arguments") or {}
    res = claude.call(h.app, str(body.get("name") or ""), args if isinstance(args, dict) else {})
    h._json(res.as_mcp())


def api_claude_tools(h: _Handler) -> None:
    h._json({"tools": claude.TOOLS})


def api_claude_keys(h: _Handler) -> None:
    with h.app.db() as conn:
        h._json({"keys": claude.keys(conn)})


def api_claude_key_new(h: _Handler) -> None:
    """On a NAS: a key for Claude Desktop on one PC. Shown once."""
    if h.app.server is None:
        raise ApiError(400, "Keys are for a library on a NAS.")
    with h.app.db() as conn:
        key = claude.new_key(conn, str(h.body().get("name") or "A PC"))
        h._json({"key": key, "keys": claude.keys(conn)})


def api_claude_key_remove(h: _Handler, key_id: str) -> None:
    with h.app.db() as conn:
        if not claude.remove_key(conn, int(key_id)):
            raise ApiError(404, "No such key.")
        h._json({"ok": True, "keys": claude.keys(conn)})


def api_claude_log_clear(h: _Handler) -> None:
    with h.app.db() as conn:
        claude.clear_log(conn)
    h._json({"ok": True})


# ---------------------------------------------------------------------------
# Ask on this PC (ask.py): questions answered by the description model, offline
# ---------------------------------------------------------------------------
def api_ask_state(h: _Handler) -> None:
    with h.app.db() as conn:
        spec, ready = ask.spec_and_ready(h.app, conn)
    h._json({"ready": ready, "model": spec.title})


def api_ask(h: _Handler) -> None:
    question = str(h.body().get("question") or "")
    try:
        h._json(ask.ask(h.app, question))
    except ask.AskError as e:
        raise ApiError(409, str(e)) from None


# ---------------------------------------------------------------------------
# The phone page (phone.py): set up on the PC, used from the phone
# ---------------------------------------------------------------------------
def api_phone(h: _Handler) -> None:
    app = h.app
    app.phone_refresh(max_age=5)
    with app.db() as conn:
        on, port = phone.enabled(conn), phone.port(conn)
        edit = phone.can_edit(conn)
        https = phone.https_wanted(conn)
        devices = phone.devices(conn)
        upload = _upload_state(conn)
        synced = phone.synced_roots(conn)
    ts = app.tailscale_status(max_age=5) if not app.phone_host else None
    pairing = app.phone_pairing
    h._json({
        "enabled": on, "port": port, "url": app.phone_url(), "error": app.phone_error, "edit": edit,
        "https": {"on": https, "ready": app.phone_tls is not None, "busy": app._tls_busy,
                  "error": app.phone_tls_error if https else None},
        "name_url": f"http://{ts.name}:{port}/" if ts and ts.name and app.phone_httpd and app.phone_tls is None else None,
        "tailscale": ts.as_dict() if ts else {"installed": True, "running": True, "ip": app.phone_host},
        "devices": devices,
        "upload": upload,
        "synced": synced,
        "android": {"url": (apk := phone.apk_url()), "qr": phone.qr_svg(apk)},
        "pairing": {"code": pairing.code, "expires": pairing.expires} if pairing.code and pairing.expires > time.time()
        else None,
    })


def api_phone_settings(h: _Handler) -> None:
    b = h.body()
    with h.app.db() as conn:
        if "enabled" in b:
            phone.set_enabled(conn, bool(b["enabled"]))
        if "edit" in b:
            phone.set_can_edit(conn, bool(b["edit"]))
        if "https" in b:
            with transaction(conn):
                set_setting(conn, "phone_https", "yes" if b["https"] else "no")
        if "upload" in b or "upload_root" in b:
            try:
                phone.set_upload(conn, None if "upload" not in b else bool(b["upload"]),
                                 int(b["upload_root"]) if b.get("upload_root") is not None else None)
            except (ValueError, TypeError) as e:
                raise ApiError(400, str(e) or "Pick a library folder.") from e
        if b.get("https_retry"):
            h.app._tls_checked = 0.0
        if "port" in b:
            port = b["port"]
            if not isinstance(port, int) or not 1024 <= port <= 65535:
                raise ApiError(400, "The port must be a number from 1024 to 65535.")
            with transaction(conn):
                set_setting(conn, "phone_port", str(port))
    h.app.phone_refresh(max_age=0)
    api_phone(h)


def api_phone_pair_start(h: _Handler) -> None:
    url = h.app.phone_url()
    if not url:
        raise ApiError(409, h.app.phone_error or "Turn on the phone page first.")
    code, expires = h.app.phone_pairing.new()
    link = f"{url}#pair={code}"
    h._json({"code": code, "expires": expires, "url": link, "qr": phone.qr_svg(link)})


def api_phone_pair_cancel(h: _Handler) -> None:
    h.app.phone_pairing.cancel()
    h._json({"ok": True})


def api_phone_device_remove(h: _Handler, device_id: str) -> None:
    with h.app.db() as conn:
        if not phone.remove_device(conn, int(device_id)):
            raise ApiError(404, "No such phone.")
    h._json({"ok": True})


def phone_pair(h: _Handler) -> None:
    """From the phone: trade the one-time code for a key of its own."""
    b = h.body()
    if not h.app.phone_pairing.use(str(b.get("code") or "")):
        raise ApiError(403, "This code is wrong or has expired. Show a new one on your PC: ImageSorter, Settings, Phone.")
    with h.app.db() as conn:
        key = phone.add_device(conn, str(b.get("name") or ""))
        device = phone.device_for(conn, key)
    log.info("phone paired: %s", device["name"] if device else "?")
    h._json({"key": key, "name": device["name"] if device else ""})


def phone_me(h: _Handler) -> None:
    with h.app.db() as conn:
        total = conn.execute(f"SELECT COUNT(*) FROM media m WHERE {library.PRESENT}").fetchone()[0]
        named = conn.execute("SELECT COUNT(*) FROM persons WHERE name IS NOT NULL AND name <> '' AND hidden=0").fetchone()[0]
        with_gps = conn.execute(
            f"SELECT COUNT(*) FROM media m WHERE {library.PRESENT} AND m.gps_lat IS NOT NULL").fetchone()[0]
        smart = h.app.search.ready(conn)
        _, can_ask = ask.spec_and_ready(h.app, conn)
        edit = phone.can_edit(conn) if getattr(h, "device", None) else True     # on a NAS: the whole app anyway
        upload = phone.can_upload(conn) and phone.upload_root(conn) is not None
    url = h.app.phone_url() if getattr(h, "device", None) else None
    h._json({"https_url": url if url and url.startswith("https:") else None,"device": getattr(h, "device", None) or h.login, "version": __version__, "total": total, "people": named, "with_gps": with_gps,
             "smart": smart, "ask": can_ask, "edit": edit, "upload": upload,
             "wake": _wake_info(h)})


def _wake_info(h: _Handler) -> list[dict]:
    """For the Android app: the PC's network cards, so it can wake the PC on the home Wi-Fi (Wake-on-LAN)."""
    if h.app.server or not getattr(h, "device", None):
        return []
    return [{"mac": a["mac"], "broadcast": a["broadcast"], "ip": a["ip"]} for a in power.lan_adapters_cached()]


def _upload_state(conn) -> dict:
    root_id = phone.upload_root(conn)
    folders = [{"id": r["root_id"], "path": phone.root_path(conn, r["root_id"]) or r["added_as"],
                "online": phone.root_path(conn, r["root_id"]) is not None}
               for r in conn.execute("SELECT root_id, added_as FROM roots ORDER BY root_id")]
    base = phone.root_path(conn, root_id) if root_id else None
    return {"on": phone.can_upload(conn), "root": root_id, "folders": folders,
            "path": str(Path(base) / phone.UPLOAD_DIR) if base else None}


def phone_upload(h: _Handler) -> None:
    """From a phone: one photo or video as the request's body (?name=…&mtime=<ms>), saved as it is into
    <library folder>/Phone uploads/<phone>, then that folder is scanned (a few seconds after the last one)."""
    app = h.app
    h.close_connection = True       # until the whole file was read: never drain a refused video into memory
    with app.db() as conn:
        if not phone.can_upload(conn):
            raise ApiError(403, "Uploading from the phone is off. Turn it on on the PC: Settings → Phone.")
        root_id = phone.upload_root(conn)
        base = phone.root_path(conn, root_id) if root_id else None
    if base is None:
        raise ApiError(409, "The library folder for uploads is not connected to the PC right now."
                       if root_id else "Add a folder to the library on the PC first.")
    who = (getattr(h, "device", None) or h.login or {}).get("name") or "Phone"
    folder = str(Path(base) / phone.UPLOAD_DIR / phone.clean_name(who))
    try:
        length = int(h.headers.get("Content-Length") or "")
    except ValueError as e:
        raise ApiError(411, "The upload has no length.") from e
    if length < 0:
        raise ApiError(400, "bad Content-Length")
    try:
        mtime = float(h.query.get("mtime") or 0) / 1000 or None
    except ValueError:
        mtime = None
    upload_id = h.query.get("id")
    if upload_id:       # the app: in pieces (?id=…&offset=…&total=…)
        try:
            offset, total = int(h.query.get("offset") or 0), int(h.query.get("total") or 0)
        except ValueError as e:
            raise ApiError(400, "offset and total must be numbers.") from e
    h._body_read = True
    with app.db() as conn:
        try:
            if upload_id:
                got = phone.save_piece(conn, folder, upload_id, h.query.get("name") or "", offset, total,
                                       h.rfile, length, mtime)
            else:
                got = phone.save_upload(conn, folder, h.query.get("name") or "", h.rfile, length, mtime)
        except phone.PieceError as e:
            h._json({"error": str(e), "have": e.have}, 409)       # the body was not read: close after this
            return
        except phone.UploadError as e:
            raise ApiError(e.status, str(e)) from e
        if got["status"] == "saved" and getattr(h, "device", None):
            phone.note_upload(conn, h.device["id"])
    h.close_connection = False
    if got["status"] == "saved":
        log.info("phone upload: %s into %s", got["name"], folder)
        app.index_uploads_soon(root_id)
    h._json(got)


def _upload_folder(h: _Handler) -> str:
    with h.app.db() as conn:
        root_id = phone.upload_root(conn)
        base = phone.root_path(conn, root_id) if root_id else None
    if base is None:
        raise ApiError(409, "The library folder for uploads is not connected to the PC right now.")
    who = (getattr(h, "device", None) or h.login or {}).get("name") or "Phone"
    return str(Path(base) / phone.UPLOAD_DIR / phone.clean_name(who))


def phone_upload_have(h: _Handler) -> None:
    """From the app: how much of a piece-wise upload has arrived, to go on from there."""
    try:
        h._json({"have": phone.part_size(_upload_folder(h), h.query.get("id") or "")})
    except phone.UploadError as e:
        raise ApiError(e.status, str(e)) from e


def phone_known(h: _Handler) -> None:
    """From the app: which of these photos (content ids) the library has already, so they are not sent."""
    ids = h.body().get("ids") or []
    if not isinstance(ids, list):
        raise ApiError(400, "ids must be a list.")
    with h.app.db() as conn:
        h._json({"known": phone.known_ids(conn, ids)})


def phone_backup_report(h: _Handler) -> None:
    """From the app: whether its backup is on and what it sends, for Settings → Phone on the PC."""
    b = h.body()
    device = getattr(h, "device", None)
    if device:      # on a NAS (a browser login) there is no paired phone to note it on
        with h.app.db() as conn:
            phone.set_backup(conn, device["id"], str(b.get("app") or ""), bool(b.get("on")), str(b.get("summary") or ""))
    h._json({"ok": True})


def phone_marks(h: _Handler) -> None:
    """From the app's backup: stars and albums set in the app's phone-only mode, for photos the PC has.

    {"star": [ids], "unstar": [ids], "albums": [{"pc": id or null, "name": …, "was": name last sent or null,
    "add": [ids], "remove": [ids]}]}. Only what changed on the phone is sent, so stars and albums set on the PC
    stay. An album is found by its number on the PC, else by its name (made when there is none); it is never
    renamed from a phone ("was" is ignored), like on the phone page. Answers each album's PC number and name.
    """
    _phone_may_edit(h)
    body = h.body()
    star, unstar = _hex_ids(body.get("star") or []), _hex_ids(body.get("unstar") or [])
    wanted = body.get("albums") or []
    if not isinstance(wanted, list):
        raise ApiError(400, "albums must be a list.")
    out = []
    with h.app.db() as conn:
        if star:
            albums.set_favorite(conn, star, True)
        if unstar:
            albums.set_favorite(conn, unstar, False)
        for a in wanted[:200]:
            if not isinstance(a, dict):
                raise ApiError(400, "bad album")
            add, remove = _hex_ids(a.get("add") or []), _hex_ids(a.get("remove") or [])
            try:
                aid = albums.find_or_make(conn, a.get("pc"), a.get("name"), a.get("was"), bool(add))
                if aid is not None:
                    if add:
                        albums.add(conn, aid, add)
                    if remove:
                        albums.remove(conn, aid, remove)
            except albums.AlbumError as e:
                raise ApiError(400, str(e)) from e
            out.append({"pc": aid, "name": albums.album(conn, aid)["name"] if aid is not None else None})
    h._json({"ok": True, "albums": out})


def _phone_may_edit(h: _Handler) -> None:
    with h.app.db() as conn:
        if not phone.can_edit(conn):
            raise ApiError(403, "Stars and albums can only be changed on the PC (Settings → Phone).")


def phone_favorite(h: _Handler) -> None:
    _phone_may_edit(h)
    api_favorite(h)


def phone_pin_add(h: _Handler) -> None:
    _phone_may_edit(h)
    api_pin_add(h)


def phone_pin_change(h: _Handler, pin_id: str) -> None:
    _phone_may_edit(h)
    api_pin_change(h, pin_id)


def phone_pin_remove(h: _Handler, pin_id: str) -> None:
    _phone_may_edit(h)
    api_pin_remove(h, pin_id)


def phone_travel_home(h: _Handler) -> None:
    _phone_may_edit(h)
    api_travel_home(h)


def phone_album_create(h: _Handler) -> None:
    _phone_may_edit(h)
    api_album_create(h)


def phone_album_change(h: _Handler, album_id: str) -> None:
    """From a phone: only adding and taking out, never renaming or deleting an album."""
    _phone_may_edit(h)
    body = h.body()
    if set(body) - {"add", "remove"}:
        raise ApiError(403, "Albums are renamed and deleted on the PC.")
    api_album_change(h, album_id)


# -- server mode (a NAS) ---------------------------------------------------------------
def server_info(h: _Handler) -> None:
    with h.app.db() as conn:
        h._json({"setup": h.app.server.needs_setup(conn), "version": __version__})


def server_login(h: _Handler) -> None:
    mode: nas.ServerMode = h.app.server
    who = mode.client(h.client_address[0], h.headers.get("X-Forwarded-For"))
    if mode.too_many_fails(who):
        raise ApiError(429, "Too many wrong tries. Wait 10 minutes and try again.")
    b = h.body()
    password = str(b.get("password") or "")
    with h.app.db() as conn:
        if mode.needs_setup(conn):
            if not secrets.compare_digest(str(b.get("code") or "").strip().upper(), mode.setup_code):
                mode.failed(who)
                time.sleep(1)
                raise ApiError(403, "That is not the set-up code from the server's log.")
            try:
                mode.set_password(conn, password)
            except ValueError as e:
                raise ApiError(400, str(e)) from e
        elif not mode.check_password(conn, password):
            mode.failed(who)
            time.sleep(1)
            raise ApiError(403, "Wrong password.")
        key = nas.new_login(conn, nas.browser_name(h.headers.get("User-Agent") or ""))
    raw = json.dumps({"ok": True}).encode()
    h.send_response(200)
    h.send_header("Content-Type", "application/json; charset=utf-8")
    h.send_header("Set-Cookie", nas.set_cookie(key, secure=(h.headers.get("X-Forwarded-Proto") == "https")))
    h.send_header("Content-Length", str(len(raw)))
    h.send_header("Cache-Control", "no-store")
    h.end_headers()
    h.wfile.write(raw)


def _need_server(h: _Handler) -> nas.ServerMode:
    if h.app.server is None:
        raise ApiError(404, "not found")
    return h.app.server


def api_logout(h: _Handler) -> None:
    _need_server(h)
    if h.login:
        with h.app.db() as conn:
            nas.remove_login(conn, h.login["id"])
    raw = b'{"ok": true}'
    h.send_response(200)
    h.send_header("Content-Type", "application/json; charset=utf-8")
    h.send_header("Set-Cookie", nas.clear_cookie())
    h.send_header("Content-Length", str(len(raw)))
    h.end_headers()
    h.wfile.write(raw)


def api_logins(h: _Handler) -> None:
    _need_server(h)
    with h.app.db() as conn:
        h._json({"logins": nas.logins(conn), "me": h.login["id"] if h.login else None})


def api_remove_login(h: _Handler, login_id: str) -> None:
    _need_server(h)
    with h.app.db() as conn:
        if not nas.remove_login(conn, int(login_id)):
            raise ApiError(404, "No such login.")
    h._json({"ok": True})


def api_server_password(h: _Handler) -> None:
    mode = _need_server(h)
    b = h.body()
    with h.app.db() as conn:
        if not mode.check_password(conn, str(b.get("old") or "")):
            time.sleep(1)
            raise ApiError(403, "The current password is wrong.")
        try:
            mode.set_password(conn, str(b.get("new") or ""))
        except ValueError as e:
            raise ApiError(400, str(e)) from e
        if b.get("logout_others"):
            with transaction(conn):
                conn.execute("DELETE FROM web_logins WHERE login_id<>?", (h.login["id"] if h.login else -1,))
    h._json({"ok": True})


def api_browse(h: _Handler) -> None:
    mode = _need_server(h)
    try:
        h._json(mode.browse(h.query.get("path")))
    except PermissionError as e:
        raise ApiError(403, str(e)) from e


# -- the app itself (tray, restart after moving the index) ----------------------------------------

def api_app_show(h: _Handler) -> None:
    """A second start of ImageSorter (or the tray) asks this one to show its window."""
    if h.app.show_app:
        h.app.show_app()
    h._json({"ok": True})


def api_app_restart(h: _Handler) -> None:
    if not h.app.restart_app:
        raise ApiError(400, "Close ImageSorter and start it again.")
    h._json({"ok": True})
    threading.Timer(0.3, h.app.restart_app).start()


def api_index_move(h: _Handler) -> None:
    """Move the index, previews and models to another folder or drive, then start again from there."""
    app = h.app
    if app.server is not None:
        raise ApiError(400, "On a NAS, the index lives where docker-compose.yml puts /data.")
    folder = str(h.body().get("folder") or "").strip()

    def before() -> None:
        app.indexer.stop(wait=60)
        for d in app.downloaders.values():
            try:
                d.cancel()
            except Exception:  # noqa: BLE001 - nothing to cancel
                pass

    try:
        target = app.mover.start(app.data_dir, folder, before=before)
    except relocate.MoveError as e:
        raise ApiError(400, str(e)) from e
    h._json({"ok": True, "target": str(target), "can_restart": bool(app.restart_app)})


# -- favourites and albums ------------------------------------------------------------------------

def _hex_ids(values) -> list[str]:
    if not isinstance(values, list):
        raise ApiError(400, "expected a list of ids")
    out = []
    for v in values[:copyout.MAX_ITEMS]:
        if not isinstance(v, str) or not re.fullmatch(r"[0-9a-f]{32}", v):
            raise ApiError(400, "bad id")
        out.append("c1:" + v)
    return out


def api_favorite(h: _Handler) -> None:
    body = h.body()
    cids = _hex_ids(body.get("ids"))
    with h.app.db() as conn:
        albums.set_favorite(conn, cids, bool(body.get("on", True)))
    h._json({"ok": True})


def api_kind(h: _Handler) -> None:
    """Set the kind of some items by hand: a kind, "none", or "auto" to let ImageSorter decide again."""
    body = h.body()
    cids = _hex_ids(body.get("ids"))
    origin = body.get("origin")
    if origin not in (*kinds.HAND, "auto"):
        raise ApiError(400, "unknown kind")
    with h.app.db() as conn:
        n = kinds.set_by_hand(conn, cids, None if origin == "auto" else origin, time.time())
        places.update(conn)
    h._json({"ok": True, "changed": n})


def api_albums(h: _Handler) -> None:
    with h.app.db() as conn:
        h._json({"albums": albums.albums(conn), "favorites": albums.favorite_count(conn)})


def api_album_create(h: _Handler) -> None:
    body = h.body()
    with h.app.db() as conn:
        try:
            aid = albums.create(conn, body.get("name"))
            added = albums.add(conn, aid, _hex_ids(body.get("ids") or []))
        except albums.AlbumError as e:
            raise ApiError(400, str(e)) from e
    h._json({"id": aid, "added": added})


def api_album_change(h: _Handler, album_id: str) -> None:
    """{"name": …} renames, {"delete": true} deletes the album (not its photos), {"add"/"remove": [ids]}."""
    body, aid = h.body(), int(album_id)
    with h.app.db() as conn:
        try:
            if body.get("delete"):
                albums.delete(conn, aid)
                return h._json({"ok": True})
            if body.get("name") is not None:
                albums.rename(conn, aid, body["name"])
            added = albums.add(conn, aid, _hex_ids(body["add"])) if body.get("add") else 0
            removed = albums.remove(conn, aid, _hex_ids(body["remove"])) if body.get("remove") else 0
        except albums.AlbumError as e:
            raise ApiError(400, str(e)) from e
        except KeyError as e:
            raise ApiError(404, "No such album.") from e
    h._json({"ok": True, "added": added, "removed": removed})


# -- GPS logs ----------------------------------------------------------------------------------------

def api_gps_logs(h: _Handler) -> None:
    with h.app.db() as conn:
        h._json({"logs": gpslog.logs(conn)})


def api_gps_log_add(h: _Handler) -> None:
    """The body is the file itself (GPX, JSON or ZIP); ?name= its file name."""
    raw = h.raw_body(gpslog.MAX_BYTES)
    name = str(h.query.get("name") or "GPS log")
    with h.app.db() as conn:
        try:
            added = gpslog.add(conn, name, raw)
        except gpslog.LogError as e:
            raise ApiError(400, str(e)) from e
        places.update(conn)
        h._json({**added, "logs": gpslog.logs(conn)})


def api_gps_log_remove(h: _Handler, log_id: str) -> None:
    with h.app.db() as conn:
        if not gpslog.remove(conn, int(log_id)):
            raise ApiError(404, "No such GPS log.")
        places.update(conn)
        h._json({"ok": True, "logs": gpslog.logs(conn)})


# -- clean up: copies, look-alikes, series -------------------------------------------------------

OLD_KINDS = (("screenshot", "Screenshots"), ("screen_recording", "Screen recordings"), ("download", "From the internet"))
OLD_DAYS = 365


def _old_where(made: str) -> tuple[str, list]:
    """Screenshots, screen recordings or pictures from the internet from more than a year ago."""
    cutoff = time.strftime("%Y-%m-%d", time.localtime(time.time() - OLD_DAYS * 86400))
    where = (f"{library.PRESENT} AND m.taken_sort < ? AND m.content_id NOT IN (SELECT content_id FROM favorites)"
             " AND EXISTS (SELECT 1 FROM media_kind k WHERE k.content_id=m.content_id AND k.origin=?)")
    return where, [cutoff, made]


def _old_groups(conn) -> list[dict]:
    out = []
    for made, title in OLD_KINDS:
        where, args = _old_where(made)
        n, size = conn.execute(f"SELECT COUNT(*), COALESCE(SUM(m.size), 0) FROM media m WHERE {where}", args).fetchone()
        if not n:
            continue
        ids = [r[0] for r in conn.execute(
            f"SELECT m.content_id FROM media m WHERE {where} ORDER BY m.taken_sort DESC LIMIT 24", args)]
        tiles = library.tiles_for(conn, ids)
        out.append({"made": made, "title": title, "count": n, "bytes": size, "before": args[0],
                    "items": [tiles[i] for i in ids if i in tiles]})
    return out


def api_cleanup_old_ids(h: _Handler) -> None:
    """Every id of one kind of old pictures, for "All to the Recycle Bin"."""
    made = h.query.get("made")
    if made not in dict(OLD_KINDS):
        raise ApiError(400, "unknown kind")
    where, args = _old_where(made)
    with h.app.db() as conn:
        ids = [r[0] for r in conn.execute(f"SELECT m.content_id FROM media m WHERE {where} LIMIT ?",
                                          [*args, copyout.MAX_ITEMS])]
    h._json({"ids": [i.split(":", 1)[1] for i in ids]})


def _copy_drives(conn, groups: list[dict]) -> list[dict]:
    """Per drive: how many items in Copies have a copy on it."""
    cids = ["c1:" + g["best"] for g in groups]
    counts: dict[int, int] = {}
    for i in range(0, len(cids), 500):
        chunk = cids[i:i + 500]
        for r in conn.execute(
                f"SELECT volume_id, COUNT(DISTINCT content_id) FROM files WHERE status='present'"
                f" AND content_id IN ({','.join('?' * len(chunk))}) GROUP BY volume_id", chunk):
            counts[r[0]] = counts.get(r[0], 0) + r[1]
    out = []
    for r in conn.execute("SELECT volume_id, label, last_mount, is_online, fs FROM volumes"):
        if r["volume_id"] in counts:
            out.append({"volume_id": r["volume_id"], "drive": library.describe(r), "online": bool(r["is_online"]),
                        "count": counts[r["volume_id"]]})
    return sorted(out, key=lambda d: -d["count"])


def api_cleanup_drive_copies(h: _Handler) -> None:
    """Move every copy on one drive to the bin, where another copy stays on a connected drive."""
    if h.app.server is not None:
        raise ApiError(400, "On a NAS, files are deleted with the NAS's own file manager.")
    vid = h.body().get("volume_id")
    if not isinstance(vid, int):
        raise ApiError(400, "expected volume_id")
    with h.app.db() as conn:
        groups = h.app.dupes.groups(conn)["copies"]
        todo: list[dict] = []
        for g in groups:
            files = _present_files(conn, "c1:" + g["best"])
            here = [f for f in files if f["volume_id"] == vid and os.path.exists(long_path(f["path"]))]
            # The other copy must really be there now, not only at the last scan.
            elsewhere = [f for f in files if f["volume_id"] != vid and os.path.exists(long_path(f["path"]))]
            if here and elsewhere:
                todo += here
            elif len(here) > 1:          # several copies on this drive only: keep one
                todo += here[1:]
    if not todo:
        h._json({"moved": 0, "to_drive_bin": 0, "failed": []})
        return
    h._json(_put_away(h.app, todo))


def api_cleanup(h: _Handler) -> None:
    kind = h.query.get("kind") or "series"
    if kind not in ("series", "similar", "copies", "old", "edited"):
        raise ApiError(400, "unknown kind")
    offset = max(int(h.query.get("offset", 0) or 0), 0)
    limit = min(max(int(h.query.get("limit", 30) or 30), 1), 100)
    drive = h.query.get("drive")
    with h.app.db() as conn:
        groups = h.app.dupes.groups(conn)
        old = _old_groups(conn)
        bin_count = conn.execute("SELECT COUNT(*) FROM drive_bin").fetchone()[0]
        if kind == "old":
            h._json({"kind": kind, "groups": old, "offset": 0, "hashed": groups["hashed"], "photos": 0,
                     "counts": {**{k: len(groups[k]) for k in ("series", "similar", "copies", "edited")},
                                "old": sum(g["count"] for g in old), "bin": bin_count}})
            return
        listed = groups[kind]
        drives = _copy_drives(conn, listed) if kind == "copies" else None
        if kind == "copies" and drive and drive.isdigit():
            on = {r[0].split(":", 1)[1] for r in conn.execute(
                "SELECT DISTINCT content_id FROM files WHERE status='present' AND volume_id=?", (int(drive),))}
            listed = [g for g in listed if g["best"] in on]
        page = listed[offset:offset + limit]
        tiles = library.tiles_for(conn, ["c1:" + x for g in page for x in g["items"]])
        out = []
        for g in page:
            items = [tiles["c1:" + x] for x in g["items"] if "c1:" + x in tiles]
            extra = {}
            if kind == "copies":
                _, files = library.files_of(conn, "c1:" + g["best"])
                extra = {"files": [f for f in files if f["status"] == "present"], "spare_bytes": g["spare_bytes"]}
            elif kind == "edited":
                extra = {"edits": g["edits"], "originals": g["originals"]}
            out.append({"items": items, "best": g["best"], **extra})
        hashed = groups["hashed"]
        waiting = _waiting(conn, "media_hash", "hashes")
    h._json({"kind": kind, "groups": out, "offset": offset, "listed": len(listed), "drives": drives,
             "counts": {**{k: len(groups[k]) for k in ("series", "similar", "copies", "edited")},
                        "old": sum(g["count"] for g in old), "bin": bin_count},
             "hashed": hashed, "photos": hashed + waiting})


# -- downloads and space ---------------------------------------------------------------------------

SPACE_PARTS = (     # folder in the index folder -> what it is, in Settings
    ("thumbs", "Previews"), ("previews", "Larger previews"), ("faces", "Faces"),
    ("kept_frames", "Kept video frames"), ("models", "AI models"), ("backups", "Backups"), ("logs", "Logs"),
)


def _dir_size(path: Path) -> int:
    total, stack = 0, [str(path)]
    while stack:
        try:
            with os.scandir(stack.pop()) as it:
                for e in it:
                    try:
                        if e.is_dir(follow_symlinks=False):
                            stack.append(e.path)
                        elif e.is_file(follow_symlinks=False):
                            total += e.stat(follow_symlinks=False).st_size
                    except OSError:
                        pass
        except OSError:
            pass
    return total


def _space(app: AppServer) -> dict:
    """How much room the index takes, part by part, and what is free (counted at most every 2 min)."""
    if app._space and time.time() - app._space[0] < 120:
        return app._space[1]
    d = app.data_dir
    parts = [{"key": k, "label": label, "bytes": _dir_size(d / k)} for k, label in SPACE_PARTS]
    index = sum((d / n).stat().st_size for n in ("index.sqlite", "index.sqlite-wal") if (d / n).is_file())
    parts.insert(0, {"key": "index", "label": "Index", "bytes": index})
    try:
        free = shutil.disk_usage(d).free
    except OSError:
        free = None
    out = {"parts": [p for p in parts if p["bytes"]], "total": sum(p["bytes"] for p in parts), "free": free,
           "folder": str(d)}
    app._space = (time.time(), out)
    return out


def api_space(h: _Handler) -> None:
    app = h.app
    out = {"space": _space(app), "speed_bps": ai_models.last_speed(app.data_dir),
           "winget": tools.winget_available(), "installer": app.programs.snapshot()}
    if app.server is None:
        out["programs"] = programs.state()
        for prog in out["programs"].values():
            for link in prog["phone"]:
                link["qr"] = phone.qr_svg(link["url"])
        out["claude"] = {"installed": claude.desktop_state(app.data_dir)["installed"]}
    h._json(out)


def api_program_install(h: _Handler, key: str) -> None:
    if h.app.server is not None:
        raise ApiError(400, "Programs are installed on a PC, not on the NAS.")
    try:
        h.app.programs.start(key)
    except RuntimeError as e:
        raise ApiError(409, str(e)) from e
    h._json({"ok": True})


def api_program_open(h: _Handler, key: str) -> None:
    if h.app.server is not None:
        raise ApiError(400, "Not on the NAS.")
    if key == "syncthing":
        webbrowser.open(programs.SYNCTHING_UI)
    else:
        webbrowser.open(programs.PROGRAMS[key].web)
    h._json({"ok": True})


# -- Recycle Bin ----------------------------------------------------------------------------------

def _present_files(conn, cid: str) -> list[dict]:
    """The connected copies of one item: file_id and full path."""
    rows = conn.execute(
        "SELECT f.file_id, f.rel_path, f.volume_id, f.size, v.last_mount FROM files f JOIN volumes v USING (volume_id)"
        " WHERE f.content_id=? AND f.status='present' AND v.is_online=1 AND v.last_mount IS NOT NULL",
        (cid,),
    ).fetchall()
    return [{"file_id": r["file_id"], "path": join_rel(r["last_mount"], r["rel_path"]), "mount": r["last_mount"],
             "rel": r["rel_path"], "volume_id": r["volume_id"], "size": r["size"], "content_id": cid} for r in rows]


def api_trash(h: _Handler) -> None:
    """Move files to the Recycle Bin: whole items ({"ids": [...]}) or single copies
    ({"files": [{"id", "path"}]}). Only paths the index has for that item. On USB sticks and
    memory cards (no Recycle Bin) into the drive's bin folder instead (trash.py). The index then
    counts the file as gone; it comes back if restored."""
    if h.app.server is not None:
        raise ApiError(400, "On a NAS, files are deleted with the NAS's own file manager.")
    if not trash.available():
        raise ApiError(400, "This system has no Recycle Bin that ImageSorter can use.")
    body = h.body()
    wanted: list[tuple[str, str | None]] = []
    if body.get("files") is not None:
        files = body.get("files")
        if not isinstance(files, list):
            raise ApiError(400, "expected a list of files")
        for f in files[:copyout.MAX_ITEMS]:
            if not isinstance(f, dict) or not isinstance(f.get("path"), str):
                raise ApiError(400, "bad file")
            wanted.append((_hex_ids([f.get("id")])[0], f["path"]))
    else:
        wanted = [(cid, None) for cid in _hex_ids(body.get("ids"))]
    with h.app.db() as conn:
        todo: list[dict] = []
        for cid, path in wanted:
            have = _present_files(conn, cid)
            todo += [f for f in have if path is None or f["path"] == path]
    h._json(_put_away(h.app, todo))


def _put_away(app: AppServer, todo: list[dict]) -> dict:
    """Move these files (from _present_files) to the Recycle Bin or a drive's bin folder."""
    moved, failed, binned = [], [], []
    for f in todo:
        try:
            if trash.method(f["path"]) == "drive_bin":
                f["bin_rel"] = trash.to_drive_bin(f["mount"], f["rel"])
                binned.append(f)
            else:
                trash.to_bin(f["path"])
            moved.append(f)
        except trash.TrashError as e:
            failed.append({"path": f["path"], "reason": str(e)})
        except OSError as e:
            failed.append({"path": f["path"], "reason": str(e) or type(e).__name__})
    if moved:
        with app.db() as conn:
            with transaction(conn):
                conn.executemany("UPDATE files SET status='missing', updated_at=? WHERE file_id=?",
                                 [(time.time(), f["file_id"]) for f in moved])
                conn.executemany(
                    "INSERT INTO drive_bin(volume_id, rel_path, bin_rel, content_id, size, moved_at) VALUES (?,?,?,?,?,?)",
                    [(f["volume_id"], f["rel"], f["bin_rel"], f["content_id"], f["size"], time.time()) for f in binned])
    return {"moved": len(moved), "to_drive_bin": len(binned), "failed": failed}


def api_drive_bin(h: _Handler) -> None:
    """What is in the bin folders on USB sticks and memory cards, newest first."""
    with h.app.db() as conn:
        rows = conn.execute(
            "SELECT b.*, v.label, v.last_mount, v.is_online FROM drive_bin b JOIN volumes v USING (volume_id)"
            " ORDER BY b.moved_at DESC LIMIT 2000").fetchall()
        tiles = library.tiles_for(conn, [r["content_id"] for r in rows if r["content_id"]])
    items, drives = [], {}
    for r in rows:
        online = bool(r["is_online"] and r["last_mount"])
        items.append({"id": r["bin_id"], "was": r["rel_path"], "where": join_rel(r["last_mount"] or "", r["bin_rel"]),
                      "size": r["size"], "moved_at": r["moved_at"], "online": online, "volume_id": r["volume_id"],
                      "drive": r["label"] or (r["last_mount"] or "").rstrip("\\/") or "USB drive",
                      "tile": tiles.get(r["content_id"])})
        d = drives.setdefault(r["volume_id"], {"volume_id": r["volume_id"], "drive": items[-1]["drive"],
                                              "online": online, "count": 0, "bytes": 0})
        d["count"] += 1
        d["bytes"] += r["size"] or 0
    h._json({"items": items, "drives": list(drives.values())})


def _bin_rows(conn, ids) -> list:
    if not isinstance(ids, list) or not ids or not all(isinstance(i, int) for i in ids):
        raise ApiError(400, "expected a list of ids")
    marks = ",".join("?" * len(ids[:5000]))
    return conn.execute(
        f"SELECT b.*, v.last_mount, v.is_online FROM drive_bin b JOIN volumes v USING (volume_id)"
        f" WHERE b.bin_id IN ({marks})", ids[:5000]).fetchall()


def api_drive_bin_restore(h: _Handler) -> None:
    """Put files back where they were."""
    if h.app.server is not None:
        raise ApiError(400, "Not on a NAS.")
    with h.app.db() as conn:
        rows = _bin_rows(conn, h.body().get("ids"))
    done, failed = [], []
    for r in rows:
        if not (r["is_online"] and r["last_mount"]):
            failed.append({"path": r["rel_path"], "reason": "The drive is not connected."})
            continue
        try:
            new_rel = trash.restore_from_drive_bin(r["last_mount"], r["bin_rel"], r["rel_path"])
            done.append((r, new_rel))
        except trash.TrashError as e:
            failed.append({"path": join_rel(r["last_mount"], r["rel_path"]), "reason": str(e)})
    if done:
        with h.app.db() as conn:
            with transaction(conn):
                for r, new_rel in done:
                    conn.execute("DELETE FROM drive_bin WHERE bin_id=?", (r["bin_id"],))
                    if new_rel == r["rel_path"]:
                        conn.execute("UPDATE files SET status='present', updated_at=? WHERE volume_id=? AND rel_path=?",
                                     (time.time(), r["volume_id"], r["rel_path"]))
        if any(new_rel != r["rel_path"] for r, new_rel in done):
            h.app.indexer.start()       # put back under another name: let the scan find it
    h._json({"restored": len(done), "failed": failed})


def api_drive_bin_delete(h: _Handler) -> None:
    """Delete files in the drives' bin folders for good (the page warned first)."""
    if h.app.server is not None:
        raise ApiError(400, "Not on a NAS.")
    with h.app.db() as conn:
        rows = _bin_rows(conn, h.body().get("ids"))
    done, failed = [], []
    for r in rows:
        if not (r["is_online"] and r["last_mount"]):
            failed.append({"path": r["rel_path"], "reason": "The drive is not connected."})
            continue
        try:
            trash.delete_for_good(r["last_mount"], r["bin_rel"])
            done.append(r["bin_id"])
        except trash.TrashError as e:
            failed.append({"path": join_rel(r["last_mount"], r["bin_rel"]), "reason": str(e)})
    if done:
        with h.app.db() as conn:
            with transaction(conn):
                conn.executemany("DELETE FROM drive_bin WHERE bin_id=?", [(i,) for i in done])
    h._json({"deleted": len(done), "failed": failed})


# -- sort folders ---------------------------------------------------------------------------------

def api_sort(h: _Handler) -> None:
    """The library folders that can be sorted, the history of runs, and what is running now."""
    with h.app.db() as conn:
        h.app.sorter.recover(conn)
        roots = []
        for r in conn.execute("SELECT r.root_id, r.rel_path, r.volume_id, v.last_mount, v.is_online"
                              " FROM roots r JOIN volumes v USING (volume_id) ORDER BY r.root_id").fetchall():
            prefix = rel_key(r["rel_path"])
            n = conn.execute("SELECT COUNT(*) FROM files WHERE volume_id=? AND status='present'"
                             " AND (?='' OR rel_key=? OR substr(rel_key, 1, ?)=?)",
                             (r["volume_id"], prefix, prefix, len(prefix) + 1, prefix + "/")).fetchone()[0]
            online = bool(r["is_online"] and r["last_mount"])
            path = join_rel(r["last_mount"] or "", r["rel_path"])
            roots.append({"id": r["root_id"], "path": path, "online": online, "files": n,
                          "writable": online and sortfolders.writable(path)})
        h._json({"roots": roots, "runs": sortfolders.runs(conn), "state": h.app.sorter.snapshot(),
                 "keep": sortfolders.get_keep(conn), "server": h.app.server is not None})


def api_sort_preview(h: _Handler) -> None:
    """A dry run: what sorting this library folder would do. Nothing is touched."""
    body = h.body()
    if h.app.indexer.snapshot().get("phase") == "scan":
        raise ApiError(409, "ImageSorter is looking for new files right now. Try again when that is done.")
    try:
        o = sortfolders.Options.from_body(body)
        with h.app.db() as conn:
            p = sortfolders.plan(conn, int(body.get("root_id") or 0), o)
    except sortfolders.SortError as e:
        raise ApiError(400, str(e)) from None
    except OSError as e:
        raise ApiError(400, f"Could not look at the folder: {e.strerror or e}") from None
    key = secrets.token_urlsafe(12)
    now = time.time()
    h.app._sort_plans = {k: v for k, v in h.app._sort_plans.items() if now - v[0] < 1800}
    h.app._sort_plans[key] = (now, p)
    h._json({**sortfolders.preview(p), "key": key})


def api_sort_run(h: _Handler) -> None:
    """Start the run of a preview."""
    body = h.body()
    entry = h.app._sort_plans.pop(str(body.get("key") or ""), None)
    if entry is None:
        raise ApiError(400, "This preview is too old. Look at the preview again.")
    if h.app.indexer.snapshot().get("phase") == "scan":
        h.app._sort_plans[str(body.get("key"))] = entry
        raise ApiError(409, "ImageSorter is looking for new files right now. Try again when that is done.")
    p = entry[1]
    if h.app.xmp.busy():            # sidecars are written next to the files: let that stop first
        h.app.xmp.cancel()
        for _ in range(100):
            if not h.app.xmp.busy():
                break
            time.sleep(0.1)
    try:
        with h.app.db() as conn:
            run_id = h.app.sorter.run(conn, p)
            if body.get("keep") and p["options"]["mode"] == "move":
                sortfolders.set_keep(conn, p["root_id"], p["options"])
    except sortfolders.SortError as e:
        raise ApiError(400, str(e)) from None
    h._json({"ok": True, "run_id": run_id, "state": h.app.sorter.snapshot()})


def api_sort_cancel(h: _Handler) -> None:
    h.app.sorter.cancel()
    h._json({"ok": True})


def api_sort_keep(h: _Handler) -> None:
    """Keep sorted on (with a folder and options) or off."""
    body = h.body()
    with h.app.db() as conn:
        if body.get("root_id"):
            try:
                o = sortfolders.Options.from_body({**(body.get("options") or {}), "mode": "move"})
            except sortfolders.SortError as e:
                raise ApiError(400, str(e)) from None
            sortfolders.set_keep(conn, int(body["root_id"]), o.to_json())
        else:
            sortfolders.set_keep(conn, None, None)
        h._json({"keep": sortfolders.get_keep(conn)})


def api_xmp(h: _Handler) -> None:
    """Settings → XMP sidecars: on or off, what goes in, and how many there are."""
    with h.app.db() as conn:
        h._json({**xmp.status(conn), "state": h.app.xmp.snapshot()})


def api_xmp_set(h: _Handler) -> None:
    b = h.body()
    with h.app.db() as conn, transaction(conn):
        if "what" in b:
            if not isinstance(b["what"], list):
                raise ApiError(400, "what must be a list.")
            xmp.set_what(conn, [str(w) for w in b["what"]])
        if "on" in b:
            set_setting(conn, xmp.SETTING, "yes" if b["on"] else "no")
    with h.app.db() as conn:
        on = setting_bool(conn, xmp.SETTING, False)
    if on:
        h.app.xmp.start()
    api_xmp(h)


def api_xmp_write(h: _Handler) -> None:
    """Write now: also tries again the sidecars that could not be written."""
    with h.app.db() as conn:
        if not setting_bool(conn, xmp.SETTING, False):
            raise ApiError(400, "Turn on XMP sidecars first.")
    if not h.app.xmp.start(force=True):
        raise ApiError(409, "The sidecars are being written right now.")
    api_xmp(h)


def api_xmp_remove(h: _Handler) -> None:
    """Turn it off and take ImageSorter's values out of every sidecar again."""
    with h.app.db() as conn, transaction(conn):
        set_setting(conn, xmp.SETTING, "no")
    h.app.xmp.cancel()
    for _ in range(100):
        if not h.app.xmp.busy():
            break
        time.sleep(0.1)
    if not h.app.xmp.start(remove=True):
        raise ApiError(409, "The sidecars are being written right now. Try again in a moment.")
    api_xmp(h)


def api_power(h: _Handler) -> None:
    """Settings → While indexing: keeping awake, games, and waking the PC from the phone."""
    with h.app.db() as conn:
        values = {k: setting_bool(conn, k, BOOL_SETTINGS[k]) for k in ("keep_awake", "pause_for_games")}
    h._json({**values, "windows": IS_WINDOWS, "awake_now": power.awake_now(),
             "game": h.app.indexer.snapshot().get("game"),
             "adapters": power.lan_adapters_cached(max_age=60), "wake_armed": power.wake_armed()})


def api_sort_run_detail(h: _Handler, run_id: str) -> None:
    show = h.query.get("show") or "all"
    try:
        offset = max(0, int(h.query.get("offset") or 0))
    except ValueError:
        offset = 0
    try:
        with h.app.db() as conn:
            h._json(sortfolders.run_detail(conn, int(run_id), show, offset))
    except sortfolders.SortError as e:
        raise ApiError(404, str(e)) from None


def _sort_change(h: _Handler, run_id: str, what: str) -> None:
    if h.app.indexer.snapshot().get("phase") == "scan":
        raise ApiError(409, "ImageSorter is looking for new files right now. Try again when that is done.")
    try:
        with h.app.db() as conn:
            getattr(h.app.sorter, what)(conn, int(run_id))
    except sortfolders.SortError as e:
        raise ApiError(400, str(e)) from None
    h._json({"ok": True, "state": h.app.sorter.snapshot()})


def api_sort_undo(h: _Handler, run_id: str) -> None:
    _sort_change(h, run_id, "undo")


def api_sort_redo(h: _Handler, run_id: str) -> None:
    _sort_change(h, run_id, "redo")


def phone_sort(h: _Handler) -> None:
    """The phone sees the history and what is running, not the folders of the PC."""
    with h.app.db() as conn:
        h.app.sorter.recover(conn)
        h._json({"runs": sortfolders.runs(conn), "state": h.app.sorter.snapshot()})


def phone_sort_undo(h: _Handler, run_id: str) -> None:
    _phone_may_edit(h)
    _sort_change(h, run_id, "undo")


def phone_sort_redo(h: _Handler, run_id: str) -> None:
    _phone_may_edit(h)
    _sort_change(h, run_id, "redo")


def api_sort_csv(h: _Handler, run_id: str) -> None:
    try:
        with h.app.db() as conn:
            data = sortfolders.csv_of(conn, int(run_id)).encode("utf-8-sig")
    except sortfolders.SortError as e:
        raise ApiError(404, str(e)) from None
    h.send_response(200)
    h.send_header("Content-Type", "text/csv; charset=utf-8")
    h.send_header("Content-Disposition", f"attachment; filename=ImageSorter-sort-run-{int(run_id)}.csv")
    h.send_header("Content-Length", str(len(data)))
    h.end_headers()
    h.wfile.write(data)


def api_sort_find(h: _Handler) -> None:
    with h.app.db() as conn:
        h._json({"items": sortfolders.find_file(conn, h.query.get("q") or "")})


def api_sort_open(h: _Handler) -> None:
    """Show a sorted folder in Explorer."""
    if h.app.server is not None:
        raise ApiError(400, "Not on a NAS.")
    path = str(h.body().get("path") or "")
    with h.app.db() as conn:
        known = {r["root"] for r in sortfolders.runs(conn)} | {r["target"] for r in sortfolders.runs(conn) if r["target"]}
    if path not in known or not os.path.isdir(path):
        raise ApiError(400, "That folder is not there.")
    _open_with_system(path)
    h._json({"ok": True})


# -- copy out -------------------------------------------------------------------------------------

def _query_cids(app: AppServer, conn, q: dict) -> list[str]:
    """Everything a library view shows (its search and filters), in its order, up to copyout.MAX_ITEMS."""
    q = {k: v for k, v in q.items() if isinstance(k, str) and isinstance(v, (str, int, list))}
    if "originals" not in q and app.originals_shown():
        q["originals"] = "1"
    text = str(q.get("q") or "").strip()
    if text and app.search.ranks(conn):
        hits, _weak = app.search.find(conn, text, filters=q)
        return [x.content_id for x in hits[:copyout.MAX_ITEMS]]
    filters, terms = q, library.terms_of(text)
    if text:
        found = split_names(conn, text)
        if found:
            filters = {**q, **found.filters()}
            terms = library.terms_of(found.rest) if found.rest else []
    where, args = library.filter_sql(filters, terms)
    return [r[0] for r in conn.execute(
        f"SELECT m.content_id FROM media m WHERE {where} ORDER BY {library.NEWEST_FIRST}, m.content_id LIMIT ?",
        [*args, copyout.MAX_ITEMS])]


def _copy_items(h: _Handler, body: dict) -> list[dict]:
    layout = body.get("layout") or "date"
    with h.app.db() as conn:
        cids = _hex_ids(body["ids"]) if body.get("ids") else _query_cids(h.app, conn, body.get("query") or {})
        try:
            return copyout.plan(conn, cids, layout)
        except copyout.CopyError as e:
            raise ApiError(400, str(e)) from e


def api_copyout(h: _Handler) -> None:
    """{"ids": [...]} or {"query": {the library's filters}}, "layout", "folder"."""
    body = h.body()
    if h.app.server is not None:        # on a NAS: a zip to download (GET /api/copyout/zip/<key>)
        items = _copy_items(h, body)
        key = secrets.token_urlsafe(12)
        now = time.time()
        h.app._zips = {k: v for k, v in h.app._zips.items() if now - v[0] < 600}
        h.app._zips[key] = (now, items, str(body.get("name") or "ImageSorter"))
        return h._json({"zip": f"/api/copyout/zip/{key}", "count": sum(1 for i in items if i["src"])})
    items = _copy_items(h, body)
    try:
        h.app.copier.start(items, str(body.get("folder") or ""))
    except copyout.CopyError as e:
        raise ApiError(400, str(e)) from e
    h._json({"ok": True, "copy": h.app.copier.snapshot()})


def api_copyout_cancel(h: _Handler) -> None:
    h.app.copier.cancel()
    h._json({"ok": True})


def api_copyout_open(h: _Handler) -> None:
    target = h.app.copier.snapshot().get("target")
    if not target or h.app.server is not None:
        raise ApiError(400, "Nothing was copied.")
    _open_with_system(target)
    h._json({"ok": True})


def api_copyout_zip(h: _Handler, key: str) -> None:
    entry = h.app._zips.pop(key, None)
    if entry is None:
        raise ApiError(404, "This download has expired. Start it again.")
    _at, items, name = entry
    safe = re.sub(r"[^\w .-]", "_", name)[:60] or "ImageSorter"
    h.send_response(200)
    h.send_header("Content-Type", "application/zip")
    h.send_header("Content-Disposition", "attachment; filename*=UTF-8''" + quote(safe + ".zip"))
    h.send_header("Connection", "close")
    h.end_headers()
    h.close_connection = True
    copyout.zip_stream(items, h.wfile.write)


# -- send video moments to a video editor (clips.py) ---------------------------------------------------

def _clips_state(app) -> dict:
    with app.db() as conn:
        n = clips.bin_count(conn)
    return {"bin": n, "export": app.clipper.snapshot()}


def _clip_label(conn, cid: str, start: float, end: float) -> str | None:
    """What is said in the moment, if speech was read: a name for the clip in the editor."""
    rows = conn.execute("SELECT text FROM speech WHERE content_id=? AND t1>? AND t0<? ORDER BY t0 LIMIT 2",
                        (cid, start, end)).fetchall()
    text = " ".join(r[0].strip() for r in rows if r[0]).strip()
    return f"“{text[:80]}”" if text else None


def api_clips(h: _Handler) -> None:
    with h.app.db() as conn:
        items = clips.bin_list(conn)
    for it in items:
        it.pop("cid", None)
    h._json({"bin": items, "export": h.app.clipper.snapshot(), "nas": h.app.server is not None,
             "editor": None if h.app.server is not None else _get_setting(h.app, "clip_editor")})


def _get_setting(app, key: str):
    with app.db() as conn:
        return get_setting(conn, key)


def api_clip_add(h: _Handler, source: str = "pc") -> None:
    b = h.body()
    cid = _hex_ids([b.get("id")])[0]
    with h.app.db() as conn:
        m = _media_row(conn, cid[3:])
        if "start" in b and "end" in b:
            start, end = b["start"], b["end"]
        else:
            start, end = clips.around(m["duration_s"], b.get("at"))
        try:
            s, e = clips.check_moment(m["duration_s"], start, end)
            label = b.get("label") or _clip_label(conn, cid, s, e)
            clip_id = clips.bin_add(conn, cid, s, e, label, source)
        except clips.ClipError as e:
            raise ApiError(400, str(e)) from e
        n = clips.bin_count(conn)
    h._json({"ok": True, "clip": clip_id, "bin": n, "start": s, "end": e})


def phone_clip_add(h: _Handler) -> None:
    _phone_may_edit(h)
    api_clip_add(h, "phone")


def api_clip_change(h: _Handler, clip_id: str) -> None:
    b = h.body()
    with h.app.db() as conn:
        try:
            clips.bin_change(conn, int(clip_id), b.get("start"), b.get("end"), b.get("label"))
        except clips.ClipError as e:
            raise ApiError(400, str(e)) from e
    h._json({"ok": True})


def api_clip_remove(h: _Handler, clip_id: str) -> None:
    with h.app.db() as conn:
        clips.bin_remove(conn, int(clip_id))
        n = clips.bin_count(conn)
    h._json({"ok": True, "bin": n})


def api_clips_order(h: _Handler) -> None:
    ids = h.body().get("clips")
    if not isinstance(ids, list) or not all(isinstance(x, int) for x in ids):
        raise ApiError(400, "expected a list of clips")
    with h.app.db() as conn:
        clips.bin_order(conn, ids)
    h._json({"ok": True})


def api_clips_clear(h: _Handler) -> None:
    with h.app.db() as conn:
        clips.bin_clear(conn)
    h._json({"ok": True, "bin": 0})


def api_clips_export(h: _Handler) -> None:
    """{"bin": true} or {"id", "start", "end"}; "how" (list|exact|fast), "editor", "extra", "name", "folder"."""
    b = h.body()
    nas = h.app.server is not None
    how = b.get("how") or "exact"
    if b.get("editor", "video") == "video":
        how = "exact"
    if nas and how == "list":
        raise ApiError(400, "On a NAS, send a trimmed copy: an edit list would point at the NAS's own folders.")
    try:
        extra = float(b.get("extra") or 0)
    except (TypeError, ValueError):
        extra = 0.0
    extra = min(max(extra, 0.0), 10.0)
    with h.app.db() as conn:
        if b.get("bin"):
            moments = [{"cid": c["cid"], "start": c["start"], "end": c["end"], "label": c["label"] or ""}
                       for c in clips.bin_list(conn)]
        else:
            cid = _hex_ids([b.get("id")])[0]
            m = _media_row(conn, cid[3:])
            if m["kind"] != "video":
                raise ApiError(400, "Only videos can be sent to a video editor.")
            try:
                s, e = clips.check_moment(m["duration_s"], b.get("start"), b.get("end"))
            except clips.ClipError as err:
                raise ApiError(400, str(err)) from err
            moments = [{"cid": cid, "start": s, "end": e, "label": b.get("label") or _clip_label(conn, cid, s, e) or ""}]
        items = []
        for mo in moments:
            primary, files = h.app.primary_path(conn, mo["cid"])
            name = os.path.basename(primary or (files[0]["path"] if files else "video.mp4"))
            items.append({"src": primary, "name": name, "start": mo["start"], "end": mo["end"], "label": mo["label"]})
        ffmpeg = tools.find_ffmpeg(get_setting(conn, "ffmpeg"))
        if not nas and b.get("editor") in clips.EDITORS:
            set_setting(conn, "clip_editor", b["editor"])
    title = str(b.get("name") or "").strip()[:80] or "Moments"
    if nas:
        folder, zip_to = clips.zip_dir(h.app.data_dir)
    else:
        folder = Path(str(b.get("folder") or "")).expanduser()
        if not folder.is_absolute():
            raise ApiError(400, "Choose a folder to save to.")
        zip_to = None
    try:
        h.app.clipper.start(items, ffmpeg=ffmpeg, folder=folder, title=title, how=how,
                            editor=str(b.get("editor") or "video"), extra=extra, zip_to=zip_to)
    except clips.ClipError as e:
        raise ApiError(400, str(e)) from e
    h._json({"ok": True, "export": h.app.clipper.snapshot()})


def api_clips_cancel(h: _Handler) -> None:
    h.app.clipper.cancel()
    h._json({"ok": True})


def api_clips_open(h: _Handler) -> None:
    st = h.app.clipper.snapshot()
    if h.app.server is not None or not st.get("folder") or not Path(st["folder"]).is_dir():
        raise ApiError(400, "Nothing was saved.")
    target = st["folder"]
    if h.body().get("file"):                 # the video itself, in the PC's own video app
        video = next((f["name"] for f in st.get("files", []) if f["kind"] in ("video", "copy")), None)
        if video and (Path(st["folder"]) / video).is_file():
            target = str(Path(st["folder"]) / video)
    _open_with_system(target)
    h._json({"ok": True})


def api_clips_zip(h: _Handler) -> None:
    st = h.app.clipper.snapshot()
    z = st.get("zip")
    if h.app.server is None or not z or not Path(z).is_file():
        raise ApiError(404, "This download has expired. Send the moments again.")
    safe = re.sub(r"[^\w .-]", "_", st.get("title") or "Moments")[:60] or "Moments"
    h.send_response(200)
    h.send_header("Content-Type", "application/zip")
    h.send_header("Content-Length", str(Path(z).stat().st_size))
    h.send_header("Content-Disposition", "attachment; filename*=UTF-8''" + quote(safe + ".zip"))
    h.end_headers()
    with open(z, "rb") as f:
        shutil.copyfileobj(f, h.wfile)


# -- backup of your own work ----------------------------------------------------------------------

def api_backup_download(h: _Handler) -> None:
    with h.app.db() as conn:
        data = backup.export(conn)
    raw = json.dumps(data, ensure_ascii=False, indent=1).encode("utf-8")
    h.send_response(200)
    h.send_header("Content-Type", "application/json; charset=utf-8")
    h.send_header("Content-Disposition", "attachment; filename*=UTF-8''" + quote(backup.file_name()))
    h.send_header("Content-Length", str(len(raw)))
    h.end_headers()
    h.wfile.write(raw)


def api_backup_save(h: _Handler) -> None:
    """Desktop: write the backup to the file chosen in the save dialog."""
    if h.app.server is not None:
        raise ApiError(400, "Download the backup instead.")
    path = Path(str(h.body().get("path") or ""))
    if not path.is_absolute():
        raise ApiError(400, "Choose where to save the backup.")
    if path.suffix.lower() != ".json":
        path = path.with_suffix(".json")
    with h.app.db() as conn:
        data = backup.export(conn)
    try:
        path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError as e:
        raise ApiError(400, f"Could not save there: {e.strerror or type(e).__name__}") from e
    h._json({"ok": True, "path": str(path), **backup.summary(data)})


def api_backup_info(h: _Handler) -> None:
    with h.app.db() as conn:
        data = backup.export(conn)
        last = get_setting(conn, "backup_last")
    folder = h.app.data_dir / backup.AUTO_DIR
    files = sorted(folder.glob("imagesorter-backup-*.json"), reverse=True) if folder.is_dir() else []
    h._json({**backup.summary(data), "auto_folder": str(folder), "auto_files": [f.name for f in files],
             "last": float(last) if last else None, "file_name": backup.file_name()})


def api_backup_restore(h: _Handler) -> None:
    """The body is the backup file itself, or {"path": a backup file on this PC}."""
    body = h.body()
    if "imagesorter_backup" not in body and body.get("path") and h.app.server is None:
        try:
            body = backup.parse(Path(str(body["path"])).read_bytes())
        except OSError as e:
            raise ApiError(400, f"Could not read that file: {e.strerror or type(e).__name__}") from e
        except backup.BackupError as e:
            raise ApiError(400, str(e)) from e
    try:
        data = backup.parse(json.dumps(body))
    except backup.BackupError as e:
        raise ApiError(400, str(e)) from e
    with h.app.db() as conn:
        done = backup.restore(conn, data)
    h._json({"ok": True, **done})



ROUTES = [
    ("GET", r"/api/server/logins", api_logins),
    ("DELETE", r"/api/server/logins/(\d+)", api_remove_login),
    ("POST", r"/api/server/logout", api_logout),
    ("POST", r"/api/server/password", api_server_password),
    ("GET", r"/api/server/browse", api_browse),
    ("GET", r"/api/state", api_state),
    ("GET", r"/api/roots", api_roots),
    ("POST", r"/api/roots", api_add_root),
    ("DELETE", r"/api/roots/(\d+)", api_remove_root),
    ("POST", r"/api/index/start", api_index_start),
    ("POST", r"/api/index/stop", api_index_stop),
    ("GET", r"/api/media", api_media),
    ("GET", r"/api/facets", api_facets),
    ("GET", r"/api/dates", api_dates),
    ("GET", rf"/api/media/{HEX}", api_media_detail),
    ("POST", rf"/api/media/{HEX}/(open|reveal|map)", api_media_action),
    ("GET", r"/api/settings", api_settings),
    ("GET", r"/api/models/status", api_models_status),
    ("POST", r"/api/models/import", api_models_import),
    ("POST", r"/api/settings", api_set_setting),
    ("POST", r"/api/setup/exiftool", api_install_exiftool),
    ("GET", r"/api/update", api_update_check),
    ("POST", r"/api/update/open", api_update_open),
    ("POST", r"/api/update/install", api_update_install),
    ("POST", r"/api/update/dismiss", api_update_dismiss),
    ("POST", r"/api/app/show", api_app_show),
    ("POST", r"/api/app/restart", api_app_restart),
    ("POST", r"/api/index/move", api_index_move),
    ("POST", r"/api/favorite", api_favorite),
    ("GET", r"/api/albums", api_albums),
    ("POST", r"/api/albums", api_album_create),
    ("POST", r"/api/albums/(\d+)", api_album_change),
    ("GET", r"/api/cleanup", api_cleanup),
    ("POST", r"/api/trash", api_trash),
    ("POST", r"/api/kind", api_kind),
    ("GET", r"/api/gps-logs", api_gps_logs),
    ("POST", r"/api/gps-logs", api_gps_log_add),
    ("DELETE", r"/api/gps-logs/(\d+)", api_gps_log_remove),
    ("GET", r"/api/drive-bin", api_drive_bin),
    ("GET", r"/api/cleanup/old-ids", api_cleanup_old_ids),
    ("POST", r"/api/cleanup/drive-copies", api_cleanup_drive_copies),
    ("POST", r"/api/drive-bin/restore", api_drive_bin_restore),
    ("POST", r"/api/drive-bin/delete", api_drive_bin_delete),
    ("GET", r"/api/space", api_space),
    ("POST", r"/api/programs/(tailscale|syncthing)/install", api_program_install),
    ("POST", r"/api/programs/(tailscale|syncthing)/open", api_program_open),
    ("GET", r"/api/sort", api_sort),
    ("GET", r"/api/xmp", api_xmp),
    ("POST", r"/api/xmp", api_xmp_set),
    ("POST", r"/api/xmp/write", api_xmp_write),
    ("POST", r"/api/xmp/remove", api_xmp_remove),
    ("GET", r"/api/power", api_power),
    ("POST", r"/api/sort/preview", api_sort_preview),
    ("POST", r"/api/sort/run", api_sort_run),
    ("POST", r"/api/sort/cancel", api_sort_cancel),
    ("POST", r"/api/sort/keep", api_sort_keep),
    ("POST", r"/api/sort/open", api_sort_open),
    ("GET", r"/api/sort/find", api_sort_find),
    ("GET", r"/api/sort/runs/(\d+)", api_sort_run_detail),
    ("POST", r"/api/sort/runs/(\d+)/undo", api_sort_undo),
    ("POST", r"/api/sort/runs/(\d+)/redo", api_sort_redo),
    ("GET", r"/api/sort/runs/(\d+)/csv", api_sort_csv),
    ("GET", r"/api/clips", api_clips),
    ("POST", r"/api/clips", api_clip_add),
    ("POST", r"/api/clips/(\d+)", api_clip_change),
    ("DELETE", r"/api/clips/(\d+)", api_clip_remove),
    ("POST", r"/api/clips/order", api_clips_order),
    ("POST", r"/api/clips/clear", api_clips_clear),
    ("POST", r"/api/clips/export", api_clips_export),
    ("POST", r"/api/clips/cancel", api_clips_cancel),
    ("POST", r"/api/clips/open", api_clips_open),
    ("GET", r"/api/clips/zip", api_clips_zip),
    ("POST", r"/api/copyout", api_copyout),
    ("POST", r"/api/copyout/cancel", api_copyout_cancel),
    ("POST", r"/api/copyout/open", api_copyout_open),
    ("GET", r"/api/copyout/zip/([\w-]+)", api_copyout_zip),
    ("GET", r"/api/backup", api_backup_info),
    ("GET", r"/api/backup/file", api_backup_download),
    ("POST", r"/api/backup/save", api_backup_save),
    ("POST", r"/api/backup/restore", api_backup_restore),
    ("GET", rf"/thumb/{HEX}", serve_thumb),
    ("GET", rf"/file/{HEX}", serve_file),
    ("GET", rf"/preview/{HEX}", serve_preview),
    ("GET", rf"/jpeg/{HEX}", serve_jpeg),
    ("GET", rf"/frame/{HEX}", serve_frame),
    ("POST", r"/api/search/model", api_search_model),
    ("POST", r"/api/search/cancel", api_search_cancel),
    ("POST", r"/api/search/dismiss", api_search_dismiss),
    ("POST", r"/api/setup/start", api_setup_start),
    ("POST", r"/api/setup/cancel", api_setup_cancel),
    ("DELETE", r"/api/search/model/([a-z0-9-]+)", api_search_remove),
    ("GET", r"/api/people", api_people),
    ("POST", r"/api/people/enable", api_people_enable),
    ("POST", r"/api/people/cancel", api_people_cancel),
    ("POST", r"/api/people/forget", api_people_forget),
    ("GET", r"/api/people/(\d+)", api_person),
    ("POST", r"/api/people/(\d+)", api_person_change),
    ("POST", r"/api/faces/(\d+)", api_face_change),
    ("GET", r"/face/(\d+)", serve_face),
    ("GET", r"/api/places", api_places),
    ("GET", r"/api/places/find", api_places_find),
    ("GET", r"/api/travel", api_travel),
    ("POST", r"/api/travel/home", api_travel_home),
    ("GET", r"/api/events", api_events),
    ("GET", r"/api/events/(\d{4}-\d{2}-\d{2}-[0-9a-f]{8})", api_event),
    ("POST", r"/api/events/(\d{4}-\d{2}-\d{2}-[0-9a-f]{8})", api_event_change),
    ("POST", r"/api/events/(\d{4}-\d{2}-\d{2}-[0-9a-f]{8})/album", api_event_album),
    ("GET", rf"/api/burst/{HEX}", api_burst),
    ("POST", rf"/api/best/{HEX}", api_best),
    ("GET", r"/api/places/near", api_places_near),
    ("GET", r"/api/pins", api_pins),
    ("POST", r"/api/pins", api_pin_add),
    ("POST", r"/api/pins/(\d+)", api_pin_change),
    ("DELETE", r"/api/pins/(\d+)", api_pin_remove),
    ("GET", rf"/api/media/{HEX}/place", api_media_place_scope),
    ("POST", rf"/api/media/{HEX}/place", api_media_place),
    ("POST", r"/api/audio/enable", api_audio_enable),
    ("POST", r"/api/audio/model", api_audio_model),
    ("POST", r"/api/audio/cancel", api_audio_cancel),
    ("POST", r"/api/audio/forget", api_audio_forget),
    ("POST", r"/api/audio/remove", api_audio_remove_models),
    ("POST", r"/api/understand/enable", api_understand_enable),
    ("POST", r"/api/understand/photos", api_understand_photos),
    ("POST", r"/api/understand/model", api_understand_model),
    ("POST", r"/api/understand/language", api_understand_language),
    ("POST", r"/api/understand/cancel", api_understand_cancel),
    ("POST", r"/api/understand/forget", api_understand_forget),
    ("POST", r"/api/understand/remove", api_understand_remove),
    ("GET", r"/api/claude", api_claude),
    ("POST", r"/api/claude/settings", api_claude_settings),
    ("POST", r"/api/claude/desktop", api_claude_desktop),
    ("POST", r"/api/claude/try", api_claude_try),
    ("POST", r"/api/claude/tool", api_claude_tool),
    ("POST", r"/api/claude/tools", api_claude_tools),
    ("GET", r"/api/claude/keys", api_claude_keys),
    ("POST", r"/api/claude/keys", api_claude_key_new),
    ("DELETE", r"/api/claude/keys/(\d+)", api_claude_key_remove),
    ("POST", r"/api/claude/log/clear", api_claude_log_clear),
    ("POST", r"/api/claude/frames/forget", api_claude_frames_forget),
    ("GET", r"/api/ask", api_ask_state),
    ("POST", r"/api/ask", api_ask),
    ("GET", r"/api/phone", api_phone),
    ("POST", r"/api/phone/settings", api_phone_settings),
    ("POST", r"/api/phone/pair", api_phone_pair_start),
    ("POST", r"/api/phone/pair/cancel", api_phone_pair_cancel),
    ("DELETE", r"/api/phone/devices/(\d+)", api_phone_device_remove),
]

# What a paired phone may do: look, and (if allowed in Settings → Phone) star and use albums.
PHONE_ROUTES = [
    ("POST", r"/api/phone/upload", phone_upload),
    ("GET", r"/api/phone/upload/have", phone_upload_have),
    ("POST", r"/api/phone/known", phone_known),
    ("POST", r"/api/phone/backup", phone_backup_report),
    ("POST", r"/api/phone/marks", phone_marks),
    ("POST", r"/api/favorite", phone_favorite),
    ("POST", r"/api/clips", phone_clip_add),
    ("POST", r"/api/albums", phone_album_create),
    ("POST", r"/api/albums/(\d+)", phone_album_change),
    ("GET", r"/api/phone/me", phone_me),
    ("GET", r"/api/media", api_media),
    ("GET", r"/api/facets", api_facets),
    ("GET", r"/api/dates", api_dates),
    ("GET", rf"/api/media/{HEX}", api_media_detail),
    ("GET", rf"/thumb/{HEX}", serve_thumb),
    ("GET", rf"/file/{HEX}", serve_file),
    ("GET", rf"/preview/{HEX}", serve_preview),
    ("GET", rf"/jpeg/{HEX}", serve_jpeg),
    ("GET", rf"/frame/{HEX}", serve_frame),
    ("GET", r"/api/people", api_people),
    ("GET", r"/api/people/(\d+)", api_person),
    ("GET", r"/face/(\d+)", serve_face),
    ("GET", r"/api/places", api_places),
    ("GET", r"/api/places/find", api_places_find),
    ("GET", r"/api/places/near", api_places_near),
    ("GET", r"/api/pins", api_pins),
    ("POST", r"/api/pins", phone_pin_add),
    ("POST", r"/api/pins/(\d+)", phone_pin_change),
    ("DELETE", r"/api/pins/(\d+)", phone_pin_remove),
    ("GET", r"/api/travel", api_travel),
    ("POST", r"/api/travel/home", phone_travel_home),
    ("GET", r"/api/events", api_events),
    ("GET", r"/api/events/(\d{4}-\d{2}-\d{2}-[0-9a-f]{8})", api_event),
    ("POST", r"/api/events/(\d{4}-\d{2}-\d{2}-[0-9a-f]{8})", phone_event_change),
    ("POST", r"/api/events/(\d{4}-\d{2}-\d{2}-[0-9a-f]{8})/album", phone_event_album),
    ("GET", rf"/api/burst/{HEX}", api_burst),
    ("POST", rf"/api/best/{HEX}", phone_best),
    ("GET", r"/api/albums", api_albums),
    ("GET", r"/api/sort", phone_sort),
    ("GET", r"/api/sort/runs/(\d+)", api_sort_run_detail),
    ("POST", r"/api/sort/runs/(\d+)/undo", phone_sort_undo),
    ("POST", r"/api/sort/runs/(\d+)/redo", phone_sort_redo),
    ("GET", r"/api/ask", api_ask_state),
    ("POST", r"/api/ask", api_ask),        # only reads the library, like the rest
]
