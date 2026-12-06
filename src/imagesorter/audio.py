"""The sound of a video, decoded by FFmpeg into numbers (mono, at a given rate)."""

from __future__ import annotations

import subprocess
import tempfile
from collections.abc import Iterator

import numpy as np

from imagesorter.paths import long_path
from imagesorter.tools import CREATE_NO_WINDOW

MAX_SECONDS = 3 * 3600      # longer recordings: only the first three hours
SILENT_DB = -60.0           # quieter than this is treated as silence


class NoAudio(Exception):
    """The file has no sound track."""


def _cmd(path: str, ffmpeg: str, rate: int, max_seconds: float | None) -> list[str]:
    cmd = [ffmpeg, "-hide_banner", "-nostdin", "-v", "error", "-i", long_path(path),
           "-map", "0:a:0", "-vn", "-sn", "-dn", "-ac", "1", "-ar", str(rate)]
    if max_seconds:
        cmd += ["-t", f"{max_seconds:.3f}"]
    return cmd + ["-f", "s16le", "-"]


def _no_audio(stderr: bytes) -> bool:
    s = stderr.decode("utf-8", "replace").lower()
    return "matches no streams" in s or "does not contain any stream" in s


def read(path: str, ffmpeg: str, rate: int, max_seconds: float | None = MAX_SECONDS) -> np.ndarray:
    """The whole sound track as float32 in [-1, 1]. Raises NoAudio when there is none."""
    proc = subprocess.run(_cmd(path, ffmpeg, rate, max_seconds), stdin=subprocess.DEVNULL, capture_output=True,
                          timeout=3600, check=False, creationflags=CREATE_NO_WINDOW)
    if proc.returncode != 0 and not proc.stdout:
        if _no_audio(proc.stderr):
            raise NoAudio
        raise RuntimeError("FFmpeg could not read the sound: " + proc.stderr.decode("utf-8", "replace")[-300:])
    return np.frombuffer(proc.stdout, dtype=np.int16).astype(np.float32) / 32768.0


def blocks(path: str, ffmpeg: str, rate: int, seconds: float,
           max_seconds: float | None = MAX_SECONDS) -> Iterator[np.ndarray]:
    """The sound track in pieces of `seconds` (the last may be shorter), without holding it all.

    Raises NoAudio (on the first piece) when there is no sound track.
    """
    # FFmpeg's messages go to a file, not a pipe: a full pipe nobody reads would stop FFmpeg.
    errors = tempfile.TemporaryFile()
    proc = subprocess.Popen(_cmd(path, ffmpeg, rate, max_seconds), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=errors, creationflags=CREATE_NO_WINDOW)
    size = int(rate * seconds) * 2
    got_any = False
    try:
        while True:
            data = proc.stdout.read(size)
            if not data:
                break
            got_any = True
            yield np.frombuffer(data[:len(data) // 2 * 2], dtype=np.int16).astype(np.float32) / 32768.0
        proc.wait(timeout=60)
        if not got_any:
            errors.seek(0)
            err = errors.read()
            if _no_audio(err):
                raise NoAudio
            if proc.returncode != 0:
                raise RuntimeError("FFmpeg could not read the sound: " + err.decode("utf-8", "replace")[-300:])
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.stdout.close()
        errors.close()


def loudness_db(samples: np.ndarray) -> float:
    """Average loudness in dB below full scale (-inf for digital silence)."""
    if len(samples) == 0:
        return float("-inf")
    rms = float(np.sqrt(np.mean(np.square(samples, dtype=np.float64))))
    return 20.0 * np.log10(rms) if rms > 0 else float("-inf")
