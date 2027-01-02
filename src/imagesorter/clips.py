"""Save a video moment as its own video, or send it to a video editor (Resolve, Premiere, Final Cut).

A moment is a part of a video: start and end in seconds. No editor is needed: by default
("video") one moment becomes a plain MP4, and the clip bin becomes one MP4 with all its
moments joined, which opens in any app (Clipchamp, Photos, VLC ...).

For an editor, one moment or every moment in the clip bin goes as one timeline, three ways:

- "list": an edit list only. FCP7 XML (Resolve and Premiere import it), FCPXML for Final Cut,
  and a CMX 3600 EDL for anything else. They point at the original videos, right at the
  moment, so nothing is copied and nothing takes space.
- "exact": a trimmed copy of each moment, re-encoded (H.264 + AAC in .mp4), frame-exact.
- "fast": a trimmed copy without re-encoding. It starts at the keyframe before the moment
  (up to a few seconds earlier); the edit list's in-point skips that part.

Copies get the "extra seconds" before and after as handles for transitions; the timeline
still starts and ends at the moment. The originals are never changed.

The clip bin (table clip_bin) collects moments from several videos, also marked on the phone.
On a NAS the export is a zip the browser downloads (copies only: the NAS's paths mean nothing
on the PC with the editor).
"""

from __future__ import annotations

import logging
import math
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import threading
import time
import zipfile
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path
from urllib.parse import quote
from xml.sax.saxutils import escape

from imagesorter import library
from imagesorter.db import transaction
from imagesorter.tools import CREATE_NO_WINDOW

log = logging.getLogger(__name__)

HOWS = ("list", "exact", "fast")
EDITORS = ("video", "resolve", "premiere", "fcp", "other")
EXTRAS = (0, 2, 5)
MAX_CLIPS = 200
MIN_LENGTH = 0.2
_BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f]')

# Frame rates editors know. Phones record 29.97 or 30 with a little wobble (29.98, 59.96 ...).
_RATES = (Fraction(24000, 1001), Fraction(24), Fraction(25), Fraction(30000, 1001), Fraction(30),
          Fraction(48), Fraction(50), Fraction(60000, 1001), Fraction(60), Fraction(100),
          Fraction(120000, 1001), Fraction(120))


class ClipError(ValueError):
    pass


def _safe(name: str | None, fallback: str) -> str:
    name = _BAD.sub("_", (name or "").strip()).strip(". ")
    return name[:80] or fallback


# -- the clip bin --------------------------------------------------------------------------------

def bin_list(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        "SELECT c.clip_id, c.content_id, c.start_s, c.end_s, c.label, c.source, c.added_at, m.duration_s,"
        " m.taken_local FROM clip_bin c JOIN media m USING (content_id) ORDER BY c.pos, c.clip_id").fetchall()
    out = []
    for r in rows:
        primary, files = library.files_of(conn, r["content_id"])
        path = primary or (files[0]["path"] if files else "")
        out.append({"clip": r["clip_id"], "id": r["content_id"].split(":", 1)[1], "cid": r["content_id"],
                    "start": r["start_s"], "end": r["end_s"], "label": r["label"], "source": r["source"],
                    "name": os.path.basename(path), "online": primary is not None,
                    "duration": r["duration_s"], "taken": r["taken_local"]})
    return out


def bin_count(conn: sqlite3.Connection) -> int:
    return conn.execute("SELECT COUNT(*) FROM clip_bin").fetchone()[0]


def check_moment(duration: float | None, start: float, end: float) -> tuple[float, float]:
    try:
        start, end = float(start), float(end)
    except (TypeError, ValueError) as e:
        raise ClipError("Pick a start and an end.") from e
    if not (math.isfinite(start) and math.isfinite(end)):
        raise ClipError("Pick a start and an end.")
    start = max(0.0, start)
    if duration:
        end = min(end, float(duration))
    if end - start < MIN_LENGTH:
        raise ClipError("The end must come after the start.")
    return round(start, 3), round(end, 3)


def around(duration: float | None, at: float | None) -> tuple[float, float]:
    """A moment around a second of the video: from 7 s before to 10 s after (the whole video if short)."""
    duration = float(duration or 0)
    if duration and duration <= 20:
        return 0.0, duration
    at = float(at or 0)
    start = max(0.0, at - 7)
    end = start + 17
    if duration and end > duration:
        end, start = duration, max(0.0, duration - 17)
    return round(start, 1), round(end, 1)


