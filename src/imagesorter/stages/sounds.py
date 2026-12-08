"""Stage 'sounds': one CLAP vector for every 10 seconds of a video's sound.

Turned on together with 'speech' ("Search what is said and heard"). The sound
is decoded at 48 kHz piece by piece, so long recordings never sit in memory
whole; silent pieces are skipped. Searching "dog barking" compares the text
with these vectors (imagesorter.search).
"""

from __future__ import annotations

import logging
import sqlite3
import threading
from pathlib import Path

from imagesorter import audio, tools
from imagesorter.ai import models as ai_models
from imagesorter.ai import sounds as ai_sounds
from imagesorter.db import data_dir_of, get_setting, setting_bool, transaction
from imagesorter.jobs import Stage, WorkItem, check_stop
from imagesorter.stages.speech import AudioOff, enabled
from imagesorter.stages.visual import to_blob

log = logging.getLogger(__name__)

BATCH = 8   # clips per model run


def check(conn: sqlite3.Connection) -> None:
    if not enabled(conn):
        raise AudioOff("Searching what is said and heard is off (Settings).")
    if not ai_models.is_ready(data_dir_of(conn), ai_sounds.CLAP):
        raise AudioOff("Searching sounds needs its model; it is not downloaded yet (Settings).")
    why = ai_models.broken_note(ai_sounds.CLAP)
    if why:
        raise AudioOff(why)


_model: dict[tuple, ai_sounds.Clap] = {}
_lock = threading.Lock()


def get_model(folder: Path, gpu: bool) -> ai_sounds.Clap:
    key = (str(folder), gpu)
    with _lock:
        if key not in _model:
            for m in _model.values():
                m.close()
            _model.clear()
            _model[key] = ai_sounds.Clap(folder, gpu=gpu)
        return _model[key]


def release() -> None:
    with _lock:
        for m in _model.values():
            m.close()
        _model.clear()


def vectors_for(clap: ai_sounds.Clap, pieces) -> list[tuple[float, bytes]]:
    """(start second, vector) for every 10 seconds that are not silent."""
    out: list[tuple[float, bytes]] = []
    batch: list[tuple[float, object]] = []

    def flush() -> None:
        if batch:
            vecs = clap.embed_audio([c for _, c in batch])
            out.extend((t, to_blob(v)) for (t, _), v in zip(batch, vecs, strict=True))
            batch.clear()

    t = 0.0
    for piece in pieces:
        check_stop()
        if len(piece) >= ai_sounds.RATE // 2 and audio.loudness_db(piece) >= audio.SILENT_DB:
            batch.append((t, piece))
            if len(batch) >= BATCH:
                flush()
        t += ai_sounds.CLIP_S
    flush()
    return out


def run(conn: sqlite3.Connection, items: list[WorkItem]) -> dict[str, str | None]:
    spec = ai_sounds.CLAP
    data_dir = data_dir_of(conn)
    if not ai_models.is_ready(data_dir, spec):
        raise AudioOff("The sound model is not downloaded yet.")
    clap = get_model(ai_models.model_dir(data_dir, spec), gpu=setting_bool(conn, "search_gpu", True))
    ffmpeg = tools.find_ffmpeg(get_setting(conn, "ffmpeg"))
    if not ffmpeg:
        raise RuntimeError("FFmpeg not found")
    results: dict[str, str | None] = {}
    for item in items:
        check_stop()
        has_audio = True
        try:
            rows = vectors_for(clap, audio.blocks(item.path, ffmpeg, ai_sounds.RATE, ai_sounds.CLIP_S))
        except audio.NoAudio:
            rows, has_audio = [], False
        except Exception as e:  # noqa: BLE001 - recorded per file
            results[item.content_id] = f"{type(e).__name__}: {e}"
            continue
        with transaction(conn):
            conn.execute("DELETE FROM sound_vectors WHERE content_id=? AND model=?", (item.content_id, spec.id))
            conn.executemany("INSERT INTO sound_vectors(content_id, model, t, vec) VALUES (?,?,?,?)",
                             [(item.content_id, spec.id, t, blob) for t, blob in rows])
            conn.execute(
                "INSERT INTO media_audio(content_id, has_audio) VALUES (?,?)"
                " ON CONFLICT(content_id) DO UPDATE SET has_audio=excluded.has_audio",
                (item.content_id, int(has_audio)),
            )
        results[item.content_id] = None
    return results


STAGE = Stage(
    name="sounds",
    version=1,
    run=run,
    requires=("metadata",),
    kinds=("video",),
    batch_size=4,
    lane="gpu",
    title="Listening to sounds",
    check=check,
)
