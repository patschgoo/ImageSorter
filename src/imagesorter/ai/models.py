"""Search models: which files to download, where they live, and the downloader.

Files are pinned to one revision and checked with SHA-256, so every PC gets
exactly the model that was tested. Downloads resume after an interruption.

When Hugging Face does not have a file any more (or cannot be reached), the
download tries the next source: a mirror the user set (Settings), then the
copy in this project's "models" release on GitHub. Every source has to give
the same bytes (SHA-256), so a mirror cannot change a model. Files downloaded
by hand can be added from a folder (import_folder). A model that is on disk
but will not load is noted (mark_broken); its stage then uses a smaller model
that is already downloaded (usable), or is skipped with a clear note.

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
import re
import shutil
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from imagesorter.jobs import StepOff

log = logging.getLogger(__name__)

HF = "https://huggingface.co"
# This project's own copy of every pinned model file (packaging: .github/workflows/models-mirror.yml),
# named <first 16 of the SHA-256>-<file name>.
MIRROR_RELEASE = "https://github.com/patschgoo/ImageSorter/releases/download/models/"
USER_AGENT = "ImageSorter"     # generic: no version, nothing about the PC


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

    def url(self, f: ModelFile, base: str = HF) -> str:
        return f"{base.rstrip('/')}/{f.repo or self.repo}/resolve/{f.revision or self.revision}/{f.path}"

    def sources(self, f: ModelFile) -> list[str]:
        """Where to get a file, in order: the user's mirror, Hugging Face, this project's copy."""
        urls = [self.url(f, _mirror)] if _mirror else []
        return urls + [self.url(f), MIRROR_RELEASE + mirror_name(f)]


def _host(url: str) -> str:
    return urllib.parse.urlsplit(url).netloc


def mirror_name(f: ModelFile) -> str:
    """The file's name in the project's models release (many models have a 'vision.onnx')."""
    return f"{f.sha256[:16]}-{f.path.rsplit('/', 1)[-1]}"


# -- a mirror the user set (Settings → Downloads); used for every model download ------------------
_mirror: str | None = None
_MIRROR_RE = re.compile(r"https?://[A-Za-z0-9.\-]+(:\d+)?(/[^\s\"'<>?#]*)?$")


def check_mirror(url: str | None) -> str:
    """The mirror address as stored, or ValueError. A Hugging Face mirror: same paths as huggingface.co."""
    url = (url or "").strip().rstrip("/")
    if url and not _MIRROR_RE.match(url):
        raise ValueError("A mirror address starts with https:// (like https://hf-mirror.com).")
    return url


def set_mirror(url: str | None) -> None:
    global _mirror
    _mirror = check_mirror(url) or None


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
    unmark_broken(spec.id)


# -- models that are on disk but do not load -------------------------------------------------------
# Kept in memory only: after a restart (or a new download) the model is tried again.
_broken: dict[str, str] = {}
_broken_lock = threading.Lock()


def mark_broken(spec_id: str, reason: str) -> None:
    with _broken_lock:
        _broken[spec_id] = reason[:500]


def unmark_broken(spec_id: str) -> None:
    with _broken_lock:
        _broken.pop(spec_id, None)


def broken(spec_id: str) -> str | None:
    """Why this model could not be loaded since the app started, or None."""
    with _broken_lock:
        return _broken.get(spec_id)


def broken_note(spec: ModelSpec) -> str | None:
    """For a step's check(): why its model is not used right now, or None."""
    why = broken(spec.id)
    if not why:
        return None
    return f"The {spec.title} model could not be loaded ({why}). Download it again in Settings, or update ImageSorter."


def broken_all() -> dict[str, str]:
    with _broken_lock:
        return dict(_broken)


