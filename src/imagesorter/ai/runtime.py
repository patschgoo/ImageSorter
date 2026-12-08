"""Running the search model: GPU (DirectML) when there is one, else CPU.

Pictures are run on the graphics card in batches; search text is short and
runs on the CPU, so typing a search never waits for indexing.

When the graphics card stops working (a driver update, the card reset, out of
memory), the models run on the processor instead. That needs no graphics
driver: it is plain math on the CPU, only slower, so it then uses half the
cores. The card is tried again after a while (15 minutes, then longer after
each new failure) and used again by itself as soon as it works.
"""

from __future__ import annotations

import logging
import os
import re
import subprocess
import threading
import time
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image

from imagesorter import tools
from imagesorter.ai.models import ModelSpec, model_dir
from imagesorter.paths import IS_WINDOWS

log = logging.getLogger(__name__)

DML = "DmlExecutionProvider"
# onnxruntime-directml 1.24 (the newest DirectML build) fails to load the fp16
# picture model when this fusion runs; without it the results are identical.
DISABLED_OPTIMIZERS = ["SimplifiedLayerNormFusion"]
# Display adapters that are not a graphics card to compute on.
NOT_A_GPU = re.compile(r"basic|hyper-v|remote|virtual|vmware|parallels|citrix|parsec|indirect|mirage", re.IGNORECASE)

last_gpu_error: str | None = None  # why the graphics card could not be used, for the self-check

# What a broken graphics card says: DirectX "device removed / hung / reset", out of graphics
# memory, DirectML or CUDA errors.
GPU_ERROR = re.compile(r"887a000[5-7]|dxgi_error|device[ _](removed|hung|reset|lost)|d3d12|directml|"
                       r"dmlexecutionprovider|8007000e|e_outofmemory|out of (video|gpu|device) memory|cuda",
                       re.IGNORECASE)
# Of those, the ones that mean the card itself is gone (not just one model that does not fit DirectML).
DEVICE_LOST = re.compile(r"887a000[5-7]|dxgi_error|device[ _](removed|hung|reset|lost)|8007000e|e_outofmemory|"
                         r"out of (video|gpu|device) memory", re.IGNORECASE)
GPU_RETRY_FIRST_S = 15 * 60
GPU_RETRY_MAX_S = 6 * 3600
_health_lock = threading.Lock()
_health = {"down_since": None, "retry_at": 0.0, "fails": 0, "last_fail": 0.0, "reason": None}


def is_gpu_error(message: str | None) -> bool:
    return bool(message and GPU_ERROR.search(message))


def gpu_failed(reason: str) -> None:
    """The graphics card stopped working: use the processor until the next try."""
    global last_gpu_error
    t = time.time()
    with _health_lock:
        if t - _health["last_fail"] > 24 * 3600:
            _health["fails"] = 0       # a day without trouble: start the waiting over
        _health["fails"] += 1
        _health["last_fail"] = t
        _health["down_since"] = _health["down_since"] or t
        _health["retry_at"] = t + min(GPU_RETRY_MAX_S, GPU_RETRY_FIRST_S * 2 ** (_health["fails"] - 1))
        _health["reason"] = str(reason).splitlines()[0][:300] if reason else None
    last_gpu_error = reason
    log.warning("graphics card failed (%s): running on the processor until %s", reason,
                time.strftime("%H:%M", time.localtime(_health["retry_at"])))


def _gpu_ok() -> None:
    with _health_lock:
        if _health["down_since"]:
            log.info("the graphics card works again")
        _health["down_since"] = None
        _health["reason"] = None


def gpu_down() -> bool:
    """The card failed and is not to be tried yet."""
    with _health_lock:
        return bool(_health["down_since"]) and time.time() < _health["retry_at"]


def gpu_retry_due() -> bool:
    """The card failed earlier and it is time to try it again."""
    with _health_lock:
        return bool(_health["down_since"]) and time.time() >= _health["retry_at"]


def on_cpu_fallback() -> bool:
    with _health_lock:
        return bool(_health["down_since"])


def compute_status() -> dict:
    """For the app: whether the models run on the processor because the card failed."""
    with _health_lock:
        h = dict(_health)
    return {"fallback": bool(h["down_since"]), "since": h["down_since"], "reason": h["reason"],
            "retry_at": h["retry_at"] if h["down_since"] else None}


def reset_gpu_health() -> None:
    """Tests, and Settings → graphics card switched: forget earlier failures."""
    with _health_lock:
        _health.update(down_since=None, retry_at=0.0, fails=0, last_fail=0.0, reason=None)


def _ort():
    import onnxruntime as ort

    ort.set_default_logger_severity(3)
    return ort


