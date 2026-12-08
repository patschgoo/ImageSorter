"""Stage 'understand': what happens in each video, what each photo shows, and tags.

Off until the user turns on "Describe videos and photos", which downloads a
small vision-language model (ai/vlm.py). Then:

- A video is cut into parts where the picture changes (from the smart-search
  vectors every 2 seconds, if there are any, else every 30 seconds), at most
  MAX_PARTS of them. Each part gets a few frames and one or two sentences plus
  tags. A video with several parts also gets one summary of the whole.
- A photo gets one sentence and tags (if "photos too" is on: on the processor
  alone that takes a few seconds per photo).

The text goes into the `descriptions` table and its full-text index, the tags
into `media_tags`.
"""

from __future__ import annotations

import io
import logging
import sqlite3
import subprocess
import threading
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image

from imagesorter import tools
from imagesorter.ai import models as ai_models
from imagesorter.ai import vlm as ai_vlm
from imagesorter.ai.runtime import gpu_available
from imagesorter.db import data_dir_of, get_setting, setting_bool, transaction
from imagesorter.imaging import open_photo
from imagesorter.jobs import Stage, StepOff, WorkItem, check_stop

log = logging.getLogger(__name__)

MAX_PARTS = 12          # parts of one video that get their own description
PART_MIN_S = 6.0        # shorter parts are joined to their neighbour
PART_MAX_S = 60.0
FIXED_PART_S = 30.0     # without smart-search vectors
SCENE_CHANGE = 0.72     # a frame this unlike the part so far starts a new part
FRAMES_PER_PART = 6
FRAME_WIDTH = 448
VIDEO_PIXELS = 448 * 256    # per frame: about 112 picture tokens
PHOTO_PIXELS = 448 * 448    # about 196

SYSTEM = ("You write short, factual descriptions of personal photos and videos for a private search index. "
          "Describe only what is visible. Never guess the names of people.")
VIDEO_PROMPT = (
    "The pictures above are {n} frames from {what}, in order, with their times. Reply with JSON only:\n"
    '{{"summary": "one or two sentences: what happens", '
    '"tags": ["up to 8 short lowercase tags: objects, animals, food, activities, place, event"]}}'
)
PHOTO_PROMPT = (
    "Reply with JSON only:\n"
    '{"summary": "one sentence: what the photo shows", '
    '"tags": ["up to 8 short lowercase tags: objects, animals, food, activities, place, event"]}'
)
LANGUAGES = {"en": "English", "de": "Deutsch"}

SAID_PROMPT = (
    "\nWords heard during these frames (an automatic transcript, may be wrong): {said}\n"
    "Describe what the frames show, as always. Only if the words clearly fit the frames, add in a few words what "
    "the occasion or topic is. Do not quote the words, take no names from them, and give tags only for what "
    "the frames show."
)
SAID_MAX_CHARS = 500        # of speech per part in the prompt
SAID_MIN_WORDS = 4          # less is not worth describing a video again for
SAID_MARK = "+said"         # on descriptions.model: made with what is said

WHOLE_PROMPT = (
    "These are descriptions of the parts of one video, in order:\n{parts}\n"
    "Write one or two sentences about the whole video. Reply with JSON only: "
    '{{"summary": "..."}}'
)

