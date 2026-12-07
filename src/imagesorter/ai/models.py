"""Search models: which files to download, where they live, and the downloader.

Files are pinned to one revision and checked with SHA-256, so every PC gets
exactly the model that was tested. Downloads resume after an interruption.

Measured on COCO photos (int8 = 8-bit, fp16 = half precision):
- vision fp16 gives the same results as full precision; vision int8 is
  noticeably worse, so it is not used.
- text int8 ranks the same as full precision and is half the size of fp16.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import shutil
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

HF = "https://huggingface.co"


@dataclass(frozen=True)
class ModelFile:
    name: str        # local file name
    path: str        # path in the repository
    size: int
    sha256: str
    repo: str | None = None       # when it comes from another repository than the model's
    revision: str | None = None


@dataclass(frozen=True)
class ModelSpec:
    id: str
    title: str
    blurb: str
    repo: str
    revision: str
    files: tuple[ModelFile, ...]
    image_size: int
    dim: int
    logit_scale: float   # exp(logit_scale) of the original model
    logit_bias: float
    text_length: int = 64
    gpu_only: bool = False

    @property
    def download_bytes(self) -> int:
        return sum(f.size for f in self.files)

    def cos_for(self, probability: float) -> float:
        """Cosine score at which SigLIP says 'this text matches this picture' with this probability."""
        return (math.log(probability / (1 - probability)) - self.logit_bias) / self.logit_scale

    @property
    def floor(self) -> float:
        """Below this score a result is not shown (about 1 in 5,000 that it really matches)."""
        return self.cos_for(2e-4)

    def url(self, f: ModelFile) -> str:
        return f"{HF}/{f.repo or self.repo}/resolve/{f.revision or self.revision}/{f.path}"


_TOKENIZER = ModelFile(
    "tokenizer.json", "tokenizer.json", 34363039,
    "cb9140fae3ac5122c972d37adf83e1248471a38147ad76f8215c8872c6fd8322",
)

STANDARD = ModelSpec(
    id="siglip2-base-256",
    title="Standard",
    blurb="Good for most libraries. Fast on any PC, faster with a graphics card.",
    repo="onnx-community/siglip2-base-patch16-256-ONNX",
    revision="d1114256522a37ffa257a0a58017348ab0058db2",
    files=(
        ModelFile("vision.onnx", "onnx/vision_model_fp16.onnx", 186131676,
                  "fe9ad8020a6d3d98d394c9be8f07064066135fc2f87ec11692de0b677c0ac4db"),
        ModelFile("text.onnx", "onnx/text_model_quantized.onnx", 283438275,
                  "6f59b39d880c413042314b79302b74d0dd93b273caf8fbfdb1eb2df61a7fefd4"),
        _TOKENIZER,
    ),
    image_size=256, dim=768, logit_scale=112.90117843150425, logit_bias=-16.77180290222168,
)

BEST = ModelSpec(
    id="siglip2-so400m-256",
    title="Best",
    blurb="Finds more, especially specific things. Needs a graphics card; indexing takes about 4 times longer.",
    repo="onnx-community/siglip2-so400m-patch16-256-ONNX",
    revision="7881d8f282cbd7cdeac1aca6bed493a36d58e713",
    files=(
        ModelFile("vision.onnx", "onnx/vision_model_fp16.onnx", 856359102,
                  "f700a9ffcaa976d663ffd8f3eaff249db42fc22cc70d2aa5e29cc4da5e42b5ad"),
        ModelFile("text.onnx", "onnx/text_model_quantized.onnx", 711126655,
                  "189f41c153c7a914b67ee3f8aff2b90d6deacf280a504284b4004257cebf9066"),
        _TOKENIZER,
    ),
    image_size=256, dim=1152, logit_scale=109.88121823456089, logit_bias=-15.932409286499023,
    gpu_only=True,
)

MODELS: dict[str, ModelSpec] = {m.id: m for m in (STANDARD, BEST)}
DEFAULT_MODEL = STANDARD.id


def models_dir(data_dir: Path) -> Path:
    """IMAGESORTER_MODELS wins (shared download for tests and CI), else <data>/models."""
    env = os.environ.get("IMAGESORTER_MODELS")
    return Path(env).expanduser() if env else Path(data_dir) / "models"


def model_dir(data_dir: Path, spec: ModelSpec) -> Path:
    return models_dir(data_dir) / spec.id


def is_ready(data_dir: Path, spec: ModelSpec) -> bool:
    d = model_dir(data_dir, spec)
    marker = d / "ready.json"
    if not marker.is_file():
        return False
    return all((d / f.name).is_file() and (d / f.name).stat().st_size == f.size for f in spec.files)


def remove(data_dir: Path, spec: ModelSpec) -> None:
    shutil.rmtree(model_dir(data_dir, spec), ignore_errors=True)


class Cancelled(Exception):
    pass


class Downloader:
    """Downloads one model in a background thread; `snapshot()` reports progress."""

    WINDOW = 1.0   # seconds of download that one speed measurement covers
    CHUNK = 1 << 20

    def __init__(self, data_dir: Path, opener=None) -> None:
        self.data_dir = Path(data_dir)
        self._opener = opener or urllib.request.urlopen
        self._lock = threading.Lock()
        self._cancel = threading.Event()
        self._thread: threading.Thread | None = None
        self._state = {"running": False, "model": None, "done": 0, "total": 0, "error": None, "finished": None,
                       "rate": None, "eta_s": None}
        self.on_finished = None  # callback(spec) after a successful download
        self._win_t = 0.0        # speed: bytes received in the current one-second window
        self._win_bytes = 0
        self._streamed = 0       # bytes actually received (not counting files already on disk)
        self._stream_s = 0.0

    def snapshot(self) -> dict:
        with self._lock:
            out = dict(self._state)
        rate = out.get("rate")
        if out["running"] and rate:
            out["eta_s"] = max(0, round((out["total"] - out["done"]) / rate))
        return out

    def _tick(self, n: int) -> None:
        """Count received bytes; the speed is smoothed over one-second windows."""
        t = time.monotonic()
        if not self._win_t:
            self._win_t = t
        self._win_bytes += n
        dt = t - self._win_t
        if dt >= self.WINDOW:
            now = self._win_bytes / dt
            with self._lock:
                old = self._state.get("rate")
                self._state["rate"] = now if not old else 0.7 * old + 0.3 * now
            self._streamed += self._win_bytes
            self._stream_s += dt
            self._win_t, self._win_bytes = t, 0

    def start(self, spec: ModelSpec, *more: ModelSpec) -> bool:
        """Download one model, or several one after the other with one progress bar."""
        specs = (spec, *more)
        with self._lock:
            if self._thread and self._thread.is_alive():
                return False
            self._cancel.clear()
            self._state.update(running=True, model=spec.id, done=0, total=sum(s.download_bytes for s in specs),
                               error=None, finished=None, rate=None, eta_s=None)
            self._win_t, self._win_bytes, self._streamed, self._stream_s = 0.0, 0, 0, 0.0
            self._thread = threading.Thread(target=self._run, args=specs, name="model-download", daemon=True)
            self._thread.start()
            return True

    def cancel(self, wait: float = 0) -> None:
        self._cancel.set()
        if wait and self._thread:
            self._thread.join(wait)

    def is_running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    # -- worker ------------------------------------------------------------------
    def _set(self, **kw) -> None:
        with self._lock:
            self._state.update(kw)

    def _run(self, spec: ModelSpec, *more: ModelSpec) -> None:
        error = None
        try:
            offset = 0
            for s in (spec, *more):
                if not is_ready(self.data_dir, s):
                    self.download(s, offset)
                offset += s.download_bytes
                self._set(done=offset)
        except Cancelled:
            error = None
        except Exception as e:
            log.exception("model download failed")
            error = _friendly(e)
        finally:
            self._set(running=False, error=error, finished=time.time(), eta_s=None)
            if self._streamed >= (20 << 20) and self._stream_s > 0:
                save_speed(self.data_dir, self._streamed / self._stream_s)
        if error is None and not self._cancel.is_set() and self.on_finished:
            self.on_finished(spec)

    def download(self, spec: ModelSpec, offset: int = 0) -> None:
        target = model_dir(self.data_dir, spec)
        target.mkdir(parents=True, exist_ok=True)
        (target / "ready.json").unlink(missing_ok=True)
        free = shutil.disk_usage(target).free
        if free < spec.download_bytes + (200 << 20):
            raise OSError(f"Not enough free disk space: {spec.download_bytes / 1e9:.1f} GB needed")
        done_before = offset
        for f in spec.files:
            self._fetch(spec, f, target, done_before)
            done_before += f.size
            self._set(done=done_before)
        (target / "ready.json").write_text(
            json.dumps({"model": spec.id, "revision": spec.revision, "at": time.time()}), encoding="utf-8"
        )

    def _fetch(self, spec: ModelSpec, f: ModelFile, target: Path, done_before: int) -> None:
        dest = target / f.name
        if dest.is_file() and dest.stat().st_size == f.size and _sha256(dest) == f.sha256:
            return
        part = dest.with_suffix(dest.suffix + ".part")
        for attempt in range(4):
            have, h = self._resume_point(part, f.size)
            try:
                have, h = self._stream(spec, f, part, h, have, done_before)
                break
            except (urllib.error.URLError, OSError, TimeoutError) as e:
                if self._cancel.is_set() or attempt == 3 or isinstance(e, urllib.error.HTTPError) and e.code < 500:
                    raise
                log.warning("download of %s interrupted (%s), resuming", f.name, e)
                time.sleep(2 * (attempt + 1))
        if have != f.size or h.hexdigest() != f.sha256:
            part.unlink(missing_ok=True)
            raise OSError(f"{f.name} was damaged during the download. Please try again.")
        os.replace(part, dest)

    def _resume_point(self, part: Path, size: int):
        """Bytes already on disk and their running hash."""
        h = hashlib.sha256()
        have = 0
        if part.exists():
            if part.stat().st_size > size:
                part.unlink()
            else:
                with open(part, "rb") as fh:
                    for block in iter(lambda: fh.read(self.CHUNK), b""):
                        h.update(block)
                        have += len(block)
        return have, h

    def _stream(self, spec, f, part: Path, h, have: int, done_before: int):
        if have == f.size:
            return have, h
        headers = {"User-Agent": "ImageSorter"}
        if have:
            headers["Range"] = f"bytes={have}-"
        req = urllib.request.Request(spec.url(f), headers=headers)
        with self._opener(req, timeout=60) as r:
            status = getattr(r, "status", 200)
            if have and status != 206:  # server ignored the range: start over
                have = 0
                h = hashlib.sha256()
                mode = "wb"
            else:
                mode = "ab" if have else "wb"
            self._win_t, self._win_bytes = time.monotonic(), 0   # waiting for the server is not download time
            with open(part, mode) as out:
                while True:
                    if self._cancel.is_set():
                        raise Cancelled
                    block = r.read(self.CHUNK)
                    if not block:
                        break
                    if have + len(block) > f.size:   # more than the file has: a wrong or broken answer
                        raise ConnectionResetError(f"the server sent more than the {f.size} bytes of {f.name}")
                    out.write(block)
                    h.update(block)
                    have += len(block)
                    self._tick(len(block))
                    self._set(done=done_before + have)
        if have < f.size:  # the connection ended early without an error: resume
            raise ConnectionResetError(f"the connection closed after {have} of {f.size} bytes")
        return have, h


SPEED_FILE = "download-speed.json"


def save_speed(data_dir: Path, bytes_per_s: float) -> None:
    """Remember how fast the last download was, to estimate the next ones in Settings."""
    try:
        (Path(data_dir) / SPEED_FILE).write_text(json.dumps({"bps": round(bytes_per_s), "at": time.time()}),
                                                 encoding="utf-8")
    except OSError:
        pass


def last_speed(data_dir: Path) -> float | None:
    try:
        bps = float(json.loads((Path(data_dir) / SPEED_FILE).read_text(encoding="utf-8"))["bps"])
        return bps if bps > 0 else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _friendly(e: Exception) -> str:
    if isinstance(e, urllib.error.HTTPError):
        return f"The download server answered {e.code}. Please try again later."
    if isinstance(e, urllib.error.URLError):
        return f"Could not reach huggingface.co ({e.reason}). Check the internet connection."
    return str(e) or type(e).__name__
