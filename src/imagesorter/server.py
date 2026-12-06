"""Local web server behind the app window.

Listens on 127.0.0.1 only, on a random port, and every API call must carry
the session token the window was opened with. Nothing is reachable from the
network.
"""

from __future__ import annotations

import json
import logging
import mimetypes
import os
import queue
import re
import secrets
import subprocess
import sys
import threading
import time
import webbrowser
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from imagesorter import __version__, tools
from imagesorter.db import connect, get_setting, set_setting, transaction
from imagesorter.imaging import BROWSER_IMAGE_EXTS, open_photo, save_webp
from imagesorter.indexer import Indexer
from imagesorter.paths import IS_WINDOWS, join_rel, long_path, rel_key
from imagesorter.scanner import add_root, remove_root
from imagesorter.stages.thumbs import thumb_path
from imagesorter.volumes import default_resolver, describe, refresh_volumes

log = logging.getLogger(__name__)

UI_DIR = Path(__file__).parent / "ui"
PREVIEW_PX = 1600
HEX = r"([0-9a-f]{32})"
VIDEO_MIME = {".mts": "video/mp2t", ".m2ts": "video/mp2t", ".mkv": "video/x-matroska", ".3gp": "video/3gpp"}
BOOL_SETTINGS = ("honor_nomedia", "skip_cloud_only")


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def _like(term: str) -> str:
    return "%" + term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