# German: the whole request in German. Asking for German in an English request was not enough:
# Qwen3.5 then wrote video summaries in German but each part, the tags and photos in English.
# The JSON keys stay English.
PROMPTS = {
    "en": {"system": SYSTEM, "video": VIDEO_PROMPT, "photo": PHOTO_PROMPT, "said": SAID_PROMPT, "whole": WHOLE_PROMPT,
           "one": "a video", "part": "part {k} of {n} of a video"},
    "de": {
        "system": ("Du schreibst kurze, sachliche Beschreibungen privater Fotos und Videos für einen privaten "
                   "Suchindex. Beschreibe nur, was zu sehen ist. Rate nie die Namen von Personen. Schreibe immer "
                   "auf Deutsch."),
        "video": ("Die Bilder oben sind {n} Einzelbilder aus {what}, der Reihe nach, mit ihren Zeiten. "
                  "Antworte nur mit JSON:\n"
                  '{{"summary": "ein oder zwei Sätze auf Deutsch: was passiert", '
                  '"tags": ["bis zu 8 kurze deutsche Schlagwörter in Kleinbuchstaben: Dinge, Tiere, Essen, '
                  'Tätigkeiten, Ort, Anlass"]}}'),
        "photo": ("Antworte nur mit JSON:\n"
                  '{"summary": "ein Satz auf Deutsch: was das Foto zeigt", '
                  '"tags": ["bis zu 8 kurze deutsche Schlagwörter in Kleinbuchstaben: Dinge, Tiere, Essen, '
                  'Tätigkeiten, Ort, Anlass"]}'),
        "said": ("\nWährend dieser Bilder zu hören (automatische Mitschrift, kann falsch sein): {said}\n"
                 "Beschreibe wie immer, was die Bilder zeigen. Nur wenn die Worte klar zu den Bildern passen, ergänze "
                 "in wenigen Worten den Anlass oder das Thema. Zitiere die Worte nicht, übernimm keine Namen daraus "
                 "und gib Schlagwörter nur für das, was die Bilder zeigen."),
        "whole": ("Das sind Beschreibungen der Teile eines Videos, der Reihe nach:\n{parts}\n"
                  "Schreibe ein oder zwei Sätze auf Deutsch über das ganze Video. Antworte nur mit JSON: "
                  '{{"summary": "..."}}'),
        "one": "einem Video", "part": "Teil {k} von {n} eines Videos",
    },
}


class UnderstandOff(StepOff):
    pass


def enabled(conn: sqlite3.Connection) -> bool:
    return setting_bool(conn, "understand", False)


def language(conn: sqlite3.Connection) -> str:
    lang = get_setting(conn, "understand_lang") or "en"
    return lang if lang in LANGUAGES else "en"


def system_prompt(lang: str) -> str:
    return PROMPTS.get(lang, PROMPTS["en"])["system"]


def _prompts(system: str) -> dict:
    """The requests that go with a system prompt (it says which language)."""
    return next((p for p in PROMPTS.values() if p["system"] == system), PROMPTS["en"])


def photos_too(conn: sqlite3.Connection) -> bool:
    """By default photos are described only with a graphics card (seconds each without)."""
    return setting_bool(conn, "understand_photos", gpu_available())


def model(conn: sqlite3.Connection) -> ai_vlm.VlmSpec:
    """The model chosen in Settings, else the one for this PC: Qwen3-VL with a graphics card,
    Qwen3.5 on the processor."""
    chosen = ai_vlm.MODELS.get(get_setting(conn, "understand_model") or "")
    chosen = chosen or ai_vlm.default(gpu_available() and setting_bool(conn, "search_gpu", True))
    # One that does not load: the other model, when it is downloaded.
    return ai_models.usable(data_dir_of(conn), chosen, tuple(ai_vlm.MODELS.values()))


def check(conn: sqlite3.Connection) -> None:
    if not enabled(conn):
        raise UnderstandOff("Describing videos and photos is off (Settings).")
    if not ai_models.is_ready(data_dir_of(conn), model(conn)):
        raise UnderstandOff("Describing videos and photos needs its model; it is not downloaded yet (Settings).")
    why = ai_models.broken_note(model(conn))
    if why:
        raise UnderstandOff(why)


# -- the model, one at a time, and room for it on the graphics card -------------------------
_cache: dict[tuple, ai_vlm.Vlm] = {}
_cache_lock = threading.Lock()


def get_model(folder: Path, spec: ai_vlm.VlmSpec, gpu: bool) -> ai_vlm.Vlm:
    key = (str(folder), spec.id, gpu)
    with _cache_lock:
        if key not in _cache:
            _cache.clear()
            if gpu:
                _free_graphics_card()
            _cache[key] = ai_vlm.Vlm(spec, folder, gpu=gpu)
        return _cache[key]


def release(conn: sqlite3.Connection | None = None) -> None:
    """Free the model's memory (after a round of indexing, or when it is turned off)."""
    with _cache_lock:
        _cache.clear()


def _free_graphics_card() -> None:
    """The steps before this one leave their models loaded; on an 8 GB card they would not
    all fit next to this one. They load again when they are needed."""
    from imagesorter.stages import sounds, speech

    speech.release()
    sounds.release()
    from imagesorter.ai import runtime

    runtime.release_vision()


# -- parts of a video ---------------------------------------------------------------------
@dataclass
class Part:
    t0: float
    t1: float


