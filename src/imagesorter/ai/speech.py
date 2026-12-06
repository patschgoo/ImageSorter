"""What is said in videos: find speech (Silero VAD), then write it down (Whisper).

Both run with ONNX Runtime. Whisper's encoder goes on the graphics card when
there is one (DirectML); the decoder writes one token at a time and stays on
the processor. The decoding follows OpenAI's reference implementation: greedy,
with timestamps, so every line knows when it was said.

To keep Whisper from inventing text in silence or music, it only gets the
parts where the VAD heard speech, packed into windows of up to 30 seconds,
and a line is dropped when Whisper itself thinks there was no speech or it
starts repeating itself.
"""

from __future__ import annotations

import json
import logging
import threading
import zlib
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from imagesorter.ai.models import ModelFile, ModelSpec

log = logging.getLogger(__name__)

RATE = 16000                 # samples per second everything here works with
WINDOW_S = 30                # Whisper hears 30 seconds at a time
N_FFT, HOP = 400, 160        # 25 ms windows every 10 ms
MAX_TOKENS = 224             # per window (half of Whisper's context, like OpenAI's default)
NO_SPEECH = 0.6              # Whisper's own "no speech" probability above which a window is dropped ...
LOW_LOGPROB = -1.0           # ... if it is also unsure of what it wrote
TOO_REPETITIVE = 2.4         # gzip compression ratio above which text is a repetition loop


# -- models -------------------------------------------------------------------------
# Whisper from onnx-community's exports (MIT / Apache-2.0, by OpenAI), Silero VAD (MIT).
# Measured on 20 LibriSpeech (English) and 20 Multilingual LibriSpeech (German) clips,
# word errors / speed on 2 processor threads (December 2026):
#   large-v3-turbo int8: English 4.7 %, German 10.1 %, 1.6-2.2 x real time
#   small int8:          English 8.3 %, German 19.7 %, 3.5-4.2 x real time (same as full precision)
#   base:                English 10.7 %, German 28.8 %, 8.5-11 x real time

_TURBO = ("onnx-community/whisper-large-v3-turbo", "360ebcde2559d60bb474678be3c1de9ef347d01a")
_SMALL = ("onnx-community/whisper-small", "36050c46d777d46dc4b5f43f6d90574fc38f8732")
_VAD = ModelFile("vad.onnx", "onnx/model.onnx", 2243022,
                 "a4a068cd6cf1ea8355b84327595838ca748ec29a25bc91fc82e6c299ccdc5808",
                 repo="onnx-community/silero-vad", revision="e71cae966052b992a7eca6b17738916ce0eca4ec")


def _common(sizes: dict[str, tuple[int, str]]) -> tuple[ModelFile, ...]:
    return tuple(ModelFile(name, name, size, sha) for name, (size, sha) in sizes.items())


_TURBO_TEXT = _common({
    "tokenizer.json": (2480617, "6d8cbd7cd0d8d5815e478dac67b85a26bbe77c1f5e0c6d76d1ce2abc0e5f21ca"),
    "generation_config.json": (3897, "16f95291d2f47c944d3c2b19390bba7965666555c1ea2a0bdc850d1fab45612f"),
    "preprocessor_config.json": (340, "7ccc62c6f2765af1f3b46c00c9b5894426835a05021c8b9c01eecb6dfb542711"),
})
_TURBO_DECODER = ModelFile("decoder.onnx", "onnx/decoder_model_merged_int8.onnx", 439936716,
                           "61481bd3be3a445d5a4b9070e8f8b2c6cc4fbbbbdc9f0e7ed048a132b8b84e0d")


def _spec(id_: str, title: str, blurb: str, where: tuple[str, str], files: tuple[ModelFile, ...],
          gpu_only: bool = False) -> ModelSpec:
    return ModelSpec(id=id_, title=title, blurb=blurb, repo=where[0], revision=where[1], files=files,
                     image_size=0, dim=0, logit_scale=1.0, logit_bias=0.0, gpu_only=gpu_only)