def usable(data_dir: Path, chosen: ModelSpec, backups: tuple[ModelSpec, ...] | list[ModelSpec] = ()) -> ModelSpec:
    """The chosen model, unless it would not load: then the first backup (a smaller model for the
    same job) that is downloaded and loads. With none, the chosen one (its step says why it is off)."""
    if not broken(chosen.id):
        return chosen
    for b in backups:
        if b.id != chosen.id and not broken(b.id) and is_ready(data_dir, b):
            log.warning("model %s does not load; using %s instead", chosen.id, b.id)
            return b
    return chosen


def verify(data_dir: Path, spec: ModelSpec) -> list[str]:
    """Files of a downloaded model that are missing or not what was downloaded (SHA-256). Damaged
    ones lose the model's ready mark, so Settings offers the download again."""
    return verify_folder(model_dir(data_dir, spec), spec)


def verify_folder(d: Path, spec: ModelSpec) -> list[str]:
    bad = [f.name for f in spec.files
           if not (d / f.name).is_file() or (d / f.name).stat().st_size != f.size or _sha256(d / f.name) != f.sha256]
    if bad:
        (d / "ready.json").unlink(missing_ok=True)
    return bad


def spec_for_folder(folder: Path) -> ModelSpec | None:
    """The model a file of this folder belongs to (models live in <models>/<id>/)."""
    return all_specs().get(Path(folder).name)


def all_specs() -> dict[str, ModelSpec]:
    """Every model ImageSorter can download, by id."""
    from imagesorter.ai import faces, sounds, speech, vlm

    out: dict[str, ModelSpec] = {}
    for group in (MODELS, {faces.FACES.id: faces.FACES}, {sounds.CLAP.id: sounds.CLAP}, speech.MODELS, vlm.MODELS):
        out.update(group)
    return out


class ModelLoadError(StepOff):
    """A downloaded model does not load (damaged, or does not fit this ImageSorter). Its step is
    skipped, not failed: the files wait until the model works again."""


# -- files downloaded by hand ------------------------------------------------------------------------
IMPORT_MAX_FILES = 20000


def import_folder(data_dir: Path, spec: ModelSpec, folder: Path) -> dict:
    """Take the model's files from a folder the user downloaded them to (any names, sub-folders too).
    Only files with exactly the pinned size and SHA-256 are taken. Returns what was found and, for
    what is missing, where to download it."""
    folder = Path(folder)
    if not folder.is_dir():
        raise FileNotFoundError(f"{folder} is not a folder.")
    want = {f.size: [] for f in spec.files}
    for f in spec.files:
        want[f.size].append(f)
    candidates: dict[int, list[Path]] = {}
    seen = 0
    for root, dirs, names in os.walk(folder):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for n in names:
            seen += 1
            if seen > IMPORT_MAX_FILES:
                break
            p = Path(root) / n
            try:
                size = p.stat().st_size
            except OSError:
                continue
            if size in want:
                candidates.setdefault(size, []).append(p)
        if seen > IMPORT_MAX_FILES:
            break
    target = model_dir(data_dir, spec)
    found, missing, copied = [], [], 0
    for f in spec.files:
        dest = target / f.name
        if dest.is_file() and dest.stat().st_size == f.size:     # here already (checked when it came)
            found.append(f.name)
            continue
        src = next((p for p in candidates.get(f.size, []) if _sha256(p) == f.sha256), None)
        if src is None:
            missing.append({"name": f.path.rsplit("/", 1)[-1], "size": f.size, "sha256": f.sha256,
                            "urls": spec.sources(f)})
            continue
        target.mkdir(parents=True, exist_ok=True)
        part = dest.with_suffix(dest.suffix + ".part")
        shutil.copyfile(src, part)
        if _sha256(part) != f.sha256:      # changed while copying
            part.unlink(missing_ok=True)
            missing.append({"name": f.path.rsplit("/", 1)[-1], "size": f.size, "sha256": f.sha256,
                            "urls": spec.sources(f)})
            continue
        os.replace(part, dest)
        found.append(f.name)
        copied += 1
    if not missing and (copied or not is_ready(data_dir, spec)):
        (target / "ready.json").write_text(
            json.dumps({"model": spec.id, "revision": spec.revision, "at": time.time(), "from": "folder"}),
            encoding="utf-8")
        unmark_broken(spec.id)
    return {"model": spec.id, "ready": not missing, "found": found, "added": copied, "missing": missing}