def bin_add(conn: sqlite3.Connection, cid: str, start: float, end: float, label: str | None, source: str) -> int:
    m = conn.execute("SELECT kind, duration_s FROM media WHERE content_id=?", (cid,)).fetchone()
    if m is None or m["kind"] != "video":
        raise ClipError("Only videos can go to the clip bin.")
    if bin_count(conn) >= MAX_CLIPS:
        raise ClipError(f"The clip bin is full ({MAX_CLIPS} moments). Send or clear it first.")
    start, end = check_moment(m["duration_s"], start, end)
    same = conn.execute("SELECT clip_id FROM clip_bin WHERE content_id=? AND abs(start_s-?)<0.5 AND abs(end_s-?)<0.5",
                        (cid, start, end)).fetchone()
    if same:
        return same[0]
    pos = conn.execute("SELECT COALESCE(MAX(pos), 0) + 1 FROM clip_bin").fetchone()[0]
    cur = conn.execute("INSERT INTO clip_bin (content_id, start_s, end_s, label, source, pos, added_at) VALUES (?,?,?,?,?,?,?)",
                       (cid, start, end, (label or "").strip()[:200] or None, source, pos, time.time()))
    return cur.lastrowid


def bin_change(conn: sqlite3.Connection, clip_id: int, start=None, end=None, label=None) -> None:
    r = conn.execute("SELECT c.start_s, c.end_s, m.duration_s FROM clip_bin c JOIN media m USING (content_id)"
                     " WHERE clip_id=?", (clip_id,)).fetchone()
    if r is None:
        raise ClipError("This moment is not in the clip bin any more.")
    s, e = check_moment(r["duration_s"], r["start_s"] if start is None else start, r["end_s"] if end is None else end)
    conn.execute("UPDATE clip_bin SET start_s=?, end_s=? WHERE clip_id=?", (s, e, clip_id))
    if label is not None:
        conn.execute("UPDATE clip_bin SET label=? WHERE clip_id=?", (str(label).strip()[:200] or None, clip_id))


def bin_remove(conn: sqlite3.Connection, clip_id: int) -> None:
    conn.execute("DELETE FROM clip_bin WHERE clip_id=?", (clip_id,))


def bin_order(conn: sqlite3.Connection, clip_ids: list[int]) -> None:
    with transaction(conn):
        for pos, cid in enumerate(clip_ids, 1):
            conn.execute("UPDATE clip_bin SET pos=? WHERE clip_id=?", (pos, int(cid)))


def bin_clear(conn: sqlite3.Connection) -> None:
    conn.execute("DELETE FROM clip_bin")


# -- what a video file is (frame rate, size, sound, timecode) --------------------------------------

@dataclass
class Probe:
    rate: Fraction = Fraction(30000, 1001)
    width: int = 1920
    height: int = 1080
    audio: bool = True
    channels: int = 2
    samplerate: int = 48000
    duration: float = 0.0
    tc_start: int = 0                   # frames: the camera's own timecode at the first frame


def snap_rate(fps: float) -> Fraction:
    return min(_RATES, key=lambda r: abs(float(r) - fps))


def _timebase(rate: Fraction) -> tuple[int, bool]:
    """FCP7 XML / EDL counting: 29.97 is timebase 30, NTSC."""
    if rate.denominator == 1001:
        return round(rate.numerator / 1000), True
    return int(rate), False


def probe(ffmpeg: str, path: str) -> Probe:
    """Read the video's frame rate, size and sound from FFmpeg's own report (no ffprobe needed)."""
    p = Probe()
    try:
        out = subprocess.run([ffmpeg, "-hide_banner", "-i", path], capture_output=True, timeout=60, check=False,
                             creationflags=CREATE_NO_WINDOW).stderr.decode("utf-8", "replace")
    except (OSError, subprocess.SubprocessError):
        return p
    m = re.search(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", out)
    if m:
        p.duration = int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3])
    video = re.search(r"Stream #\S+.*?: Video: .*", out)
    if video:
        line = video[0]
        size = re.search(r", (\d{2,5})x(\d{2,5})", line)
        if size:
            p.width, p.height = int(size[1]), int(size[2])
        fps = re.search(r"([\d.]+) fps", line) or re.search(r"([\d.]+) tbr", line)
        if fps:
            try:
                p.rate = snap_rate(float(fps[1]))
            except ValueError:
                pass
        rot = re.search(r"rotate\s*:\s*(-?\d+)", out) or re.search(r"rotation of (-?[\d.]+)", out)
        if rot and abs(round(float(rot[1]))) % 180 == 90:
            p.width, p.height = p.height, p.width
    audio = re.search(r"Stream #\S+.*?: Audio: .*", out)
    p.audio = audio is not None
    if audio:
        rate = re.search(r"(\d{4,6}) Hz", audio[0])
        if rate:
            p.samplerate = int(rate[1])
        p.channels = 1 if ", mono" in audio[0] else 2
    tc = re.search(r"timecode\s*:\s*(\d\d):(\d\d):(\d\d)[:;](\d\d)", out)
    if tc:
        base, _ = _timebase(p.rate)
        p.tc_start = ((int(tc[1]) * 60 + int(tc[2])) * 60 + int(tc[3])) * base + int(tc[4])
    return p


