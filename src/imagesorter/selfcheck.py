"""`ImageSorter --check`: start the app without a window and test it end to end.

Used by the Windows build on GitHub Actions to prove that the packaged exe
works: the page loads, ExifTool and FFmpeg run, and a small sample folder
(a photo, a video and a picture with text) gets indexed with dates, previews
and the text in the picture, and the bundled place names and world map load.
With --smart it also downloads the search and face models (or uses
IMAGESORTER_MODELS), checks that smart search finds things and that a face is
found in a sample portrait, and that what is said in a sample video is written
down and found (Whisper small and CLAP), and that the sample videos are
described and the description is found (Qwen3.5 2B without a graphics card).
The result is written to check.json in the data folder.
"""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from imagesorter import __version__, tools

log = logging.getLogger(__name__)
SAMPLE_SPEECH = Path(__file__).parent / "data" / "sample_speech.ogg"


class Report:
    def __init__(self) -> None:
        self.steps: list[dict] = []

    def add(self, name: str, ok: bool | None, detail: str = "") -> bool:
        """ok=None means skipped (not needed in this setup)."""
        self.steps.append({"step": name, "result": {True: "ok", False: "FAILED", None: "skipped"}[ok], "detail": detail})
        log.info("self-check %s: %s %s", name, self.steps[-1]["result"], detail)
        return ok is not False

    @property
    def ok(self) -> bool:
        return all(s["result"] != "FAILED" for s in self.steps)

    def save(self, path: Path) -> None:
        data = {"ok": self.ok, "version": __version__, "frozen": bool(getattr(sys, "frozen", False)), "steps": self.steps}
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def _run(cmd: list[str], timeout: float = 60) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=timeout, creationflags=tools.CREATE_NO_WINDOW,
    )


