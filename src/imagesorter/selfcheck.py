"""`ImageSorter --check`: start the app without a window and test it end to end.

Used by the Windows build on GitHub Actions to prove that the packaged exe
works: the page loads, ExifTool and FFmpeg run, and a small sample folder
(one photo, one video) gets indexed with dates and previews. The result is
written to check.json in the data folder.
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
import urllib.request
from pathlib import Path

from imagesorter import __version__, tools

log = logging.getLogger(__name__)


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

    def post(self, path: str, body: dict):
        req = urllib.request.Request(
            self.base + path, method="POST", data=json.dumps(body).encode(),
            headers={"X-Token": self.token, "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")


def _make_samples(folder: Path, ffmpeg: str | None) -> list[str]:
    from PIL import Image

    folder.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", (1200, 900), (40, 120, 200))
    exif = Image.Exif()
    exif[0x0110] = "Self-check camera"  # Model
    exif.get_ifd(0x8769)[0x9003] = "2024:05:01 12:30:45"  # DateTimeOriginal
    img.save(folder / "IMG_20240501_123045.jpg", exif=exif, quality=85)
    made = ["photo"]
    if ffmpeg:
        out = folder / "VID_20240502_080000.mp4"
        r = _run([ffmpeg, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=10",
                  "-t", "2", "-c:v", "mpeg4", str(out)])
        if r.returncode == 0 and out.exists():
            made.append("video")
    return made


def run(server, data_dir: Path, timeout: float = 180) -> Report:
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

    # 4. index a small sample folder like a user would
    samples = Path(tempfile.mkdtemp(prefix="imagesorter-sample-"))
    try:
        made = _make_samples(samples / "Phone" / "DCIM" / "Camera", ffmpeg)
        status, body = client.post("/api/roots", {"path": str(samples / "Phone")})
        if not rep.add("add folder", status == 200, json.dumps(body)[:300]):
            return rep
        end = time.time() + timeout
        time.sleep(0.3)
        while server.indexer.is_running() and time.time() < end:
            time.sleep(0.25)
        snap = server.indexer.snapshot()
        rep.add("indexing", not snap["running"] and not snap["problems"],
                json.dumps({"summary": snap["summary"], "problems": snap["problems"][:5],
                            "skipped": snap["skipped_steps"]})[:600])

        media = client.get("/api/media?limit=10")
        items = media.get("items", [])
        rep.add("library", media.get("total") == len(made), f"{media.get('total')} items, expected {len(made)} ({', '.join(made)})")
        rep.add("previews", bool(items) and all(i.get("thumb") for i in items),
                ", ".join(f"{i['kind']}:{'yes' if i.get('thumb') else 'no'}" for i in items))
        for i in items:
            body, headers = client.get(f"/thumb/{i['id']}", raw=True)
            rep.add(f"preview file ({i['kind']})", body[:4] == b"RIFF" and headers.get("Content-Type") == "image/webp",
                    f"{len(body)} bytes")
        photo = next((i for i in items if i["kind"] == "photo"), None)
        if photo:
            taken = str(photo.get("taken") or "")
            rep.add("photo date", taken.startswith("2024-05-01"), f"{taken} ({photo.get('time_source')})")
            if exiftool:
                detail = client.get(f"/api/media/{photo['id']}")
                rep.add("camera name", detail.get("model") == "Self-check camera", str(detail.get("model")))
    except Exception as e:  # noqa: BLE001
        log.exception("self-check failed")
        rep.add("sample folder", False, repr(e))
    finally:
        server.indexer.stop(wait=10)
        shutil.rmtree(samples, ignore_errors=True)
    return rep