# -- the files for the editor -------------------------------------------------------------------

@dataclass
class Clip:
    name: str                   # the file's name, shown in the editor
    path: str                   # the file the edit list points at (the original, or the copy)
    probe: Probe
    src_in: float               # seconds into that file where the moment starts
    length: float               # seconds
    label: str = ""
    file_seconds: float = 0.0   # the file's length (for the editor's media duration)
    extra: dict = field(default_factory=dict)


def _frames(seconds: float, rate: Fraction) -> int:
    return round(Fraction(seconds).limit_denominator(100000) * rate)


def _tc(frames: int, timebase: int) -> str:
    f = frames % timebase
    s = frames // timebase
    return f"{s // 3600:02d}:{s // 60 % 60:02d}:{s % 60:02d}:{f:02d}"


def file_url(path: str) -> str:
    """file://localhost/D%3a/Videos/a%20b.mov: what Premiere writes, and Resolve reads."""
    p = path.replace("\\", "/")
    if not p.startswith("/"):
        p = "/" + p
    if p.startswith("//"):                       # \\NAS\share\... -> file://NAS/share/...
        return "file:" + quote(p, safe="/")
    return "file://localhost" + quote(p, safe="/")


def _rate_xml(rate: Fraction) -> str:
    base, ntsc = _timebase(rate)
    return f"<rate><timebase>{base}</timebase><ntsc>{'TRUE' if ntsc else 'FALSE'}</ntsc></rate>"


def fcp7_xml(title: str, clips: list[Clip]) -> str:
    """A sequence for Resolve and Premiere (Final Cut Pro 7 XML, xmeml version 4)."""
    seq_rate = clips[0].probe.rate
    first = clips[0].probe
    files: dict[str, str] = {}
    vitems, aitems = [], []
    at = 0
    for n, c in enumerate(clips, 1):
        r = c.probe.rate
        length = max(1, _frames(c.length, seq_rate))
        src_in = _frames(c.src_in, r)
        src_out = src_in + max(1, _frames(c.length, r))
        whole = max(src_out, _frames(c.file_seconds or c.probe.duration, r))
        fid = files.get(c.path)
        if fid is None:
            fid = files[c.path] = f"file-{len(files) + 1}"
            audio = (f"<audio><samplecharacteristics><depth>16</depth><samplerate>{c.probe.samplerate}</samplerate>"
                     f"</samplecharacteristics><channelcount>{c.probe.channels}</channelcount></audio>") if c.probe.audio else ""
            base, _ = _timebase(r)
            file_xml = (f'<file id="{fid}"><name>{escape(c.name)}</name><pathurl>{escape(file_url(c.path))}</pathurl>'
                        f"{_rate_xml(r)}<duration>{whole}</duration>"
                        f"<timecode>{_rate_xml(r)}<string>{_tc(c.probe.tc_start, base)}</string><frame>{c.probe.tc_start}</frame>"
                        f"<displayformat>NDF</displayformat></timecode>"
                        f"<media><video><samplecharacteristics>{_rate_xml(r)}<width>{c.probe.width}</width>"
                        f"<height>{c.probe.height}</height></samplecharacteristics></video>{audio}</media></file>")
        else:
            file_xml = f'<file id="{fid}"/>'
        name = escape(c.label or c.name)
        common = (f"<name>{name}</name><enabled>TRUE</enabled><duration>{whole}</duration>{_rate_xml(r)}"
                  f"<start>{at}</start><end>{at + length}</end><in>{src_in}</in><out>{src_out}</out>")
        links = f"<link><linkclipref>clipitem-v{n}</linkclipref><mediatype>video</mediatype><trackindex>1</trackindex><clipindex>{n}</clipindex></link>"
        vitems.append(f'<clipitem id="clipitem-v{n}">{common}{file_xml}'
                      + (links + f"<link><linkclipref>clipitem-a{n}</linkclipref><mediatype>audio</mediatype><trackindex>1</trackindex><clipindex>{n}</clipindex></link>"
                         if c.probe.audio else "") + "</clipitem>")
        if c.probe.audio:
            aitems.append(f'<clipitem id="clipitem-a{n}">{common}<file id="{fid}"/>'
                          f"<sourcetrack><mediatype>audio</mediatype><trackindex>1</trackindex></sourcetrack></clipitem>")
        at += length
    base, _ = _timebase(seq_rate)
    hour = 3600 * base
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n<xmeml version="4">'
            f'<sequence id="sequence-1"><name>{escape(title)}</name><duration>{at}</duration>{_rate_xml(seq_rate)}'
            f"<timecode>{_rate_xml(seq_rate)}<string>01:00:00:00</string><frame>{hour}</frame><displayformat>NDF</displayformat></timecode>"
            "<media><video><format><samplecharacteristics>"
            f"{_rate_xml(seq_rate)}<width>{first.width}</width><height>{first.height}</height>"
            "<pixelaspectratio>square</pixelaspectratio><fielddominance>none</fielddominance>"
            f"</samplecharacteristics></format><track>{''.join(vitems)}</track></video>"
            f"<audio><numOutputChannels>2</numOutputChannels><track>{''.join(aitems)}</track></audio>"
            "</media></sequence></xmeml>\n")