class _Client:
    def __init__(self, server) -> None:
        self.base = f"http://127.0.0.1:{server.port}"
        self.token = server.token

    def get(self, path: str, raw: bool = False):
        req = urllib.request.Request(self.base + path, headers={"X-Token": self.token})
        with urllib.request.urlopen(req, timeout=20) as r:
            body = r.read()
            return (body, r.headers) if raw else json.loads(body)

    def post(self, path: str, body: dict | bytes, method: str = "POST"):
        req = urllib.request.Request(
            self.base + path, method=method, data=body if isinstance(body, bytes) else json.dumps(body).encode(),
            headers={"X-Token": self.token, "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")


SAMPLE_TEXT = "Rechnung 4711"


def text_picture(text: str = SAMPLE_TEXT):
    """A screenshot-like picture with large, clear words."""
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", (1080, 600), "white")
    try:
        font = ImageFont.load_default(size=96)
    except TypeError:  # very old Pillow
        font = ImageFont.load_default()
    ImageDraw.Draw(img).text((60, 230), text, fill="black", font=font)
    return img


def _make_samples(folder: Path, ffmpeg: str | None) -> list[str]:
    from PIL import Image

    folder.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", (1200, 900), (40, 120, 200))
    exif = Image.Exif()
    exif[0x0110] = "Self-check camera"  # Model
    exif.get_ifd(0x8769)[0x9003] = "2024:05:01 12:30:45"  # DateTimeOriginal
    img.save(folder / "IMG_20240501_123045.jpg", exif=exif, quality=85)
    text_picture().save(folder / "Screenshot_20240503-101500.png")
    made = ["photo", "text picture"]
    if ffmpeg:
        out = folder / "VID_20240502_080000.mp4"
        r = _run([ffmpeg, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=10",
                  "-t", "2", "-c:v", "mpeg4", str(out)])
        if r.returncode == 0 and out.exists():
            made.append("video")
        # Someone speaking (from second 2), then beeps (from second 20): for the speech and sounds check.
        talk = folder / "VID_20240504_090000.mp4"
        r = _run([ffmpeg, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=2",
                  "-i", str(SAMPLE_SPEECH), "-f", "lavfi", "-i", "sine=frequency=1000:duration=12",
                  "-filter_complex", ("[1:a]aresample=48000,adelay=2000:all=1,apad=whole_dur=20[s];"
                                      "[2:a]aresample=48000,volume='if(lt(mod(t,1),0.3),0.3,0)':eval=frame[b];"
                                      "[s][b]concat=n=2:v=0:a=1[a]"),
                  "-map", "0:v", "-map", "[a]", "-t", "32", "-c:v", "mpeg4", "-c:a", "aac", str(talk)])
        if r.returncode == 0 and talk.exists():
            made.append("video with speech")
    return made


def _file_name(client: _Client, item: dict) -> str:
    files = client.get(f"/api/media/{item['id']}").get("files") or [{"path": ""}]
    return Path(files[0]["path"]).name


def _wait_idle(server, timeout: float) -> dict:
    end = time.time() + timeout
    time.sleep(0.3)
    while server.indexer.is_running() and time.time() < end:
        time.sleep(0.25)
    return server.indexer.snapshot()


def run(server, data_dir: Path, timeout: float = 180, smart: bool = False) -> Report:
    rep = Report()
    client = _Client(server)
    frozen = bool(getattr(sys, "frozen", False))

    # 1. the page and the API answer
    try:
        page = urllib.request.urlopen(client.base + "/", timeout=10).read()
        rep.add("page", b"ImageSorter" in page)
        state = client.get("/api/state")
        rep.add("api", state.get("version") == __version__, f"version {state.get('version')}")
    except Exception as e:  # noqa: BLE001 - everything after needs the server
        rep.add("api", False, repr(e))
        return rep
    setup = state["setup"]

    # 2. helper programs
    ffmpeg = setup.get("ffmpeg")
    if ffmpeg:
        r = _run([ffmpeg, "-version"])
        first = (r.stdout.splitlines() or [""])[0]
        rep.add("ffmpeg", r.returncode == 0, f"{ffmpeg} | {first}")
    else:
        rep.add("ffmpeg", False, "not found")
    exiftool = setup.get("exiftool")
    if exiftool:
        r = _run([exiftool, "-ver"])
        rep.add("exiftool", r.returncode == 0, f"{exiftool} | {r.stdout.strip()} {r.stderr.strip()[:200]}")
    else:
        rep.add("exiftool", False if frozen else None, "not found (the packaged app must include it)")

    # 3. libraries with native parts
    try:
        import pi_heif

        info = pi_heif.libheif_info()
        rep.add("heic", True, f"libheif {info.get('libheif', '?')}")
    except Exception as e:  # noqa: BLE001
        rep.add("heic", False, repr(e))
    try:
        from PIL import features

        rep.add("webp", bool(features.check("webp")))
    except Exception as e:  # noqa: BLE001
        rep.add("webp", False, repr(e))
    if frozen and sys.platform == "win32":     # the tray icon of Start with Windows
        try:
            import pystray

            rep.add("tray", pystray.Icon.__module__.endswith("_win32"), pystray.Icon.__module__)
        except Exception as e:  # noqa: BLE001
            rep.add("tray", False, repr(e))

    # 4. index a small sample folder like a user would
    samples = Path(tempfile.mkdtemp(prefix="imagesorter-sample-"))
    try:
        made = _make_samples(samples / "Phone" / "DCIM" / "Camera", ffmpeg)
        status, body = client.post("/api/roots", {"path": str(samples / "Phone")})
        if not rep.add("add folder", status == 200, json.dumps(body)[:300]):
            return rep
        snap = _wait_idle(server, timeout)
        failed = {k: v["failed"] for k, v in snap["summary"].items() if isinstance(v, dict) and v.get("failed")}
        rep.add("indexing", not snap["running"] and not snap["problems"] and not failed,
                json.dumps({"summary": snap["summary"], "problems": snap["problems"][:5],
                            "skipped": snap["skipped_steps"],
                            "errors": {k: _step_errors(server, k) for k in failed}})[:1200])

        media = client.get("/api/media?limit=10")
        items = media.get("items", [])
        rep.add("library", media.get("total") == len(made), f"{media.get('total')} items, expected {len(made)} ({', '.join(made)})")
        rep.add("previews", bool(items) and all(i.get("thumb") for i in items),
                ", ".join(f"{i['kind']}:{'yes' if i.get('thumb') else 'no'}" for i in items))
        for i in items:
            body, headers = client.get(f"/thumb/{i['id']}", raw=True)
            rep.add(f"preview file ({i['kind']})", body[:4] == b"RIFF" and headers.get("Content-Type") == "image/webp",
                    f"{len(body)} bytes")
        photo = next((i for i in items if _file_name(client, i) == "IMG_20240501_123045.jpg"), None)
        rep.add("camera photo", photo is not None)
        if photo:
            taken = str(photo.get("taken") or "")
            rep.add("photo date", taken.startswith("2024-05-01"), f"{taken} ({photo.get('time_source')})")
            if exiftool:
                detail = client.get(f"/api/media/{photo['id']}")
                rep.add("camera name", detail.get("model") == "Self-check camera", str(detail.get("model")))
        _check_text(rep, server, client, snap, frozen)
        _check_places(rep, client)
        _check_gps_log(rep, client)
        _check_language(rep, client)
        _check_claude(rep, client, data_dir)
        if "video" in made:
            _check_kept_frames(rep, server, client, timeout)
        _check_phone(rep, server, client)
        _check_collect(rep, client, items)
        if smart:
            _check_smart(rep, server, client, data_dir, timeout, photo["id"] if photo else None)
            _check_faces(rep, server, client, data_dir, timeout)
            if "video with speech" in made:
                _check_audio(rep, server, client, data_dir, timeout)
            if "video" in made:
                _check_understand(rep, server, client, data_dir)
    except Exception as e:  # noqa: BLE001
        log.exception("self-check failed")
        rep.add("sample folder", False, repr(e))
    finally:
        server.indexer.stop(wait=10)
        shutil.rmtree(samples, ignore_errors=True)
    return rep


def _check_collect(rep: Report, client: _Client, items: list[dict]) -> None:
    """Favourites, an album, the backup file and Clean up answer."""
    ids = [i["id"] for i in items]
    status, made = client.post("/api/albums", {"name": "Self-check", "ids": ids[:2]})
    client.post("/api/favorite", {"ids": ids[:1], "on": True})
    fav = client.get("/api/media?fav=1")
    in_album = client.get(f"/api/media?album={made.get('id')}")
    rep.add("albums", status == 200 and fav.get("total") == 1 and in_album.get("total") == min(2, len(ids)),
            f"{status} fav={fav.get('total')} album={in_album.get('total')}")
    backup = client.get("/api/backup")
    rep.add("backup", backup.get("favorites") == 1 and backup.get("albums") == 1, json.dumps(backup)[:300])
    cleanup = client.get("/api/cleanup?kind=series")
    rep.add("clean up", "counts" in cleanup and cleanup.get("hashed", 0) >= 1, json.dumps(cleanup.get("counts")))
    made = client.get("/api/facets").get("made") or {}
    rep.add("kinds", made.get("screenshot", 0) >= 1, json.dumps(made))
    space = client.get("/api/space")
    rep.add("downloads and space", (space.get("space") or {}).get("total", 0) > 0,
            f"index {(space.get('space') or {}).get('total')} B, winget {space.get('winget')}")


def _step_errors(server, stage: str) -> list[str]:
    with server.db() as conn:
        return [r[0] for r in conn.execute(
            "SELECT error FROM stage_state WHERE stage=? AND error IS NOT NULL LIMIT 3", (stage,))]


def _check_text(rep: Report, server, client: _Client, snap: dict, frozen: bool) -> None:
    """Text in pictures: Windows OCR read the sample screenshot and its words are searchable."""
    from imagesorter.paths import IS_WINDOWS

    if not IS_WINDOWS:
        rep.add("text in pictures", None, "needs Windows")
        return
    try:
        from winrt.windows.graphics.imaging import SoftwareBitmap  # noqa: F401
        from winrt.windows.media.ocr import OcrEngine  # noqa: F401

        rep.add("windows ocr library", True)
    except Exception as e:  # noqa: BLE001
        rep.add("windows ocr library", False if frozen else None, repr(e))
        return
    off = next((s for s in snap.get("skipped_steps", []) if s["step"] == "text"), None)
    if off:
        # e.g. a Windows without any text-recognition language (some servers)
        rep.add("text in pictures", None, off["reason"])
        return
    found = client.get("/api/media?q=4711")
    items = found.get("items", [])
    read = client.get(f"/api/media/{items[0]['id']}").get("text") if items else None
    rep.add("text in pictures", found.get("total") == 1, f"read: {read!r} {_step_errors(server, 'text')}")


def _check_smart(rep: Report, server, client: _Client, data_dir: Path, timeout: float, photo_id: str | None) -> None:
    """Smart search: runtime, graphics card, model download, and a real search."""
    import numpy as np

    from imagesorter.ai import models as ai_models
    from imagesorter.ai import runtime
    from imagesorter.paths import IS_WINDOWS

    try:
        ort = runtime._ort()
        providers = ort.get_available_providers()
        rep.add("onnxruntime", True, f"{ort.__version__}: {', '.join(providers)}")
    except Exception as e:  # noqa: BLE001
        rep.add("onnxruntime", False, repr(e))
        return
    gpu = runtime.best_gpu_name()
    rep.add("directml", (runtime.DML in providers) if IS_WINDOWS else None,
            f"display adapters: {', '.join(runtime.gpu_names()) or 'none found'}; graphics card to use: {gpu or 'none'}")

    spec = ai_models.STANDARD
    started = time.time()
    try:
        if not ai_models.is_ready(data_dir, spec):
            ai_models.Downloader(data_dir).download(spec)
        rep.add("model", ai_models.is_ready(data_dir, spec),
                f"{spec.id} in {ai_models.model_dir(data_dir, spec)} ({time.time() - started:.0f} s)")
    except Exception as e:  # noqa: BLE001
        rep.add("model", False, f"download failed: {e!r}")
        return

    from PIL import Image

    emb = runtime.get_embedder(data_dir, spec, gpu=True)
    started = time.time()
    pics = [Image.new("RGB", (400, 300), (220, 30, 30)), Image.new("RGB", (400, 300), (30, 60, 220)), text_picture()]
    img = emb.embed_images(pics)
    first = time.time() - started
    started = time.time()
    emb.embed_images(pics * 11)
    per_picture = (time.time() - started) / 33
    txt = emb.embed_texts(["a red picture", "a blue picture", f"a screenshot that says {SAMPLE_TEXT}"])
    s = txt @ img.T
    ok = bool(np.all(np.argmax(s, axis=1) == [0, 1, 2]))
    rep.add("picture model", ok,
            f"runs on {emb.device} ({gpu or 'no graphics card'}); loading {first:.1f} s, "
            f"{per_picture * 1000:.0f} ms per picture; scores {[[round(float(x), 3) for x in row] for row in s]}")

    # DirectML on whatever adapter there is, compared with the result above. It
    # must work when there is a graphics card; on a machine without one (like
    # the build server) it is tried anyway and only reported.
    if IS_WINDOWS and runtime.DML in providers:
        try:
            dml = runtime.Embedder(spec, ai_models.model_dir(data_dir, spec), gpu=True, force_gpu=True)
            started = time.time()
            vec = dml.embed_images(pics)
            dml.embed_images(pics * 11)
            took = (time.time() - started) / 36
            same = float(np.min(np.sum(vec * img, axis=1)))
            ok = dml.device == "gpu" and same > 0.99
            detail = (f"on {dml.device}, {took * 1000:.0f} ms per picture, agreement {same:.4f}"
                      + (f"; {runtime.last_gpu_error}" if dml.device != "gpu" else ""))
            dml.close()
        except Exception as e:  # noqa: BLE001
            ok, detail = False, repr(e)
        rep.add("directml model", ok if ok or gpu else None, detail[:600])

    status, body = client.post("/api/search/model", {"model": spec.id})
    if not rep.add("turn on smart search", status == 200 and body.get("status") == "ready", json.dumps(body)):
        return
    snap = _wait_idle(server, timeout)
    state = client.get("/api/state")["search"]
    rep.add("understanding pictures", state["ready"] and state["items_done"] == state["items_total"] > 0
            and not snap["problems"],
            f"{state['items_done']} of {state['items_total']}; {snap['problems'][:3]} {_step_errors(server, 'visual')}")
    found = client.get("/api/media?q=" + urllib.parse.quote("a blue picture"))
    items = found.get("items", [])
    rep.add("smart search", found.get("mode") == "ranked" and bool(items) and items[0]["kind"] == "photo"
            and items[0]["id"] == photo_id,
            json.dumps([{k: i.get(k) for k in ("kind", "score", "why")} for i in items[:3]]))


def _check_claude(rep: Report, client: _Client, data_dir: Path) -> None:
    """Claude's tools with their switches, and the MCP server as Claude Desktop starts it."""
    from imagesorter import claude

    def tool(name: str, **args) -> dict:
        return client.post("/api/claude/try", {"tool": name, "arguments": args})[1]

    off = tool("search", query="IMG_20240501")
    rep.add("claude off", off.get("isError") is True, off.get("content", [{}])[0].get("text", "")[:120])
    client.post("/api/claude/settings", {"enabled": True})
    found = tool("search", query="IMG_20240501")
    try:
        items = json.loads(found["content"][0]["text"])["items"]
    except (KeyError, IndexError, ValueError):
        items = []
    rep.add("claude search", any(i.get("file") == "IMG_20240501_123045.jpg" for i in items), json.dumps(found)[:300])
    if items:
        no = tool("get_picture", id=items[0]["id"])
        client.post("/api/claude/settings", {"pictures": True, "blur": False})
        yes = tool("get_picture", id=items[0]["id"])
        pic = (yes.get("content") or [{}, {}])[-1]
        rep.add("claude pictures", no.get("isError") is True and not yes.get("isError") and
                pic.get("mimeType") == "image/jpeg" and len(pic.get("data", "")) > 1000,
                f"off: {no.get('isError')}, on: {len(pic.get('data', ''))} base64 chars")
        client.post("/api/claude/settings", {"pictures": False})

    entry = claude.bridge_command(data_dir)
    msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize",
             "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "self-check"}}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "library_overview", "arguments": {}}}]
    try:
        r = subprocess.run([entry["command"], *entry["args"]], input="\n".join(json.dumps(m) for m in msgs) + "\n",
                           capture_output=True, text=True, encoding="utf-8", timeout=120,
                           creationflags=tools.CREATE_NO_WINDOW)
        replies = {m.get("id"): m for m in map(json.loads, r.stdout.splitlines())}
        overview = json.loads(replies[3]["result"]["content"][0]["text"])
        ok = (replies[1]["result"]["protocolVersion"] == "2025-06-18"
              and len(replies[2]["result"]["tools"]) == len(claude.TOOLS) and overview["photos"] >= 1)
        rep.add("claude desktop server", ok, f"{Path(entry['command']).name}: {overview['photos']} photos, "
                                               f"{overview['videos']} videos")
    except Exception as e:  # noqa: BLE001
        rep.add("claude desktop server", False, f"{entry} | {e!r} | {locals().get('r') and r.stderr[-500:]}")


def _check_kept_frames(rep: Report, server, client: _Client, timeout: float) -> None:
    """'Keep video frames': frames of the sample video are kept next to the index, then deleted."""
    client.post("/api/claude/settings", {"frames": True})
    _wait_idle(server, timeout)
    kept = client.get("/api/claude").get("frames_kept", {})
    rep.add("kept video frames", kept.get("videos", 0) >= 1 and kept.get("bytes", 0) > 1000,
            f"{kept} {_step_errors(server, 'frames')}")
    client.post("/api/claude/frames/forget", {})
    client.post("/api/claude/settings", {"frames": False})


def _check_phone(rep: Report, server, client: _Client) -> None:
    """The phone page: its listener (here on 127.0.0.1, not on Tailscale), pairing with a QR code,
    and that a phone can search but not reach the rest of the API."""
    import socket

    from imagesorter import tailscale

    ts = tailscale.status(timeout=5)
    rep.add("tailscale", None if not ts.running else True,
            f"installed: {ts.installed}, running: {ts.running}, address: {ts.ip}" + (f" ({ts.error})" if ts.error else ""))
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    before = server.phone_host
    server.phone_host = "127.0.0.1"
    try:
        status, st = client.post("/api/phone/settings", {"enabled": True, "port": port})
        if not rep.add("phone page", status == 200 and st.get("url") == f"http://127.0.0.1:{port}/", json.dumps(st)[:300]):
            return
        _, pair = client.post("/api/phone/pair", {})
        base = st["url"].rstrip("/")

        def phone(method: str, path: str, body: dict | None = None, key: str | None = None):
            req = urllib.request.Request(base + path, method=method, data=json.dumps(body).encode() if body else None,
                                         headers={"Content-Type": "application/json", **({"X-Token": key} if key else {})})
            try:
                with urllib.request.urlopen(req, timeout=20) as r:
                    return r.status, r.read()
            except urllib.error.HTTPError as e:
                return e.code, e.read()

        page = phone("GET", "/")
        status, got = phone("POST", "/api/phone/pair", {"code": pair.get("code"), "name": "Self-check"})
        key = json.loads(got).get("key") if status == 200 else None
        media = phone("GET", "/api/media?limit=5", key=key)
        blocked = phone("GET", "/api/state", key=key)
        rep.add("phone pairing", str(pair.get("qr", "")).startswith("<svg") and page[0] == 200 and b"m.js" in page[1]
                and key is not None and media[0] == 200 and json.loads(media[1]).get("total", 0) >= 1 and blocked[0] == 404,
                f"page {page[0]}, pair {status}, search {media[0]}, rest of the API {blocked[0]}")
        if key and media[0] == 200:     # a star from the phone, taken off again
            ids = [json.loads(media[1])["items"][0]["id"]]
            on = phone("POST", "/api/favorite", {"ids": ids, "on": True}, key=key)[0]
            stars = client.get("/api/media?fav=1&limit=5").get("total")
            off = phone("POST", "/api/favorite", {"ids": ids, "on": False}, key=key)[0]
            rename = phone("POST", "/api/albums/1", {"name": "x"}, key=key)[0]
            rep.add("phone stars", on == 200 and off == 200 and stars == 1 and rename in (403, 404),
                    f"star {on} (starred: {stars}), unstar {off}, renaming an album {rename}")
        devices = client.get("/api/phone")["devices"]
        for d in devices:
            if d["name"] == "Self-check":
                urllib.request.urlopen(urllib.request.Request(f"{client.base}/api/phone/devices/{d['id']}", method="DELETE",
                                                              headers={"X-Token": client.token}), timeout=10).read()
    finally:
        client.post("/api/phone/settings", {"enabled": False})
        server.phone_host = before


SAMPLE_GPX = b"""<?xml version="1.0"?><gpx version="1.1" creator="self-check" xmlns="http://www.topografix.com/GPX/1/1">
<trk><trkseg><trkpt lat="48.1372" lon="11.5756"><time>2024-07-01T10:00:00Z</time></trkpt></trkseg></trk></gpx>"""


def _check_gps_log(rep: Report, client: _Client) -> None:
    """A GPS log: read, and its point's local time from the town's time zone (tzdata in the app)."""
    status, got = client.post("/api/gps-logs?name=self-check.gpx", SAMPLE_GPX)
    rep.add("gps log", status == 200 and got.get("points") == 1 and got.get("first") == "2024-07-01T12:00:00",
            f"{status}: {got.get('points')} point, local time {got.get('first')} (Munich in summer is 12:00)"
            if status == 200 else json.dumps(got)[:300])
    if status == 200:
        client.post(f"/api/gps-logs/{got['id']}", b"", method="DELETE")


def _check_language(rep: Report, client: _Client) -> None:
    """The texts of every language and the theme are served with the page."""
    try:
        page, _ = client.get("/", raw=True)
        i18n, _ = client.get("/ui/i18n.js", raw=True)
        ok, sizes = b"data-lang-pref=" in page and b"function tr(" in i18n, []
        for lang in ("de", "fr", "es", "it", "nl"):
            js, _ = client.get(f"/ui/{lang}.js", raw=True)
            ok = ok and f"window.UI_{lang.upper()}".encode() in js
            sizes.append(f"{lang} {len(js) // 1024} KB")
        rep.add("languages", ok, "texts: " + ", ".join(sizes))
    except Exception as e:  # noqa: BLE001
        rep.add("languages", False, repr(e))


def _check_places(rep: Report, client: _Client) -> None:
    """Place names: the bundled town list loads and finds a town; the world map is there."""
    from imagesorter import places

    try:
        started = time.time()
        gaz = places.gazetteer()
        town = gaz.nearest(48.137, 11.575)
        rep.add("place names", town is not None and town.cc == "DE" and "München" in (town.name, *town.other),
                f"{len(gaz.places)} towns loaded in {time.time() - started:.1f} s; 48.137,11.575 is "
                f"{town.name if town else None}, {gaz.country_name(town.cc) if town else None}")
    except Exception as e:  # noqa: BLE001
        rep.add("place names", False, repr(e))
    try:
        world = client.get("/ui/world.json")
        rep.add("world map", bool(world.get("land")) and bool(world.get("borders")),
                f"{len(world.get('land', []))} land shapes, {len(world.get('borders', []))} borders")
    except Exception as e:  # noqa: BLE001
        rep.add("world map", False, repr(e))


def _check_faces(rep: Report, server, client: _Client, data_dir: Path, timeout: float) -> None:
    """People: download the face models, find the face in the sample portrait, run the faces step."""
    from PIL import Image

    from imagesorter.ai import faces as ai_faces
    from imagesorter.ai import models as ai_models

    spec = ai_faces.FACES
    started = time.time()
    try:
        if not ai_models.is_ready(data_dir, spec):
            ai_models.Downloader(data_dir).download(spec)
        rep.add("face models", ai_models.is_ready(data_dir, spec),
                f"{spec.id} in {ai_models.model_dir(data_dir, spec)} ({time.time() - started:.0f} s)")
    except Exception as e:  # noqa: BLE001
        rep.add("face models", False, f"download failed: {e!r}")
        return
    try:
        model = ai_faces.get_model(ai_models.model_dir(data_dir, spec))
        with Image.open(Path(__file__).parent / "data" / "sample_face.jpg") as im:
            img = im.convert("RGB")
        started = time.time()
        found = model.detect(img)
        vecs = model.vectors(img, found)
        took = time.time() - started
        ok = len(found) == 1 and vecs.shape == (1, 128) and found[0].score > 0.9
        rep.add("finding faces", ok, f"{len(found)} face(s) in the sample portrait in {took * 1000:.0f} ms; "
                f"scores {[round(f.score, 3) for f in found]}")
    except Exception as e:  # noqa: BLE001
        rep.add("finding faces", False, repr(e))
        return
    status, body = client.post("/api/people/enable", {"on": True})
    if not rep.add("turn on people", status == 200 and body.get("status") == "on", json.dumps(body)):
        return
    snap = _wait_idle(server, timeout)
    state = client.get("/api/people")
    rep.add("faces step", state["items_done"] == state["items_total"] > 0 and not snap["problems"],
            f"{state['items_done']} of {state['items_total']} looked at, {state['faces']} faces; "
            f"{snap['problems'][:3]} {_step_errors(server, 'faces')}")


def _check_audio(rep: Report, server, client: _Client, data_dir: Path, timeout: float) -> None:
    """Speech and sounds: download Whisper small and CLAP, write down the sample video, search it."""
    from imagesorter.ai import models as ai_models
    from imagesorter.ai import sounds as ai_sounds
    from imagesorter.ai import speech as ai_speech

    specs = (ai_speech.SMALL, ai_sounds.CLAP)
    started = time.time()
    try:
        for spec in specs:
            if not ai_models.is_ready(data_dir, spec):
                ai_models.Downloader(data_dir).download(spec)
        rep.add("speech and sound models", all(ai_models.is_ready(data_dir, s) for s in specs),
                f"{', '.join(s.id for s in specs)} ({time.time() - started:.0f} s)")
    except Exception as e:  # noqa: BLE001
        rep.add("speech and sound models", False, f"download failed: {e!r}")
        return
    client.post("/api/audio/model", {"model": ai_speech.SMALL.id})
    status, body = client.post("/api/audio/enable", {"on": True})
    if not rep.add("turn on speech and sounds", status == 200 and body.get("status") == "on", json.dumps(body)):
        return
    started = time.time()
    snap = _wait_idle(server, timeout)
    st = client.get("/api/state")["audio"]
    rep.add("speech and sounds steps",
            st["speech_done"] == st["speech_total"] > 0 and st["sounds_done"] == st["sounds_total"] > 0 and not snap["problems"],
            f"{st['speech_done']} of {st['speech_total']} videos written down, {st['lines']} lines, "
            f"{st['sounds_done']} listened to, in {time.time() - started:.0f} s; "
            f"{snap['problems'][:3]} {_step_errors(server, 'speech')} {_step_errors(server, 'sounds')}")
    q = urllib.parse.quote("apostle of the middle classes")
    items = client.get(f"/api/media?q={q}").get("items", [])
    top = items[0] if items else {}
    rep.add("search what is said", "said" in top.get("why", []) and 1.0 <= (top.get("at") or 0) <= 4.0,
            f"{top.get('said')!r} at {top.get('at')}")
    items = client.get("/api/media?q=beeping").get("items", [])
    heard = [i for i in items if "sound" in i.get("why", [])]
    rep.add("search what is heard", len(heard) == 1 and (heard[0].get("at") or 0) >= 20,
            f"{len(heard)} video(s), at {[i.get('at') for i in heard]}")


def _check_understand(rep: Report, server, client: _Client, data_dir: Path, timeout: float = 1200) -> None:
    """Describing videos: download the model for this PC, describe the sample videos, find them by their tags and words."""
    from imagesorter.ai import models as ai_models
    from imagesorter.stages import understand as understand_stage

    with server.db() as conn:
        spec = understand_stage.model(conn)     # the one for this PC: Qwen3.5 on a test machine
    started = time.time()
    try:
        if not ai_models.is_ready(data_dir, spec):
            ai_models.Downloader(data_dir).download(spec)
        rep.add("describing model", ai_models.is_ready(data_dir, spec), f"{spec.id} ({time.time() - started:.0f} s)")
    except Exception as e:  # noqa: BLE001
        rep.add("describing model", False, f"download failed: {e!r}")
        return
    client.post("/api/understand/photos", {"on": False})    # photos take long on a processor
    status, body = client.post("/api/understand/enable", {"on": True})
    if not rep.add("turn on describing", status == 200 and body.get("status") == "on", json.dumps(body)):
        return
    started = time.time()
    snap = _wait_idle(server, timeout)
    st = client.get("/api/state")["understand"]
    rep.add("describing step", st["done"] == st["total"] > 0 and st["described"] >= 1 and not snap["problems"],
            f"{st['done']} of {st['total']} described, {st['tags']} tags, in {time.time() - started:.0f} s; "
            f"{snap['problems'][:3]} {_step_errors(server, 'understand')}")
    videos = [i for i in client.get("/api/media?kind=video").get("items", [])]
    described = [(i, client.get(f"/api/media/{i['id']}").get("understood")) for i in videos]
    described = [(i, u) for i, u in described if u and u.get("summary")]
    rep.add("video descriptions", len(described) == len(videos) > 0,
            " | ".join(f"{u['summary']} [{', '.join(u['tags'])}]" for _, u in described)[:600])
    if not described:
        return
    item, u = described[0]
    if u["tags"]:
        found = client.get(f"/api/media?tag={urllib.parse.quote(u['tags'][0])}").get("items", [])
        rep.add("filter by tag", any(i["id"] == item["id"] for i in found), f"{u['tags'][0]!r}: {len(found)} item(s)")
    words = [w for w in u["summary"].replace(".", " ").replace(",", " ").split() if len(w) > 4][:3]
    found = client.get(f"/api/media?q={urllib.parse.quote(' '.join(words))}").get("items", [])
    hit = next((i for i in found if i["id"] == item["id"]), {})
    rep.add("search what is seen", "seen" in hit.get("why", []), f"{' '.join(words)!r}: {hit.get('why')} {hit.get('seen')!r}")
    _check_ask(rep, client, item, u)


def _check_ask(rep: Report, client: _Client, item: dict, u: dict) -> None:
    """Ask on this PC with the real model: a question about a sample video finds it and gets an answer."""
    what = u["tags"][0] if u["tags"] else u["summary"].split(".")[0][:40]
    question = f"Which video shows {what}?"
    req = urllib.request.Request(client.base + "/api/ask", method="POST", data=json.dumps({"question": question}).encode(),
                                 headers={"X-Token": client.token, "Content-Type": "application/json"})
    started = time.time()
    try:
        with urllib.request.urlopen(req, timeout=600) as r:
            res = json.loads(r.read())
    except Exception as e:  # noqa: BLE001
        rep.add("ask on this PC", False, f"{question!r}: {e!r}")
        return
    rep.add("ask on this PC", bool(res.get("answer")) and any(i["id"] == item["id"] for i in res.get("items", [])),
            f"{question!r} -> {res.get('plan')} -> {res.get('answer', '')[:200]!r} "
            f"({len(res.get('items', []))} items, {time.time() - started:.0f} s)")