TURBO = _spec(
    "whisper-turbo-int8", "Standard",
    "Whisper large-v3-turbo: writes down speech in about 100 languages, German and English very well. Runs on the processor.",
    _TURBO,
    (ModelFile("encoder.onnx", "onnx/encoder_model_int8.onnx", 644822094,
               "e44c0d5cfcc6ad283011602a738fa28dfa1ad7f7540c9503205479072a9cc1ef"),
     _TURBO_DECODER, *_TURBO_TEXT, _VAD),
)
TURBO_GPU = _spec(
    "whisper-turbo-gpu", "Standard",
    "Whisper large-v3-turbo on the graphics card: the same model, several times faster.",
    _TURBO,
    (ModelFile("encoder.onnx", "onnx/encoder_model_fp16.onnx", 1274342603,
               "fdadc70836e6b028fd5e580417c312208dad073d2d01e509e2d127c1373399d8"),
     _TURBO_DECODER, *_TURBO_TEXT, _VAD),
    gpu_only=True,
)
SMALL = _spec(
    "whisper-small-int8", "Fast",
    "Whisper small: twice as fast and a quarter of the size, but about twice as many mistakes.",
    _SMALL,
    (ModelFile("encoder.onnx", "onnx/encoder_model_int8.onnx", 92326127,
               "2601c9eb2d345c5916d4576d36f663a7c96589740fb2273828c48c3fc2c7db75"),
     ModelFile("decoder.onnx", "onnx/decoder_model_merged_int8.onnx", 156750845,
               "ec07c3cbb64172c39791e26ee870a65ac22b458c36722bfe2776b3dbf741e0c9"),
     *_common({
         "tokenizer.json": (2480466, "27fc476bfe7f17299480be2273fc0608e4d5a99aba2ab5dec5374b4482d1a566"),
         "generation_config.json": (3893, "f538b28220c6a6d6f1af1458d4141cacb4ef4963df3de98a19490440c412ddf0"),
         "preprocessor_config.json": (339, "a6a76d28c93edb273669eb9e0b0636a2bddbb1272c3261e47b7ca6dfdbac1b8d"),
     }), _VAD),
)
MODELS: dict[str, ModelSpec] = {m.id: m for m in (TURBO, TURBO_GPU, SMALL)}


# -- audio features ----------------------------------------------------------

def _hz_to_mel(f: np.ndarray) -> np.ndarray:
    """Slaney mel scale (librosa's default, used by Whisper)."""
    f = np.asanyarray(f, dtype=np.float64)
    f_sp, min_log_hz = 200.0 / 3, 1000.0
    min_log_mel, logstep = min_log_hz / f_sp, np.log(6.4) / 27.0
    return np.where(f >= min_log_hz, min_log_mel + np.log(np.maximum(f, 1e-10) / min_log_hz) / logstep, f / f_sp)


def _mel_to_hz(m: np.ndarray) -> np.ndarray:
    m = np.asanyarray(m, dtype=np.float64)
    f_sp, min_log_hz = 200.0 / 3, 1000.0
    min_log_mel, logstep = min_log_hz / f_sp, np.log(6.4) / 27.0
    return np.where(m >= min_log_mel, min_log_hz * np.exp(logstep * (m - min_log_mel)), f_sp * m)