def _rt(frames: int, rate: Fraction) -> str:
    """FCPXML time: a whole number of frames, as a fraction of seconds."""
    t = Fraction(frames) / rate
    return f"{t.numerator}/{t.denominator}s" if t.denominator != 1 else f"{t.numerator}s"


def fcpxml(title: str, clips: list[Clip]) -> str:
    """A project for Final Cut Pro (FCPXML 1.9)."""
    formats: dict[tuple, str] = {}
    assets: dict[str, str] = {}
    res, spine = [], []
    ids = iter(range(1, 10_000))

    def fmt(p: Probe) -> str:
        key = (p.rate, p.width, p.height)
        if key not in formats:
            fid = formats[key] = f"r{next(ids)}"
            fd = 1 / p.rate
            res.append(f'<format id="{fid}" frameDuration="{fd.numerator}/{fd.denominator}s" width="{p.width}" height="{p.height}"/>')
        return formats[key]

    seq_fmt = fmt(clips[0].probe)
    seq_rate = clips[0].probe.rate
    at = 0
    for c in clips:
        r = c.probe.rate
        f = fmt(c.probe)
        aid = assets.get(c.path)
        if aid is None:
            aid = assets[c.path] = f"r{next(ids)}"
            whole = max(_frames(c.src_in + c.length, r), _frames(c.file_seconds or c.probe.duration, r))
            sound = f' hasAudio="1" audioSources="1" audioChannels="{c.probe.channels}" audioRate="{c.probe.samplerate}"' if c.probe.audio else ""
            res.append(f'<asset id="{aid}" name="{escape(c.name, {chr(34): "&quot;"})}" start="0s" duration="{_rt(whole, r)}"'
                       f' hasVideo="1" format="{f}"{sound}><media-rep kind="original-media" src="{escape(file_url(c.path).replace("file://localhost", "file://"), {chr(34): "&quot;"})}"/></asset>')
        length = max(1, _frames(c.length, seq_rate))
        spine.append(f'<asset-clip ref="{aid}" name="{escape(c.label or c.name, {chr(34): "&quot;"})}" offset="{_rt(at, seq_rate)}"'
                     f' start="{_rt(_frames(c.src_in, r), r)}" duration="{_rt(length, seq_rate)}" format="{f}"/>')
        at += length
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE fcpxml>\n<fcpxml version="1.9"><resources>'
            + "".join(res) + '</resources><library><event name="ImageSorter">'
            f'<project name="{escape(title, {chr(34): "&quot;"})}"><sequence format="{seq_fmt}" duration="{_rt(at, seq_rate)}"'
            ' tcStart="0s" tcFormat="NDF" audioLayout="stereo" audioRate="48k"><spine>'
            + "".join(spine) + "</spine></sequence></project></event></library></fcpxml>\n")