@lru_cache(maxsize=1)
def gpu_names() -> tuple[str, ...]:
    """Names of the display adapters (Windows), for showing in Settings."""
    if not IS_WINDOWS:
        return ()
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command",
             "(Get-CimInstance Win32_VideoController).Name"],
            capture_output=True, text=True, timeout=15, creationflags=tools.CREATE_NO_WINDOW,
        )
        return tuple(n.strip() for n in r.stdout.splitlines() if n.strip())
    except (OSError, subprocess.SubprocessError):
        return ()


def best_gpu_name() -> str | None:
    """The graphics card to use, or None (virtual and remote-desktop adapters don't count)."""
    names = [n for n in gpu_names() if not NOT_A_GPU.search(n)]
    for n in names:
        if re.search(r"nvidia|geforce|quadro|rtx|radeon|amd|arc", n, re.IGNORECASE):
            return n
    return names[0] if names else None


def gpu_available() -> bool:
    """DirectML is installed and there is a real graphics card for it."""
    try:
        has_dml = DML in _ort().get_available_providers()
    except ImportError:
        return False
    return has_dml and best_gpu_name() is not None


def _options(ort, dml: bool, level=None):
    so = ort.SessionOptions()
    so.log_severity_level = 3
    if level is not None:
        so.graph_optimization_level = level
    if dml:
        so.enable_mem_pattern = False  # required by DirectML
        so.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
    else:
        cores = os.cpu_count() or 4
        # Leave room for the app; on the processor in place of a broken card, at a gentle pace.
        so.intra_op_num_threads = max(1, cores // 2 if on_cpu_fallback() else cores - 2)
    return so


def _load(ort, path: Path, so, providers):
    """A session on the processor; a model that does not load is noted, and its step skipped."""
    from imagesorter.ai import models as ai_models

    try:
        return ort.InferenceSession(str(path), so, providers=providers, disabled_optimizers=DISABLED_OPTIMIZERS)
    except Exception as e:  # noqa: BLE001 - damaged or unfitting model: say which and why
        spec = ai_models.spec_for_folder(Path(path).parent)
        name = spec.title if spec else Path(path).parent.name
        reason = f"{type(e).__name__}: {str(e).splitlines()[0][:300] if str(e) else ''}"
        damaged = []
        if spec is not None:
            ai_models.mark_broken(spec.id, reason)
            try:
                damaged = ai_models.verify_folder(Path(path).parent, spec)
            except OSError:
                damaged = []
        log.error("model %s (%s) does not load: %s", name, path, reason)
        hint = ("Its files are damaged: download it again in Settings." if damaged
                else "Download it again in Settings, or update ImageSorter.")
        raise ai_models.ModelLoadError(f"The {name} model could not be loaded ({reason}). {hint}") from e


def _session(path: Path, gpu: bool, force_gpu: bool = False):
    """A model session on the graphics card if wanted and possible, else on the CPU.

    force_gpu tries DirectML even without a known graphics card (self-check).
    """
    global last_gpu_error
    ort = _ort()
    if gpu and not force_gpu and gpu_down():
        gpu = False                       # the card failed a short while ago: the processor until the next try
    if gpu and (gpu_available() or (force_gpu and DML in ort.get_available_providers())):
        last_gpu_error = None
        for options in ({"device_filter": "gpu", "performance_preference": "high_performance"}, {"device_id": "0"}):
            # Full graph optimization first; if it trips over the model, basic
            # optimization (DirectML fuses operators itself anyway).
            for level in (None, ort.GraphOptimizationLevel.ORT_ENABLE_BASIC):
                try:
                    s = ort.InferenceSession(str(path), _options(ort, True, level),
                                             providers=[(DML, options), "CPUExecutionProvider"],
                                             disabled_optimizers=DISABLED_OPTIMIZERS)
                    if DML in s.get_providers():
                        _gpu_ok()
                        return s, "gpu"
                    last_gpu_error = f"{options}: the model loads, but DirectML found no usable graphics device"
                    break
                except Exception as e:  # noqa: BLE001 - try the next way, then the CPU
                    last_gpu_error = f"{options}, level {level}: {e}"
                    log.warning("DirectML with %s (optimization %s) failed: %s", options, level, e)
        if not force_gpu and last_gpu_error and DEVICE_LOST.search(last_gpu_error):
            gpu_failed(last_gpu_error)
    return _load(ort, path, _options(ort, False), ["CPUExecutionProvider"]), "cpu"


def cpu_session(path: Path, threads: int | None = None):
    """A model session on the processor (small models, or ones that must not wait for the GPU)."""
    ort = _ort()
    so = _options(ort, False)
    if threads:
        so.intra_op_num_threads = threads
    return _load(ort, path, so, ["CPUExecutionProvider"])


def prepare(img: Image.Image, size: int) -> np.ndarray:
    """SigLIP input: RGB squashed to size x size (no crop), scaled to [-1, 1], channels first."""
    if img.mode != "RGB":
        img = img.convert("RGB")
    if img.size != (size, size):
        img = img.resize((size, size), Image.Resampling.BILINEAR)
    a = np.asarray(img, dtype=np.float32) * (2.0 / 255.0) - 1.0
    return a.transpose(2, 0, 1)


def prepare_raw(rgb: bytes, size: int) -> np.ndarray:
    """Same as prepare() for a frame FFmpeg already scaled to size x size."""
    a = np.frombuffer(rgb, dtype=np.uint8).reshape(size, size, 3).astype(np.float32) * (2.0 / 255.0) - 1.0
    return a.transpose(2, 0, 1)


def _normalize(v: np.ndarray) -> np.ndarray:
    v = v.astype(np.float32)
    n = np.linalg.norm(v, axis=1, keepdims=True)
    return v / np.maximum(n, 1e-12)


class Embedder:
    """Turns pictures and search text into vectors that can be compared."""

    def __init__(self, spec: ModelSpec, folder: Path, gpu: bool = True, force_gpu: bool = False) -> None:
        self.spec = spec
        self.folder = Path(folder)
        self.want_gpu = gpu
        self.force_gpu = force_gpu
        self._vision = None
        self._text = None
        self._tok = None
        self.device = None  # "gpu" | "cpu" once the picture model is loaded
        self._vlock = threading.Lock()
        self._tlock = threading.Lock()

    @property
    def batch_size(self) -> int:
        return 32 if self.device == "gpu" else 8

    def _load_vision(self):
        if self._vision is None:
            self._vision, self.device = _session(self.folder / "vision.onnx", self.want_gpu, self.force_gpu)
            inp = self._vision.get_inputs()[0]
            self._vin = inp.name
            self._vtype = np.float16 if "float16" in inp.type else np.float32
            self._vout = [o.name for o in self._vision.get_outputs()].index("pooler_output")
            log.info("picture model %s on %s", self.spec.id, self.device)
        return self._vision

    def embed_arrays(self, arrays: list[np.ndarray]) -> np.ndarray:
        """Vectors for prepared pictures (see prepare()), normalized, float32."""
        if not arrays:
            return np.zeros((0, self.spec.dim), np.float32)
        with self._vlock:
            sess = self._load_vision()
            out = []
            for i in range(0, len(arrays), self.batch_size):
                x = np.stack(arrays[i:i + self.batch_size]).astype(self._vtype)
                out.append(sess.run(None, {self._vin: x})[self._vout])
        return _normalize(np.concatenate(out))

    def embed_images(self, images: list[Image.Image]) -> np.ndarray:
        return self.embed_arrays([prepare(im, self.spec.image_size) for im in images])

    def embed_texts(self, texts: list[str]) -> np.ndarray:
        with self._tlock:
            if self._text is None:
                from tokenizers import Tokenizer

                self._text, _ = _session(self.folder / "text.onnx", gpu=False)
                self._tin = self._text.get_inputs()[0].name
                self._tout = [o.name for o in self._text.get_outputs()].index("pooler_output")
                tok = Tokenizer.from_file(str(self.folder / "tokenizer.json"))
                tok.enable_truncation(self.spec.text_length)
                tok.enable_padding(length=self.spec.text_length, pad_id=0, pad_token="<pad>")
                self._tok = tok
            # SigLIP 2 was trained on lower-case text padded to 64 tokens.
            enc = self._tok.encode_batch([t.lower().strip() for t in texts])
            ids = np.array([e.ids for e in enc], dtype=np.int64)
            out = self._text.run(None, {self._tin: ids})[self._tout]
        return _normalize(out)

    def close(self) -> None:
        with self._vlock, self._tlock:
            self._vision = self._text = self._tok = None


_cache: dict[tuple, Embedder] = {}
_cache_lock = threading.Lock()


def get_embedder(data_dir: Path, spec: ModelSpec, gpu: bool = True) -> Embedder:
    """One shared embedder per model, used by indexing and by search."""
    key = (str(model_dir(data_dir, spec)), spec.id, gpu)
    with _cache_lock:
        emb = _cache.get(key)
        if emb is None:
            for k in [k for k in _cache if k[1] != spec.id or k[0] != key[0] or k[2] != gpu]:
                _cache.pop(k).close()  # free the memory of a model that is no longer used
            emb = _cache[key] = Embedder(spec, model_dir(data_dir, spec), gpu)
        return emb


def release_vision() -> None:
    """Free the picture models (graphics-card memory); search text keeps working."""
    with _cache_lock:
        for e in _cache.values():
            with e._vlock:
                e._vision = None


def release_all() -> None:
    with _cache_lock:
        for e in _cache.values():
            e.close()
        _cache.clear()