def parts_from_vectors(times: list[float], vecs: np.ndarray, duration: float) -> list[Part]:
    """Cut where the picture changes (cosine against the running mean of the part)."""
    if not times:
        return fixed_parts(duration)
    bounds = [0.0]
    mean = vecs[0].astype(np.float32).copy()
    count = 1
    for t, v in zip(times[1:], vecs[1:]):
        long_enough = t - bounds[-1] >= PART_MIN_S
        m = mean / max(float(np.linalg.norm(mean)), 1e-6)
        if long_enough and (float(v @ m) < SCENE_CHANGE or t - bounds[-1] >= PART_MAX_S):
            bounds.append(float(t))
            mean = v.astype(np.float32).copy()
            count = 1
        else:
            mean += v
            count += 1
    parts = [Part(a, b) for a, b in zip(bounds, bounds[1:] + [max(duration, bounds[-1] + 1.0)])]
    # A short last part goes to the one before.
    if len(parts) > 1 and parts[-1].t1 - parts[-1].t0 < PART_MIN_S:
        last = parts.pop()
        parts[-1].t1 = last.t1
    return _at_most(parts, MAX_PARTS)


def fixed_parts(duration: float) -> list[Part]:
    duration = max(duration, 1.0)
    n = max(1, round(duration / FIXED_PART_S))
    step = duration / n
    return _at_most([Part(i * step, (i + 1) * step) for i in range(n)], MAX_PARTS)


def _at_most(parts: list[Part], limit: int) -> list[Part]:
    """Join the shortest neighbouring parts until there are at most `limit`."""
    parts = [Part(p.t0, p.t1) for p in parts]
    while len(parts) > limit:
        i = min(range(len(parts) - 1), key=lambda k: parts[k + 1].t1 - parts[k].t0)
        nxt = parts.pop(i + 1)
        parts[i].t1 = nxt.t1
    return parts