def edl(title: str, clips: list[Clip]) -> str:
    """A CMX 3600 edit list (non-drop timecode at the first clip's rate), with the file names as notes."""
    seq_rate = clips[0].probe.rate
    base, _ = _timebase(seq_rate)
    lines = [f"TITLE: {_safe(title, 'ImageSorter')[:70]}", "FCM: NON-DROP FRAME", ""]
    rec = 3600 * base
    for n, c in enumerate(clips, 1):
        src_in = c.probe.tc_start + _frames(c.src_in, seq_rate)
        length = max(1, _frames(c.length, seq_rate))
        reel = re.sub(r"[^A-Za-z0-9]", "", os.path.splitext(c.name)[0]).upper()[:8] or "AX"
        track = "AA/V" if c.probe.audio else "V"
        lines.append(f"{n:03d}  {reel:<8} {track:<5} C        {_tc(src_in, base)} {_tc(src_in + length, base)} "
                     f"{_tc(rec, base)} {_tc(rec + length, base)}")
        lines.append(f"* FROM CLIP NAME: {c.name}")
        lines.append(f"* SOURCE FILE: {c.path}")
        if c.label:
            lines.append(f"* COMMENT: {c.label}")
        lines.append("")
        rec += length
    return "\r\n".join(lines) + "\r\n"


def trim(ffmpeg: str, src: str, dest: Path, start: float, length: float, how: str, stop: threading.Event | None = None) -> None:
    """Copy [start, start+length] of src into dest: re-encoded ("exact") or cut at keyframes ("fast")."""
    if how == "exact":
        args = [ffmpeg, "-v", "error", "-y", "-ss", f"{start:.3f}", "-i", src, "-t", f"{length:.3f}",
                "-map", "0:v:0", "-map", "0:a:0?", "-c:v", "libx264", "-preset", "medium", "-crf", "18",
                "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(dest)]
    else:
        args = [ffmpeg, "-v", "error", "-y", "-ss", f"{start:.3f}", "-i", src, "-t", f"{length:.3f}",
                "-map", "0:v:0", "-map", "0:a?", "-c", "copy", "-avoid_negative_ts", "make_zero", str(dest)]
    _ffmpeg(args, dest, stop)


def _ffmpeg(args: list[str], dest: Path, stop: threading.Event | None) -> None:
    proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, creationflags=CREATE_NO_WINDOW)
    while True:
        try:
            _out, err = proc.communicate(timeout=0.5)
            break
        except subprocess.TimeoutExpired:
            if stop is not None and stop.is_set():
                proc.kill()
                proc.communicate()
                dest.unlink(missing_ok=True)
                raise ClipError("Stopped.") from None
    if proc.returncode != 0 or not dest.is_file() or dest.stat().st_size == 0:
        dest.unlink(missing_ok=True)
        msg = err.decode("utf-8", "replace").strip().splitlines()
        raise ClipError(f"FFmpeg could not cut the video: {msg[-1] if msg else 'unknown error'}")


def _free(dest: Path) -> Path:
    if not dest.exists():
        return dest
    k = 2
    while True:
        cand = dest.with_name(f"{dest.stem} ({k}){dest.suffix}")
        if not cand.exists():
            return cand
        k += 1


def trim_same(ffmpeg: str, src: str, dest: Path, start: float, length: float, like: Probe, has_audio: bool,
              stop: threading.Event | None = None) -> None:
    """A re-encoded part made to match `like` (size, frame rate, stereo sound), so parts can be joined."""
    fps = f"{like.rate.numerator}/{like.rate.denominator}"
    vf = (f"scale={like.width}:{like.height}:force_original_aspect_ratio=decrease,"
          f"pad={like.width}:{like.height}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={fps},format=yuv420p")
    args = [ffmpeg, "-v", "error", "-y", "-ss", f"{start:.3f}", "-i", src]
    if not has_audio:
        args += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
    args += ["-t", f"{length:.3f}", "-map", "0:v:0", "-map", "0:a:0" if has_audio else "1:a:0", "-vf", vf,
             "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-c:a", "aac", "-b:a", "192k",
             "-ar", "48000", "-ac", "2", str(dest)]
    _ffmpeg(args, dest, stop)