def mel_filters(sr: int, n_fft: int, n_mels: int, fmin: float = 0.0, fmax: float | None = None) -> np.ndarray:
    """Triangular mel filters with Slaney normalisation, n_mels x (n_fft // 2 + 1)."""
    fmax = sr / 2 if fmax is None else fmax
    fft_hz = np.linspace(0, sr / 2, 1 + n_fft // 2)
    mel_hz = _mel_to_hz(np.linspace(_hz_to_mel(fmin), _hz_to_mel(fmax), n_mels + 2))
    fdiff = np.diff(mel_hz)
    ramps = mel_hz[:, None] - fft_hz[None, :]
    lower = -ramps[:-2] / fdiff[:-1, None]
    upper = ramps[2:] / fdiff[1:, None]
    weights = np.maximum(0, np.minimum(lower, upper))
    weights *= (2.0 / (mel_hz[2:n_mels + 2] - mel_hz[:n_mels]))[:, None]
    return weights.astype(np.float32)


def power_spectrogram(audio: np.ndarray, n_fft: int, hop: int) -> np.ndarray:
    """|STFT|^2 with a periodic Hann window, centred (reflect padding), frames x bins."""
    x = np.pad(audio.astype(np.float32), n_fft // 2, mode="reflect")
    frames = np.lib.stride_tricks.sliding_window_view(x, n_fft)[::hop]
    window = (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(n_fft) / n_fft)).astype(np.float32)
    spec = np.fft.rfft(frames * window, axis=1)
    return (spec.real ** 2 + spec.imag ** 2).astype(np.float32)


_filters: dict[int, np.ndarray] = {}


def log_mel(audio: np.ndarray, n_mels: int = 80) -> np.ndarray:
    """Whisper's input for up to 30 s of 16 kHz audio: n_mels x 3000, padded with silence."""
    a = np.zeros(RATE * WINDOW_S, np.float32)
    a[:min(len(audio), len(a))] = audio[:len(a)]
    if n_mels not in _filters:
        _filters[n_mels] = mel_filters(RATE, N_FFT, n_mels)
    power = power_spectrogram(a, N_FFT, HOP)[:-1]          # 3000 frames
    mel = _filters[n_mels] @ power.T
    spec = np.log10(np.maximum(mel, 1e-10))
    spec = np.maximum(spec, spec.max() - 8.0)
    return ((spec + 4.0) / 4.0).astype(np.float32)


# -- where people speak (Silero VAD) ----------------------------------------------

class Vad:
    """Silero VAD 5: the probability of speech for every 32 ms of 16 kHz audio."""

    CHUNK, CONTEXT = 512, 64

    def __init__(self, path: Path) -> None:
        from imagesorter.ai.runtime import cpu_session

        self.sess = cpu_session(path, threads=1)
        self.lock = threading.Lock()

    def probabilities(self, audio: np.ndarray) -> np.ndarray:
        n = len(audio) // self.CHUNK
        out = np.zeros(n, np.float32)
        state = np.zeros((2, 1, 128), np.float32)
        context = np.zeros(self.CONTEXT, np.float32)
        sr = np.array(RATE, dtype=np.int64)
        with self.lock:
            for i in range(n):
                chunk = audio[i * self.CHUNK:(i + 1) * self.CHUNK].astype(np.float32)
                x = np.concatenate([context, chunk])[None]
                p, state = self.sess.run(None, {"input": x, "state": state, "sr": sr})
                out[i] = p[0, 0]
                context = chunk[-self.CONTEXT:]
        return out

    def speech(self, audio: np.ndarray, threshold: float = 0.5, min_speech: float = 0.25,
               min_silence: float = 0.6, pad: float = 0.2) -> list[tuple[float, float]]:
        """Stretches of speech in seconds, like Silero's get_speech_timestamps (simplified)."""
        probs = self.probabilities(audio)
        step = self.CHUNK / RATE
        off_threshold = threshold - 0.15
        spans: list[list[float]] = []
        start = None
        quiet = 0
        for i, p in enumerate(probs):
            if start is None:
                if p >= threshold:
                    start, quiet = i, 0
            elif p < off_threshold:
                quiet += 1
                if quiet * step >= min_silence:
                    spans.append([start * step, (i - quiet + 1) * step])
                    start = None
            else:
                quiet = 0
        if start is not None:
            spans.append([start * step, len(probs) * step])
        total = len(audio) / RATE
        out: list[tuple[float, float]] = []
        for s, e in spans:
            if e - s < min_speech:
                continue
            s, e = max(0.0, s - pad), min(total, e + pad)
            if out and s <= out[-1][1]:
                out[-1] = (out[-1][0], e)
            else:
                out.append((s, e))
        return out


def windows(spans: list[tuple[float, float]], length: float = WINDOW_S) -> list[tuple[float, float]]:
    """Speech stretches packed into windows of at most `length` seconds for Whisper.

    A window starts at the first speech and takes following stretches while they
    fit; a stretch longer than a window is cut into pieces.
    """
    out: list[tuple[float, float]] = []
    for s, e in spans:
        while e - s > length:
            out.append((s, s + length))
            s += length
        if out and e - out[-1][0] <= length and s - out[-1][1] < 2.0:
            out[-1] = (out[-1][0], e)
        else:
            out.append((s, e))
    return out


# -- Whisper -----------------------------------------------------------------------

@dataclass
class Line:
    start: float      # seconds from the start of the audio given
    end: float
    text: str
    logprob: float    # average per token: how sure Whisper was


@dataclass
class Result:
    language: str
    no_speech: float
    lines: list[Line]


def compression_ratio(text: str) -> float:
    b = text.encode("utf-8")
    return len(b) / max(1, len(zlib.compress(b)))


def _log_softmax(x: np.ndarray) -> np.ndarray:
    m = x.max()
    return x - m - np.log(np.exp(x - m).sum())


class Whisper:
    """One Whisper model (encoder + merged decoder with key/value cache) from onnx-community."""

    def __init__(self, folder: Path, gpu: bool = True) -> None:
        from tokenizers import Tokenizer

        from imagesorter.ai.runtime import _session, cpu_session

        self.folder = Path(folder)
        self.enc, self.device = _session(self.folder / "encoder.onnx", gpu)
        self.dec = cpu_session(self.folder / "decoder.onnx")
        self.tok = Tokenizer.from_file(str(self.folder / "tokenizer.json"))
        gen = json.loads((self.folder / "generation_config.json").read_text(encoding="utf-8"))
        pre = json.loads((self.folder / "preprocessor_config.json").read_text(encoding="utf-8"))
        self.n_mels = int(pre.get("feature_size", 80))
        self.lang_to_id: dict[str, int] = {k.strip("<|>"): v for k, v in gen["lang_to_id"].items()}
        self.id_to_lang = {v: k for k, v in self.lang_to_id.items()}
        self.sot = gen["decoder_start_token_id"]
        self.eot = gen["eos_token_id"]
        self.transcribe = gen["task_to_id"]["transcribe"]
        self.no_timestamps = gen["no_timestamps_token_id"]
        self.ts_begin = self.no_timestamps + 1                       # <|0.00|>
        self.no_speech_id = self.tok.token_to_id("<|nospeech|>") or self.tok.token_to_id("<|nocaptions|>")
        self.suppress = np.array(sorted(set(gen.get("suppress_tokens", [])) | {self.no_timestamps}), dtype=np.int64)
        self.begin_suppress = np.array(gen.get("begin_suppress_tokens", [220, self.eot]), dtype=np.int64)
        self.max_initial = int(gen.get("max_initial_timestamp_index", 50))
        self.lang_ids = np.array(sorted(self.lang_to_id.values()), dtype=np.int64)
        self._enc_in = self.enc.get_inputs()[0]
        self._enc_type = np.float16 if "float16" in self._enc_in.type else np.float32
        dins = {i.name: i for i in self.dec.get_inputs()}
        self._past = sorted(n for n in dins if n.startswith("past_key_values."))
        self._dec_type = np.float16 if "float16" in dins["encoder_hidden_states"].type else np.float32
        shape = dins[self._past[0]].shape
        self._heads, self._head_dim = int(shape[1]), int(shape[3])
        self._has_branch = "use_cache_branch" in dins
        self.lock = threading.Lock()
        log.info("speech model %s: encoder on %s", self.folder.name, self.device)

    # The decoder, one step: tokens -> logits for the next one, cache updated.
    def _step(self, ids: list[int], hidden: np.ndarray, cache: dict | None) -> tuple[np.ndarray, dict]:
        feed = {"input_ids": np.array([ids], dtype=np.int64), "encoder_hidden_states": hidden}
        if cache is None:
            empty = np.zeros((1, self._heads, 0, self._head_dim), self._dec_type)
            for n in self._past:
                feed[n] = empty
        else:
            feed.update(cache)
        if self._has_branch:
            feed["use_cache_branch"] = np.array([cache is not None])
        names = [o.name for o in self.dec.get_outputs()]
        outs = self.dec.run(None, feed)
        logits = outs[names.index("logits")][0]
        new = {}
        for name, value in zip(names, outs):
            if name.startswith("present."):
                past = "past_key_values." + name[len("present."):]
                # The cross-attention cache is computed once, on the first step.
                new[past] = cache[past] if cache is not None and ".encoder." in name else value
        return logits.astype(np.float32), new

    def encode(self, audio: np.ndarray) -> np.ndarray:
        x = log_mel(audio, self.n_mels)[None].astype(self._enc_type)
        return self.enc.run(None, {self._enc_in.name: x})[0].astype(self._dec_type)

    def detect_language(self, hidden: np.ndarray, allowed: list[str] | None = None) -> tuple[str, float]:
        logits, _ = self._step([self.sot], hidden, None)
        ids = self.lang_ids if not allowed else np.array([self.lang_to_id[a] for a in allowed if a in self.lang_to_id])
        lp = _log_softmax(logits[-1][ids])
        best = int(np.argmax(lp))
        return self.id_to_lang[int(ids[best])], float(np.exp(lp[best]))

    def transcribe_window(self, audio: np.ndarray, language: str | None = None) -> Result:
        """Up to 30 s of 16 kHz audio -> lines with times (greedy decoding with timestamps)."""
        with self.lock:
            hidden = self.encode(audio)
            if language is None:
                language, _ = self.detect_language(hidden)
            prompt = [self.sot, self.lang_to_id[language], self.transcribe]
            logits, cache = self._step(prompt, hidden, None)
            no_speech = float(np.exp(_log_softmax(logits[0])[self.no_speech_id])) if self.no_speech_id else 0.0
            tokens: list[int] = []
            logprobs: list[float] = []
            nxt = logits[-1]
            for _ in range(MAX_TOKENS):
                tok, lp = self._pick(nxt, tokens)
                if tok == self.eot:
                    break
                tokens.append(tok)
                logprobs.append(lp)
                nxt, cache = self._step([tok], hidden, cache)
                nxt = nxt[-1]
        lines = self._lines(tokens, logprobs, len(audio) / RATE)
        return Result(language, no_speech, lines)

    def _pick(self, logits: np.ndarray, tokens: list[int]) -> tuple[int, float]:
        """Next token, applying OpenAI's suppression and timestamp rules."""
        x = logits.copy()
        x[self.suppress] = -np.inf
        if not tokens:
            x[self.begin_suppress] = -np.inf
        ts = self.ts_begin
        last_ts = len(tokens) >= 1 and tokens[-1] >= ts
        penult_ts = len(tokens) < 2 or tokens[-2] >= ts
        if last_ts:
            if penult_ts:
                x[ts:] = -np.inf          # a timestamp pair is closed: text must follow
            else:
                x[:self.eot] = -np.inf    # an open pair: another timestamp (or the end)
        stamps = [t for t in tokens if t >= ts]
        if stamps:
            floor = stamps[-1] if (last_ts and not penult_ts) else stamps[-1] + 1
            x[ts:floor] = -np.inf         # time never goes back
        if not tokens:
            x[:ts] = -np.inf              # start with a timestamp ...
            x[ts + self.max_initial + 1:] = -np.inf   # ... near the beginning
        lp = _log_softmax(x)
        if np.logaddexp.reduce(lp[ts:]) > lp[:ts].max():
            x[:ts] = -np.inf
            lp = _log_softmax(x)
        tok = int(np.argmax(x))
        return tok, float(lp[tok])

    def _lines(self, tokens: list[int], logprobs: list[float], length: float) -> list[Line]:
        ts = self.ts_begin
        lines: list[Line] = []
        start = None
        text: list[int] = []
        lps: list[float] = []
        for tok, lp in zip(tokens, logprobs):
            if tok >= ts:
                t = (tok - ts) * 0.02
                if start is None:
                    start = t
                elif text:
                    lines.append(self._line(start, t, text, lps))
                    start, text, lps = None, [], []
                else:
                    start = t
            else:
                text.append(tok)
                lps.append(lp)
                if start is None:
                    start = 0.0
        if text:   # ran out of tokens or ended without a closing timestamp
            lines.append(self._line(start or 0.0, length, text, lps))
        return [ln for ln in lines if ln.text]

    def _line(self, start: float, end: float, ids: list[int], lps: list[float]) -> Line:
        text = self.tok.decode(ids, skip_special_tokens=True).strip()
        return Line(start, end, text, float(np.mean(lps)) if lps else 0.0)


def keep(result: Result) -> list[Line]:
    """Lines worth keeping: not silence Whisper filled in, not a repetition loop."""
    if not result.lines:
        return []
    avg = float(np.mean([ln.logprob for ln in result.lines]))
    if result.no_speech > NO_SPEECH and avg < LOW_LOGPROB:
        return []
    return [ln for ln in result.lines if compression_ratio(ln.text) <= TOO_REPETITIVE and ln.logprob > -2.0]