def frame_times(part: Part, n: int = FRAMES_PER_PART) -> list[float]:
    length = part.t1 - part.t0
    n = max(2, min(n, int(length // 2) + 1))
    return [round(part.t0 + length * (k + 0.5) / n, 2) for k in range(n)]


def grab(ffmpeg: str, path: str, t: float, width: int = FRAME_WIDTH) -> Image.Image:
    raw = subprocess.run(
        [ffmpeg, "-hide_banner", "-nostdin", "-v", "error", "-ss", f"{t:.2f}", "-i", path,
         "-frames:v", "1", "-an", "-vf", f"scale={width}:-2", "-f", "image2pipe", "-c:v", "png", "-"],
        capture_output=True, stdin=subprocess.DEVNULL, timeout=120, creationflags=tools.CREATE_NO_WINDOW,
    ).stdout
    if not raw:
        raise RuntimeError(f"no frame at {t:.1f} s")
    with Image.open(io.BytesIO(raw)) as img:
        return img.convert("RGB")


def clock(t: float) -> str:
    t = int(t)
    return f"{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d}" if t >= 3600 else f"{t // 60}:{t % 60:02d}"


# -- the step -------------------------------------------------------------------------------
@dataclass
class Described:
    text: str
    tags: list[str]
    t0: float | None = None
    t1: float | None = None


def said_in(lines: list[dict], part: Part) -> str:
    """What is said during a part, as one text (cut at SAID_MAX_CHARS)."""
    text = " ".join(ln["text"].strip() for ln in lines if ln["t0"] < part.t1 and ln["t1"] > part.t0).strip()
    if len(text) > SAID_MAX_CHARS:
        text = text[:SAID_MAX_CHARS].rsplit(" ", 1)[0] + " …"
    return text


def describe_video(m: ai_vlm.Vlm, ffmpeg: str, path: str, parts: list[Part],
                   said: list[dict] | None = None, system: str = SYSTEM) -> list[Described]:
    """One description per part, plus one for the whole video if there are several parts.

    `said`: the video's transcript lines (t0, t1, text), if it was written down; each
    part's prompt gets what is said during it.
    """
    out: list[Described] = []
    for k, part in enumerate(parts):
        check_stop()
        pics = []
        for t in frame_times(part):
            try:
                pics.append(ai_vlm.Picture(grab(ffmpeg, path, t), f"{clock(t)} "))
            except Exception:  # noqa: BLE001 - a frame that cannot be read is left out
                log.debug("no frame at %.1f in %s", t, path, exc_info=True)
        if not pics:
            continue
        ask = _prompts(system)
        what = ask["one"] if len(parts) == 1 else ask["part"].format(k=k + 1, n=len(parts))
        prompt = ask["video"].format(n=len(pics), what=what)
        spoken = said_in(said or [], part)
        if spoken:
            prompt += ask["said"].format(said=f'"{spoken}"')
        res = m.generate(pics, prompt, system=system,
                         max_pixels=VIDEO_PIXELS, max_new=180, should_stop=check_stop)
        js = ai_vlm.parse_json(res.text) or {}
        text = ai_vlm.clean_summary(js.get("summary"))
        if text:
            out.append(Described(text, ai_vlm.clean_tags(js.get("tags")), part.t0, part.t1))
    if not out:
        raise RuntimeError("the model gave no description")
    if len(out) == 1:
        d = out[0]
        return [Described(d.text, d.tags)]
    listing = "\n".join(f"{clock(d.t0 or 0)}: {d.text}" for d in out)
    res = m.generate([], _prompts(system)["whole"].format(parts=listing), system=system, max_new=120,
                     should_stop=check_stop)
    whole = ai_vlm.clean_summary((ai_vlm.parse_json(res.text) or {}).get("summary")) or out[0].text
    return [Described(whole, top_tags([d.tags for d in out])), *out]


def top_tags(lists: list[list[str]], limit: int = 12) -> list[str]:
    """The tags of all parts, the most frequent first (ties: the order they first came)."""
    seen: dict[str, list[int]] = {}
    for i, tags in enumerate(lists):
        for j, t in enumerate(tags):
            s = seen.setdefault(t, [0, i * 100 + j])
            s[0] += 1
    return [t for t, _ in sorted(seen.items(), key=lambda kv: (-kv[1][0], kv[1][1]))][:limit]


def describe_photo(m: ai_vlm.Vlm, img: Image.Image, system: str = SYSTEM) -> Described:
    res = m.generate([ai_vlm.Picture(img)], _prompts(system)["photo"], system=system, max_pixels=PHOTO_PIXELS,
                     max_new=120, should_stop=check_stop)
    js = ai_vlm.parse_json(res.text) or {}
    text = ai_vlm.clean_summary(js.get("summary"))
    if not text:
        raise RuntimeError("the model gave no description")
    return Described(text, ai_vlm.clean_tags(js.get("tags")))


def video_parts(conn: sqlite3.Connection, cid: str, duration: float) -> list[Part]:
    from imagesorter.stages.visual import active_model, from_blob

    rows = conn.execute("SELECT t, vec FROM vectors WHERE content_id=? AND model=? AND t>=0 ORDER BY t",
                        (cid, active_model(conn).id)).fetchall()
    if len(rows) < 2:
        return fixed_parts(duration)
    times = [float(r[0]) for r in rows]
    vecs = np.stack([from_blob(r[1]).astype(np.float32) for r in rows])
    return parts_from_vectors(times, vecs, max(duration, times[-1] + 1.0))


def run(conn: sqlite3.Connection, items: list[WorkItem]) -> dict[str, str | None]:
    spec = model(conn)
    data_dir = data_dir_of(conn)
    if not ai_models.is_ready(data_dir, spec):
        raise UnderstandOff("The model for describing is not downloaded yet.")
    want_photos = photos_too(conn)
    results: dict[str, str | None] = {}
    todo = [i for i in items if i.kind == "video" or want_photos]
    for i in items:
        if i not in todo:
            results[i.content_id] = None     # photos stay without a description; see requeue_photos()
    if not todo:
        return results
    m = get_model(ai_models.model_dir(data_dir, spec), spec, gpu=setting_bool(conn, "search_gpu", True))
    ffmpeg = tools.find_ffmpeg(get_setting(conn, "ffmpeg"))
    exiftool = tools.find_exiftool(get_setting(conn, "exiftool"))
    system = system_prompt(language(conn))
    for item in todo:
        check_stop()
        said: list[dict] = []
        try:
            if item.kind == "video":
                if not ffmpeg:
                    raise RuntimeError("FFmpeg not found")
                row = conn.execute("SELECT duration_s FROM media WHERE content_id=?", (item.content_id,)).fetchone()
                parts = video_parts(conn, item.content_id, float(row[0] or 0) if row else 0.0)
                said = _worth_saying(speech_lines(conn, item.content_id))
                described = describe_video(m, ffmpeg, item.path, parts, said, system)
            else:
                described = [describe_photo(m, open_photo(item.path, 900, exiftool), system)]
        except Exception as e:  # noqa: BLE001 - recorded per file
            results[item.content_id] = f"{type(e).__name__}: {e}"
            continue
        save(conn, item.content_id, described, spec.id + (SAID_MARK if item.kind == "video" and said else ""))
        results[item.content_id] = None
        log.info("understand: %s: %s", item.path, described[0].text)
    return results


def speech_lines(conn: sqlite3.Connection, cid: str) -> list[dict]:
    from imagesorter.stages.speech import lines_of

    return lines_of(conn, cid)


def _worth_saying(lines: list[dict]) -> list[dict]:
    return lines if sum(len(ln["text"].split()) for ln in lines) >= SAID_MIN_WORDS else []


def redo_with_speech(conn: sqlite3.Connection, cid: str) -> bool:
    """A video was described before what is said in it was known: describe it again.

    Called by the speech step (inside its transaction) after it wrote a video down.
    """
    if not _worth_saying(speech_lines(conn, cid)):
        return False
    return conn.execute(
        "UPDATE stage_state SET status='pending', attempts=0, error=NULL, lease_until=NULL"
        " WHERE stage='understand' AND content_id=? AND status='done'"
        " AND EXISTS (SELECT 1 FROM descriptions d WHERE d.content_id=? AND d.model NOT LIKE ?)",
        (cid, cid, "%" + SAID_MARK)).rowcount > 0


def save(conn: sqlite3.Connection, cid: str, described: list[Described], model_id: str) -> None:
    with transaction(conn):
        conn.execute("DELETE FROM descriptions WHERE content_id=?", (cid,))
        conn.execute("DELETE FROM media_tags WHERE content_id=?", (cid,))
        conn.executemany(
            "INSERT INTO descriptions(content_id, t0, t1, text, tags, model) VALUES (?,?,?,?,?,?)",
            [(cid, d.t0, d.t1, d.text, ", ".join(d.tags), model_id) for d in described],
        )
        tags = dict.fromkeys(t for d in described for t in d.tags)
        conn.executemany("INSERT OR IGNORE INTO media_tags(content_id, tag) VALUES (?,?)", [(cid, t) for t in tags])


def requeue(conn: sqlite3.Connection, kind: str | None = None) -> int:
    """Describe again (after a model change, or photos after "photos too" was turned on)."""
    sql = "UPDATE stage_state SET status='pending', attempts=0, error=NULL, lease_until=NULL WHERE stage='understand'"
    args: tuple = ()
    if kind:
        sql += " AND content_id IN (SELECT content_id FROM media WHERE kind=?)"
        args = (kind,)
        if kind == "photo":
            sql += " AND content_id NOT IN (SELECT content_id FROM descriptions)"
    with transaction(conn):
        return conn.execute(sql, args).rowcount


def forget(conn: sqlite3.Connection) -> None:
    with transaction(conn):
        conn.execute("DELETE FROM descriptions")
        conn.execute("DELETE FROM media_tags")
        conn.execute(
            "UPDATE stage_state SET status='pending', attempts=0, error=NULL, lease_until=NULL WHERE stage='understand'")


def of(conn: sqlite3.Connection, cid: str) -> dict | None:
    rows = conn.execute("SELECT t0, t1, text, tags FROM descriptions WHERE content_id=? ORDER BY t0 IS NOT NULL, t0",
                        (cid,)).fetchall()
    if not rows:
        return None
    whole = rows[0] if rows[0][0] is None else None
    parts = [{"t0": r[0], "t1": r[1], "text": r[2]} for r in rows if r[0] is not None]
    tags = [r[0] for r in conn.execute("SELECT tag FROM media_tags WHERE content_id=? ORDER BY rowid", (cid,))]
    return {"summary": whole[2] if whole else (parts[0]["text"] if parts else ""), "parts": parts, "tags": tags}


STAGE = Stage(
    name="understand",
    version=1,
    run=run,
    requires=("metadata",),
    kinds=("photo", "video"),
    batch_size=4,
    lane="gpu",
    title="Describing videos and photos",
    check=check,
    after=release,
)