def join(ffmpeg: str, parts: list[Path], dest: Path, stop: threading.Event | None = None) -> None:
    """Parts made by trim_same, one after the other in one MP4 (no second encode)."""
    listing = dest.with_name(dest.name + ".txt")
    listing.write_text("".join("file '" + str(p).replace("'", "'\\''") + "'\n" for p in parts), encoding="utf-8")
    try:
        _ffmpeg([ffmpeg, "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(listing),
                 "-c", "copy", "-movflags", "+faststart", str(dest)], dest, stop)
    finally:
        listing.unlink(missing_ok=True)


# -- one export at a time, in the background ---------------------------------------------------------

class Exporter:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.state: dict = {"phase": "idle"}
        self._stop = threading.Event()

    def snapshot(self) -> dict:
        with self._lock:
            return {**self.state, "files": list(self.state.get("files", []))}

    def _set(self, **kw) -> None:
        with self._lock:
            self.state.update(kw)

    def cancel(self) -> None:
        self._stop.set()

    def start(self, items: list[dict], *, ffmpeg: str | None, folder: Path, title: str, how: str,
              editor: str, extra: float, zip_to: Path | None = None) -> None:
        """items: {"src", "name", "start", "end", "label"} in timeline order."""
        if how not in HOWS:
            raise ClipError("Unknown way to send.")
        if editor not in EDITORS:
            raise ClipError("Unknown video editor.")
        if not items:
            raise ClipError("No moments to send.")
        if editor == "video" and how == "list":
            how = "exact"          # a video of its own: always a real file
        if not ffmpeg:
            raise ClipError("FFmpeg is needed for this (Settings → Downloads and space).")
        if all(not it["src"] for it in items):
            raise ClipError("The videos are on drives that are not connected.")
        with self._lock:
            if self.state.get("phase") == "running":
                raise ClipError("Moments are being sent already. Wait for it to finish.")
            self.state = {"phase": "running", "done": 0, "total": len(items), "how": how, "editor": editor,
                          "title": title, "folder": str(folder), "files": [], "skipped": 0, "zip": None, "at": time.time()}
        self._stop.clear()
        threading.Thread(target=self._run, args=(items, ffmpeg, folder, title, how, editor, float(extra), zip_to),
                         name="clips-export", daemon=True).start()

    def _run(self, items, ffmpeg, folder: Path, title: str, how: str, editor: str, extra: float, zip_to) -> None:
        clips: list[Clip] = []
        skipped = 0
        stem = _safe(title, "Moments")
        try:
            folder.mkdir(parents=True, exist_ok=True)
            if editor == "video":
                self._run_video(items, ffmpeg, folder, stem, zip_to)
                return
            probes: dict[str, Probe] = {}
            for n, it in enumerate(items, 1):
                if self._stop.is_set():
                    raise ClipError("Stopped.")
                src = it["src"]
                if not src:
                    skipped += 1
                    self._set(done=n, skipped=skipped)
                    continue
                pr = probes.get(src) or probe(ffmpeg, src)
                probes[src] = pr
                start, end = float(it["start"]), float(it["end"])
                if pr.duration:
                    end = min(end, pr.duration)
                length = max(MIN_LENGTH, end - start)
                if how == "list":
                    clips.append(Clip(it["name"], src, pr, start, length, it.get("label") or "", pr.duration))
                else:
                    before = min(extra, start)
                    after = extra if not pr.duration else max(0.0, min(extra, pr.duration - end))
                    ext = ".mp4" if how == "exact" else (os.path.splitext(it["name"])[1].lower() or ".mp4")
                    dest = _free(folder / f"{stem} {n:02d} - {_safe(os.path.splitext(it['name'])[0], 'clip')}{ext}")
                    trim(ffmpeg, src, dest, start - before, before + length + after, how, self._stop)
                    cp = probe(ffmpeg, str(dest))
                    if how == "fast" and cp.duration:
                        # The copy starts at the keyframe before; the moment starts this far in.
                        lead = max(0.0, cp.duration - (length + after))
                    else:
                        lead = before
                    clips.append(Clip(dest.name, str(dest), cp, lead, length, it.get("label") or "", cp.duration))
                    self._add_file(dest.name, "copy")
                self._set(done=n, skipped=skipped)
            if not clips:
                raise ClipError("The videos are on drives that are not connected.")
            if zip_to is not None:
                # On a NAS: the copies' paths are the editor's folder after unzipping, so the lists use bare names.
                clips = [Clip(c.name, c.name, c.probe, c.src_in, c.length, c.label, c.file_seconds) for c in clips]
            outs = []
            if editor in ("resolve", "premiere"):
                outs.append((f"{stem}.xml", fcp7_xml(title, clips), "xml"))
            elif editor == "fcp":
                outs.append((f"{stem}.fcpxml", fcpxml(title, clips), "fcpxml"))
            outs.append((f"{stem}.edl", edl(title, clips), "edl"))
            for name, text, kind in outs:
                dest = _free(folder / name)
                dest.write_text(text, encoding="utf-8", newline="")
                self._add_file(dest.name, kind)
            if zip_to is not None:
                with zipfile.ZipFile(zip_to, "w", compression=zipfile.ZIP_STORED, allowZip64=True) as zf:
                    for f in self.snapshot()["files"]:
                        zf.write(folder / f["name"], f["name"])
                shutil.rmtree(folder, ignore_errors=True)
                self._set(zip=str(zip_to))
            self._set(phase="done", clips=len(clips), seconds=round(sum(c.length for c in clips), 1))
        except (ClipError, OSError) as e:
            log.warning("sending moments failed: %s", e)
            self._set(phase="stopped" if self._stop.is_set() else "failed", error=str(e))

    def _run_video(self, items, ffmpeg, folder: Path, stem: str, zip_to) -> None:
        """No editor: one moment is one MP4; several are joined into one MP4, in the bin's order."""
        live = [it for it in items if it["src"]]
        skipped = len(items) - len(live)
        if not live:
            raise ClipError("The videos are on drives that are not connected.")
        dest = _free(folder / f"{stem}.mp4")
        seconds = 0.0
        if len(live) == 1:
            it = live[0]
            length = max(MIN_LENGTH, float(it["end"]) - float(it["start"]))
            trim(ffmpeg, it["src"], dest, float(it["start"]), length, "exact", self._stop)
            seconds = length
            self._set(done=len(items), skipped=skipped)
            used = 1
        else:
            probes = {it["src"]: probe(ffmpeg, it["src"]) for it in live}
            like = probes[live[0]["src"]]
            work = Path(tempfile.mkdtemp(prefix=".parts-", dir=folder))
            try:
                parts = []
                broken = 0
                for n, it in enumerate(live, 1):
                    if self._stop.is_set():
                        raise ClipError("Stopped.")
                    length = max(MIN_LENGTH, float(it["end"]) - float(it["start"]))
                    part = work / f"{n:03d}.mp4"
                    try:
                        trim_same(ffmpeg, it["src"], part, float(it["start"]), length, like, probes[it["src"]].audio, self._stop)
                    except ClipError as e:
                        if self._stop.is_set():
                            raise
                        log.warning("left out of the video: %s: %s", it["name"], e)   # damaged, or sound only
                        broken += 1
                        problem = e
                    else:
                        parts.append(part)
                        seconds += length
                    self._set(done=n, total=len(live) + 1, skipped=skipped, broken=broken)
                if not parts:
                    raise problem
                join(ffmpeg, parts, dest, self._stop)
                used = len(parts)
            finally:
                shutil.rmtree(work, ignore_errors=True)
        self._add_file(dest.name, "video")
        if zip_to is not None:
            with zipfile.ZipFile(zip_to, "w", compression=zipfile.ZIP_STORED, allowZip64=True) as zf:
                zf.write(dest, dest.name)
            shutil.rmtree(folder, ignore_errors=True)
            self._set(zip=str(zip_to))
        self._set(phase="done", clips=used, seconds=round(seconds, 1), done=len(items), total=len(items))

    def _add_file(self, name: str, kind: str) -> None:
        with self._lock:
            self.state["files"] = [*self.state.get("files", []), {"name": name, "kind": kind}]


def zip_dir(data_dir: Path) -> tuple[Path, Path]:
    """On a NAS: a work folder and the zip it becomes, under the app's data folder."""
    base = data_dir / "clips"
    base.mkdir(parents=True, exist_ok=True)
    for old in base.iterdir():          # last exports older than a day
        try:
            if time.time() - old.stat().st_mtime > 86400:
                if old.is_dir():
                    shutil.rmtree(old, ignore_errors=True)
                else:
                    old.unlink()
        except OSError:
            pass
    work = Path(tempfile.mkdtemp(prefix="export-", dir=base))
    return work, base / f"{work.name}.zip"
