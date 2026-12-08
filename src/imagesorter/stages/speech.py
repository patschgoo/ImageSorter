"""Stage 'speech': write down what is said in every video, with when it was said.

Off until the user turns on "Search what is said and heard", which downloads
the speech and sound models. For each video: the sound is decoded at 16 kHz,
Silero VAD finds where someone speaks, and Whisper writes those parts down in
windows of up to 30 seconds. The lines go into the `speech` table and its
full-text index, so searching for words finds the video and the second.
"""

from __future__ import annotations

import logging
import sqlite3
import threading
from pathlib import Path

import numpy as np

from imagesorter import audio, tools
from imagesorter.ai import models as ai_models
from imagesorter.ai import speech as ai_speech
from imagesorter.ai.runtime import gpu_available
from imagesorter.db import data_dir_of, get_setting, setting_bool, transaction
from imagesorter.jobs import Stage, StepOff, WorkItem, check_stop

log = logging.getLogger(__name__)

class AudioOff(StepOff):
    pass


def enabled(conn: sqlite3.Connection) -> bool:
    return setting_bool(conn, "audio", False)


def speech_model(conn: sqlite3.Connection) -> ai_models.ModelSpec:
    """The chosen speech model; by default the large one, on the graphics card if there is one."""
    chosen = ai_speech.MODELS.get(get_setting(conn, "speech_model") or "")
    if chosen is None:
        chosen = ai_speech.TURBO_GPU if setting_bool(conn, "search_gpu", True) and gpu_available() else ai_speech.TURBO
    # One that does not load: another speech model that is downloaded, the smaller ones last.
    return ai_models.usable(data_dir_of(conn), chosen, (ai_speech.TURBO, ai_speech.TURBO_GPU, ai_speech.SMALL))


def check(conn: sqlite3.Connection) -> None:
    if not enabled(conn):
        raise AudioOff("Searching what is said and heard is off (Settings).")
    if not ai_models.is_ready(data_dir_of(conn), speech_model(conn)):
        raise AudioOff("Searching what is said needs its model; it is not downloaded yet (Settings).")
    why = ai_models.broken_note(speech_model(conn))
    if why:
        raise AudioOff(why)


_cache: dict[tuple, tuple[ai_speech.Whisper, ai_speech.Vad]] = {}
_cache_lock = threading.Lock()


def get_models(folder: Path, gpu: bool) -> tuple[ai_speech.Whisper, ai_speech.Vad]:
    key = (str(folder), gpu)
    with _cache_lock:
        if key not in _cache:
            _cache.clear()   # one speech model in memory at a time
            _cache[key] = (ai_speech.Whisper(folder, gpu=gpu), ai_speech.Vad(folder / "vad.onnx"))
        return _cache[key]


def release() -> None:
    with _cache_lock:
        _cache.clear()


def transcribe(whisper: ai_speech.Whisper, vad: ai_speech.Vad, samples: np.ndarray) -> tuple[list[ai_speech.Line], float, str | None]:
    """Lines (times in seconds of the whole recording), seconds of speech, main language."""
    spans = vad.speech(samples)
    speech_s = sum(e - s for s, e in spans)
    wins = ai_speech.windows(spans)
    if not wins:
        return [], 0.0, None
    rate = ai_speech.RATE
    # One language per video, from its longest stretch of speech: short bits are easy to
    # mistake, and Whisper given the wrong language translates instead of writing down.
    longest = max(wins, key=lambda w: w[1] - w[0])
    hidden = whisper.encode(samples[int(longest[0] * rate):int(longest[1] * rate)])
    language, _ = whisper.detect_language(hidden)
    lines: list[ai_speech.Line] = []
    for s, e in wins:
        check_stop()
        piece = samples[int(s * rate):int(e * rate)]
        res = whisper.transcribe_window(piece, language)
        for ln in ai_speech.keep(res):
            lines.append(ai_speech.Line(round(s + ln.start, 2), round(min(e, s + max(ln.end, ln.start + 0.5)), 2),
                                        ln.text, ln.logprob))
    return lines, speech_s, language


def run(conn: sqlite3.Connection, items: list[WorkItem]) -> dict[str, str | None]:
    spec = speech_model(conn)
    data_dir = data_dir_of(conn)
    if not ai_models.is_ready(data_dir, spec):
        raise AudioOff("The speech model is not downloaded yet.")
    whisper, vad = get_models(ai_models.model_dir(data_dir, spec), gpu=spec.gpu_only)
    ffmpeg = tools.find_ffmpeg(get_setting(conn, "ffmpeg"))
    if not ffmpeg:
        raise RuntimeError("FFmpeg not found")
    results: dict[str, str | None] = {}
    for item in items:
        check_stop()
        try:
            samples = audio.read(item.path, ffmpeg, ai_speech.RATE)
        except audio.NoAudio:
            _save(conn, item.content_id, False, [], 0.0, None, spec.id)
            results[item.content_id] = None
            continue
        except Exception as e:  # noqa: BLE001 - recorded per file
            results[item.content_id] = f"{type(e).__name__}: {e}"
            continue
        if audio.loudness_db(samples) < audio.SILENT_DB:
            lines, speech_s, lang = [], 0.0, None
        else:
            lines, speech_s, lang = transcribe(whisper, vad, samples)
        _save(conn, item.content_id, True, lines, speech_s, lang, spec.id)
        results[item.content_id] = None
        log.info("speech: %s: %d lines, %.0f s of speech (%s)", item.path, len(lines), speech_s, lang)
    return results


def _save(conn, cid: str, has_audio: bool, lines: list, speech_s: float, lang: str | None, model: str) -> None:
    with transaction(conn):
        conn.execute("DELETE FROM speech WHERE content_id=?", (cid,))
        conn.executemany(
            "INSERT INTO speech(content_id, t0, t1, text, lang) VALUES (?,?,?,?,?)",
            [(cid, ln.start, ln.end, ln.text, lang) for ln in lines],
        )
        conn.execute(
            "INSERT INTO media_audio(content_id, has_audio, speech_s, lang, speech_model) VALUES (?,?,?,?,?)"
            " ON CONFLICT(content_id) DO UPDATE SET has_audio=excluded.has_audio, speech_s=excluded.speech_s,"
            " lang=excluded.lang, speech_model=excluded.speech_model",
            (cid, int(has_audio), round(speech_s, 1), lang, model),
        )
        if lines:
            from imagesorter.stages.understand import redo_with_speech

            redo_with_speech(conn, cid)


def requeue(conn: sqlite3.Connection) -> int:
    """After switching speech models: write every video down again."""
    with transaction(conn):
        return conn.execute(
            "UPDATE stage_state SET status='pending', attempts=0, error=NULL, lease_until=NULL WHERE stage='speech'"
        ).rowcount


def lines_of(conn: sqlite3.Connection, content_id: str) -> list[dict]:
    return [{"t0": r[0], "t1": r[1], "text": r[2]} for r in conn.execute(
        "SELECT t0, t1, text FROM speech WHERE content_id=? ORDER BY t0", (content_id,))]


STAGE = Stage(
    name="speech",
    version=1,
    run=run,
    requires=("metadata",),
    kinds=("video",),
    batch_size=1,          # one video at a time: long ones take minutes
    lane="gpu",
    title="Listening to what is said",
    check=check,
)