class AppServer:
    def __init__(self, data_dir: Path, resolver_factory=default_resolver, host: str = "127.0.0.1", port: int = 0):
        self.data_dir = Path(data_dir)
        self.db_path = self.data_dir / "index.sqlite"
        connect(self.db_path).close()  # create / upgrade once
        self.resolver_factory = resolver_factory
        self.token = secrets.token_urlsafe(18)
        self.indexer = Indexer(self.db_path, resolver_factory)
        self.setup = {"installing": False, "message": None}
        self._pool: queue.LifoQueue = queue.LifoQueue()
        self._volumes_checked = 0.0
        self._volumes_lock = threading.Lock()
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

    def stop(self) -> None:
        self.indexer.stop(wait=10)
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
        rows = conn.execute(
            "SELECT f.rel_path, f.status, v.label, v.last_mount, v.is_online, v.fs FROM files f"
            " JOIN volumes v USING (volume_id) WHERE f.content_id=? ORDER BY f.status='present' DESC, v.is_online DESC, f.file_id",
            (cid,),
        ).fetchall()
        files, primary = [], None
        for r in rows:
            full = join_rel(r["last_mount"] or "", r["rel_path"])
            online = bool(r["is_online"]) and r["status"] == "present"
            files.append({"path": full, "status": r["status"], "online": online, "drive": describe(r)})
            if primary is None and online:
                primary = full
        return primary, files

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


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "ImageSorter"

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
    def _dispatch(self, method: str) -> None:
        url = urlparse(self.path)
        self.query = {k: v[-1] for k, v in parse_qs(url.query).items()}
        try:
            host = (self.headers.get("Host") or "").lower()
            if host not in (f"127.0.0.1:{self.app.port}", f"localhost:{self.app.port}"):
                raise ApiError(403, "forbidden host")
            path = url.path
            if path == "/" or path.startswith("/ui/"):
                return self._static(path, method)
            token = self.headers.get("X-Token") or self.query.get("t")
            if not token or not secrets.compare_digest(token, self.app.token):
                raise ApiError(403, "missing or wrong token")
            for m, pattern, fn in ROUTES:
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
            log.exception("request failed: %s %s", method, self.path)
            self._json({"error": f"{type(e).__name__}: {e}"}, 500)

    def body(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        if not n:
            return {}
        try:
            data = json.loads(self.rfile.read(n).decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as e:
            raise ApiError(400, "invalid JSON") from e
        if not isinstance(data, dict):
            raise ApiError(400, "expected a JSON object")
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
        self._bytes(target.read_bytes(), ctype)

    def _file(self, path: str, ctype: str, cache: str = "private, max-age=3600") -> None:
        """Send a file, honouring Range requests so videos can seek."""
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


# -- API endpoints ------------------------------------------------------------

def api_state(h: _Handler) -> None:
    app = h.app
    app.refresh_volumes_soon()
    with app.db() as conn:
        lib = conn.execute(
            "SELECT COUNT(*) AS n, SUM(kind='photo') AS photos, SUM(kind='video') AS videos FROM media m"
            " WHERE EXISTS (SELECT 1 FROM files f WHERE f.content_id=m.content_id AND f.status='present')"
        ).fetchone()
        roots = conn.execute("SELECT COUNT(*) FROM roots").fetchone()[0]
        exiftool = tools.find_exiftool(get_setting(conn, "exiftool"))
        ffmpeg = tools.find_ffmpeg(get_setting(conn, "ffmpeg"))
    h._json({
        "version": __version__,
        "indexer": app.indexer.snapshot(),
        "setup": {
            "exiftool": exiftool, "ffmpeg": ffmpeg, "winget": tools.winget_available(),
            "installing": app.setup["installing"], "message": app.setup["message"],
            "windows": IS_WINDOWS,
        },
        "library": {"media": lib["n"] or 0, "photos": lib["photos"] or 0, "videos": lib["videos"] or 0, "roots": roots},
    })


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
    h.app.indexer.start()
    h._json({"ok": True})


def api_index_stop(h: _Handler) -> None:
    h.app.indexer.stop()
    h._json({"ok": True})


def _filters(q: dict) -> tuple[str, list]:
    where = ["EXISTS (SELECT 1 FROM files f WHERE f.content_id=m.content_id AND f.status='present')"]
    args: list = []
    kind = q.get("kind")
    if kind in ("photo", "video"):
        where.append("m.kind=?")
        args.append(kind)
    source = q.get("source")
    if source == "unknown":
        where.append("m.source_app IS NULL")
    elif source:
        where.append("m.source_app=?")
        args.append(source)
    else:
        where.append("(m.source_app IS NULL OR m.source_app<>'sticker')")
    year = q.get("year", "")
    if year == "unknown":
        where.append("m.taken_sort IS NULL")
    elif re.fullmatch(r"\d{4}", year):
        where.append("substr(m.taken_sort,1,4)=?")
        args.append(year)
    for term in (q.get("q") or "").split()[:8]:
        like = _like(term)
        where.append(
            "(EXISTS (SELECT 1 FROM files f WHERE f.content_id=m.content_id AND f.rel_path LIKE ? ESCAPE '\\')"
            " OR m.make LIKE ? ESCAPE '\\' OR m.model LIKE ? ESCAPE '\\' OR m.source_app LIKE ? ESCAPE '\\'"
            " OR m.taken_sort LIKE ? ESCAPE '\\')"
        )
        args += [like] * 5
    return " AND ".join(where), args


def api_media(h: _Handler) -> None:
    q = h.query
    offset = max(int(q.get("offset", 0) or 0), 0)
    limit = min(max(int(q.get("limit", 200) or 200), 1), 1000)
    where, args = _filters(q)
    with h.app.db() as conn:
        total = conn.execute(f"SELECT COUNT(*) FROM media m WHERE {where}", args).fetchone()[0]
        rows = conn.execute(
            f"""
            SELECT m.content_id, m.kind, m.taken_sort, m.time_source, m.source_app, m.width, m.height, m.duration_s,
                   EXISTS (SELECT 1 FROM files f JOIN volumes v USING (volume_id)
                            WHERE f.content_id=m.content_id AND f.status='present' AND v.is_online=1) AS online,
                   EXISTS (SELECT 1 FROM stage_state s
                            WHERE s.content_id=m.content_id AND s.stage='thumbs' AND s.status='done') AS thumb
              FROM media m WHERE {where}
             ORDER BY m.taken_sort IS NULL, m.taken_sort DESC, m.content_id
             LIMIT ? OFFSET ?
            """,
            [*args, limit, offset],
        ).fetchall()
    items = [
        {
            "id": r["content_id"].split(":", 1)[1], "kind": r["kind"], "taken": r["taken_sort"],
            "time_source": r["time_source"], "source": r["source_app"], "w": r["width"], "h": r["height"],
            "duration": r["duration_s"], "online": bool(r["online"]), "thumb": bool(r["thumb"]),
        }
        for r in rows
    ]
    h._json({"total": total, "offset": offset, "items": items})


def api_facets(h: _Handler) -> None:
    base = "EXISTS (SELECT 1 FROM files f WHERE f.content_id=m.content_id AND f.status='present')"
    with h.app.db() as conn:
        sources = conn.execute(
            f"SELECT COALESCE(source_app,'unknown') AS s, COUNT(*) AS n FROM media m WHERE {base} GROUP BY s ORDER BY n DESC"
        ).fetchall()
        years = conn.execute(
            f"SELECT COALESCE(substr(taken_sort,1,4),'unknown') AS y, COUNT(*) AS n FROM media m WHERE {base}"
            " GROUP BY y ORDER BY y DESC"
        ).fetchall()
    h._json({
        "sources": [{"key": r["s"], "count": r["n"]} for r in sources],
        "years": [{"key": r["y"], "count": r["n"]} for r in years],
    })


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
        "time_source": m["time_source"], "gps": gps, "make": m["make"], "model": m["model"],
        "width": m["width"], "height": m["height"], "duration": m["duration_s"], "mime": m["mime"],
        "source": m["source_app"], "files": files, "preview": preview, "thumb": thumb,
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
        primary, _ = h.app.primary_path(conn, m["content_id"])
    if action == "map":
        if m["gps_lat"] is None:
            raise ApiError(400, "No location for this file.")
        lat, lon = m["gps_lat"], m["gps_lon"]
        webbrowser.open(f"https://www.openstreetmap.org/?mlat={lat}&mlon={lon}#map=15/{lat}/{lon}")
        return h._json({"ok": True})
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
    h._file(primary, ctype)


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


def api_settings(h: _Handler) -> None:
    with h.app.db() as conn:
        values = {k: (get_setting(conn, k) or "yes").lower() in ("1", "yes", "y", "true", "on") for k in BOOL_SETTINGS}
        values["exiftool"] = get_setting(conn, "exiftool") or ""
    values["data_dir"] = str(h.app.data_dir)
    h._json(values)


def api_set_setting(h: _Handler) -> None:
    body = h.body()
    key, value = body.get("key"), body.get("value")
    with h.app.db() as conn:
        if key in BOOL_SETTINGS:
            stored = "yes" if value else "no"
        elif key == "exiftool":
            stored = str(value or "").strip().strip('"')
            if stored and not os.path.isfile(stored):
                raise ApiError(400, "That file does not exist.")
        else:
            raise ApiError(400, "Unknown setting.")
        with transaction(conn):
            set_setting(conn, key, stored)
    h._json({"ok": True})


def api_install_exiftool(h: _Handler) -> None:
    if not tools.winget_available():
        raise ApiError(400, "Automatic install needs winget (Windows 10/11 App Installer).")
    h.app.install_exiftool()
    h._json({"ok": True})


ROUTES = [
    ("GET", r"/api/state", api_state),
    ("GET", r"/api/roots", api_roots),
    ("POST", r"/api/roots", api_add_root),
    ("DELETE", r"/api/roots/(\d+)", api_remove_root),
    ("POST", r"/api/index/start", api_index_start),
    ("POST", r"/api/index/stop", api_index_stop),
    ("GET", r"/api/media", api_media),
    ("GET", r"/api/facets", api_facets),
    ("GET", rf"/api/media/{HEX}", api_media_detail),
    ("POST", rf"/api/media/{HEX}/(open|reveal|map)", api_media_action),
    ("GET", r"/api/settings", api_settings),
    ("POST", r"/api/settings", api_set_setting),
    ("POST", r"/api/setup/exiftool", api_install_exiftool),
    ("GET", rf"/thumb/{HEX}", serve_thumb),
    ("GET", rf"/file/{HEX}", serve_file),
    ("GET", rf"/preview/{HEX}", serve_preview),
]