class Cancelled(Exception):
    pass


class DownloadQueue:
    """Lets downloads that share it run one after another, in the order they were started."""

    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._line: list = []
        self.since = 0.0   # when the line last went from empty to busy: these downloads belong together

    def join(self, who) -> None:
        with self._cond:
            if not self._line:
                self.since = time.time()
            if who not in self._line:
                self._line.append(who)

    def leave(self, who) -> None:
        with self._cond:
            if who in self._line:
                self._line.remove(who)
            self._cond.notify_all()

    def wait(self, who, cancel: threading.Event) -> bool:
        """Until it is this one's turn. False: it was cancelled first."""
        with self._cond:
            while not cancel.is_set() and self._line[0] is not who:
                self._cond.wait()
            return not cancel.is_set()

    def wake(self) -> None:
        with self._cond:
            self._cond.notify_all()


class Downloader:
    """Downloads one model in a background thread; `snapshot()` reports progress."""

    WINDOW = 1.0   # seconds of download that one speed measurement covers
    CHUNK = 1 << 20
    TIMEOUT = 20   # seconds without an answer (or without any more data) before trying again

    def __init__(self, data_dir: Path, opener=None, queue: DownloadQueue | None = None) -> None:
        self.data_dir = Path(data_dir)
        self._queue = queue or DownloadQueue()
        self._opener = opener or urllib.request.urlopen
        self._lock = threading.Lock()
        self._cancel = threading.Event()
        self._thread: threading.Thread | None = None
        self._active = False                      # the worker has a download to do (changed under the lock)
        self._specs: tuple[ModelSpec, ...] = ()   # what it downloads now
        self._next: tuple[ModelSpec, ...] = ()    # what it downloads instead, once it has stopped
        self._down: set[str] = set()              # sources that did not answer during this download
        self._state = {"running": False, "model": None, "done": 0, "total": 0, "error": None, "finished": None,
                       "rate": None, "eta_s": None, "waiting": False, "started": None}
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
        """Download one model, or several one after the other with one progress bar. If something else is
        downloading, that stops (what is there of it is kept) and this comes next. False: already on it."""
        specs = (spec, *more)
        with self._lock:
            if self._active:
                if not self._cancel.is_set() and [s for s in self._specs if not is_ready(self.data_dir, s)] == list(specs):
                    return False
                self._next = specs
                self._cancel.set()
                self._queue.wake()
                return True
            self._begin(specs)
            self._thread = threading.Thread(target=self._work, name="model-download", daemon=True)
            self._thread.start()
            return True

    def _begin(self, specs: tuple[ModelSpec, ...]) -> None:
        """Set everything for a new download, last in the line (or where the one it replaces was).
        The lock is held."""
        self._queue.join(self)
        self._active, self._specs, self._next = True, specs, ()
        self._cancel.clear()
        self._down.clear()
        self._state.update(running=True, model=specs[0].id, done=0, total=sum(s.download_bytes for s in specs),
                           error=None, finished=None, rate=None, eta_s=None, waiting=True, started=time.time())
        self._win_t, self._win_bytes, self._streamed, self._stream_s = 0.0, 0, 0, 0.0

    def cancel(self, wait: float = 0) -> None:
        with self._lock:
            self._next = ()
            self._cancel.set()
            if not self._active:
                self._state["error"] = None   # nothing left to try again
        self._queue.wake()
        if wait and self._thread:
            self._thread.join(wait)

    def is_running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    # -- worker ------------------------------------------------------------------
    def _set(self, **kw) -> None:
        with self._lock:
            self._state.update(kw)

    def _work(self) -> None:
        while self._run(self._specs):
            pass

    def _run(self, specs: tuple[ModelSpec, ...]) -> bool:
        """Download these; True when another download was asked for meanwhile and comes next."""
        error = None
        try:
            if not self._queue.wait(self, self._cancel):
                raise Cancelled
            self._set(waiting=False)
            offset = 0
            for s in specs:
                if not is_ready(self.data_dir, s):
                    self.download(s, offset)
                offset += s.download_bytes
                self._set(done=offset)
        except Cancelled:
            error = None
        except Exception as e:
            log.exception("model download failed")
            error = _friendly(e)
        if self._streamed >= (20 << 20) and self._stream_s > 0:
            save_speed(self.data_dir, self._streamed / self._stream_s)
        with self._lock:
            if self._next:
                self._begin(self._next)
                return True
            self._active = False
            cancelled = self._cancel.is_set()
            self._state.update(running=False, waiting=False, error=error, finished=time.time(), eta_s=None)
            self._queue.leave(self)
        if error is None and not cancelled and self.on_finished:
            self.on_finished(specs[0])
        return False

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
        unmark_broken(spec.id)

    def _fetch(self, spec: ModelSpec, f: ModelFile, target: Path, done_before: int) -> None:
        dest = target / f.name
        if dest.is_file() and dest.stat().st_size == f.size and _sha256(dest) == f.sha256:
            return
        part = dest.with_suffix(dest.suffix + ".part")
        first_error: Exception | None = None
        # A source that did not answer for one file is asked last for the others: a model has up to seven.
        urls = sorted(spec.sources(f), key=lambda u: _host(u) in self._down)
        for url in urls:
            try:
                self._fetch_from(url, f, part, done_before, last=url == urls[-1])
            except Cancelled:
                raise
            except (urllib.error.URLError, OSError, TimeoutError) as e:
                if self._cancel.is_set():
                    raise Cancelled from e
                first_error = first_error or e
                log.warning("could not get %s from %s (%s); trying the next source", f.name, url, e)
                continue
            os.replace(part, dest)
            return
        raise first_error or OSError(f"{f.name} could not be downloaded.")

    def _fetch_from(self, url: str, f: ModelFile, part: Path, done_before: int, last: bool = True) -> None:
        """Get a file from one source. One that sends nothing at all gets no second try while there is
        another source; a connection that breaks off on the way is resumed."""
        for attempt in range(4):
            have, h = self._resume_point(part, f.size)
            before = have
            try:
                have, h = self._stream(url, f, part, h, have, done_before)
                break
            except (urllib.error.URLError, OSError, TimeoutError) as e:
                if self._cancel.is_set() or isinstance(e, urllib.error.HTTPError) and e.code < 500:
                    raise
                silent = not part.exists() or part.stat().st_size <= before
                if attempt == 3 or silent and not last:
                    self._down.add(_host(url))
                    raise
                log.warning("download of %s interrupted (%s), resuming", f.name, e)
                time.sleep(2 * (attempt + 1))
        if have != f.size or h.hexdigest() != f.sha256:
            part.unlink(missing_ok=True)   # wrong bytes (a bad mirror, a damaged copy): the next source starts over
            raise OSError(f"{f.name} was damaged during the download. Please try again.")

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

    def _stream(self, url: str, f, part: Path, h, have: int, done_before: int):
        if have == f.size:
            return have, h
        headers = {"User-Agent": USER_AGENT}
        if have:
            headers["Range"] = f"bytes={have}-"
        req = urllib.request.Request(url, headers=headers)
        with self._opener(req, timeout=self.TIMEOUT) as r:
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
        return (f"Could not reach huggingface.co or the backup copies ({e.reason}). Check the internet connection, "
                "or add the files from a folder (Settings → Downloads).")
    return str(e) or type(e).__name__
