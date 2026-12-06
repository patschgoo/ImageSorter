"""What can be heard in videos: CLAP turns sound and text into comparable vectors.

LAION's CLAP (Apache-2.0) was trained on pairs of sounds and descriptions, so
"dog barking", "waves" or "applause" can be searched like pictures are with
SigLIP: every 10 seconds of a video's sound becomes one vector, and a search
text is compared with all of them.

The input is the same as transformers' ClapFeatureExtractor without fusion:
48 kHz audio, 10 seconds (shorter sounds are repeated to fill them), a 64-band
mel spectrogram from 50 Hz to 14 kHz in decibels.
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path

import numpy as np

from imagesorter.ai.models import ModelFile, ModelSpec
from imagesorter.ai.speech import mel_filters, power_spectrogram

log = logging.getLogger(__name__)

# Measured on 400 ESC-50 clips (50 kinds of sound, December 2026): the right kind first
# for 91 % of clips; fp16 gives the same result as full precision at half the size.
# A score of 0.30 finds 85 % of the clips of a kind, and about 8 in 10 clips above it are right.
CLAP = ModelSpec(
    id="clap-larger-general",
    title="Sounds",
    blurb="LAION CLAP: finds sounds by description (dog barking, waves, applause).",
    repo="Xenova/larger_clap_general",
    revision="d78c3994912c441f0151a5cc44d86f6b7bf4c861",
    files=(
        ModelFile("audio.onnx", "onnx/audio_model_fp16.onnx", 143432227,
                  "7331cfbef5e9b7eec56e489c93737556f5e22c8abf8978280f0ad38c4b2b1ed1"),
        ModelFile("text.onnx", "onnx/text_model_quantized.onnx", 126603263,
                  "045614ce697750cf8876cb965ebfad3ef2d0ae7900dda897d7569f7be86521cd"),
        ModelFile("tokenizer.json", "tokenizer.json", 2108774,
                  "dc239041d98de27ffc3975473a1a23e3db4c937b23c138c38bbc66588bd247e5"),
    ),
    image_size=0, dim=512, logit_scale=1.0, logit_bias=0.0,
)
HEARD = 0.30            # a clip scoring at least this with a description probably has that sound
QUERY = "the sound of {}"   # how CLAP was trained to read descriptions (best of the forms tried)

RATE = 48000
CLIP_S = 10
N_FFT, HOP, N_MELS = 1024, 480, 64
F_MIN, F_MAX = 50.0, 14000.0

_filters: np.ndarray | None = None


def features(audio: np.ndarray) -> np.ndarray:
    """CLAP's input for one clip of 48 kHz audio: 1 x 1001 x 64."""
    global _filters
    n = RATE * CLIP_S
    a = np.asarray(audio, dtype=np.float32)
    if len(a) == 0:
        a = np.zeros(n, np.float32)
    if len(a) < n:
        a = np.tile(a, n // len(a))
        a = np.pad(a, (0, n - len(a)))
    a = a[:n]
    if _filters is None:
        _filters = mel_filters(RATE, N_FFT, N_MELS, F_MIN, F_MAX)
    mel = power_spectrogram(a, N_FFT, HOP) @ _filters.T          # 1001 x 64
    return (10.0 * np.log10(np.maximum(mel, 1e-10)))[None].astype(np.float32)


def clips(audio: np.ndarray, step_s: float = CLIP_S) -> list[tuple[float, np.ndarray]]:
    """The audio cut into 10-second clips (start second, samples); the last may be shorter."""
    out = []
    n, step = RATE * CLIP_S, int(RATE * step_s)
    for start in range(0, max(1, len(audio)), step):
        piece = audio[start:start + n]
        if len(piece) < RATE // 2 and out:   # under half a second: not worth its own clip
            break
        out.append((start / RATE, piece))
        if start + n >= len(audio):
            break
    return out


def _normalize(v: np.ndarray) -> np.ndarray:
    v = v.astype(np.float32)
    return v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-12)


class Clap:
    """The audio half (on the graphics card when there is one) and the text half (processor)."""

    def __init__(self, folder: Path, gpu: bool = True) -> None:
        self.folder = Path(folder)
        self.want_gpu = gpu
        self._audio = None
        self._text = None
        self._tok = None
        self.device: str | None = None
        self._alock = threading.Lock()
        self._tlock = threading.Lock()

    def embed_audio(self, clips_: list[np.ndarray], batch: int = 8) -> np.ndarray:
        """One vector per clip of 48 kHz audio (normalized)."""
        if not clips_:
            return np.zeros((0, 512), np.float32)
        with self._alock:
            if self._audio is None:
                from imagesorter.ai.runtime import _session

                self._audio, self.device = _session(self.folder / "audio.onnx", self.want_gpu)
                inp = self._audio.get_inputs()[0]
                self._ain = inp.name
                self._atype = np.float16 if "float16" in inp.type else np.float32
                log.info("sound model on %s", self.device)
            out = []
            for i in range(0, len(clips_), batch):
                x = np.stack([features(c) for c in clips_[i:i + batch]]).astype(self._atype)
                out.append(self._audio.run(None, {self._ain: x})[0])
        return _normalize(np.concatenate(out))

    def embed_texts(self, texts: list[str]) -> np.ndarray:
        with self._tlock:
            if self._text is None:
                from tokenizers import Tokenizer

                from imagesorter.ai.runtime import cpu_session

                self._text = cpu_session(self.folder / "text.onnx")
                self._tok = Tokenizer.from_file(str(self.folder / "tokenizer.json"))
                self._tok.no_padding()
                self._tok.enable_truncation(77)
            out = []
            for t in texts:   # one at a time: the model takes no attention mask, so no padding
                ids = np.array([self._tok.encode(t.strip()).ids], dtype=np.int64)
                out.append(self._text.run(None, {"input_ids": ids})[0][0])
        return _normalize(np.stack(out))

    def close(self) -> None:
        with self._alock, self._tlock:
            self._audio = self._text = self._tok = None
