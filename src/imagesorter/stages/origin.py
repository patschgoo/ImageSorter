"""Stage 'origin': what a file is, next to where it came from.

`source_app` says where a file came from (camera folder, WhatsApp, Telegram...). This says
what it is: a photo or video taken with a camera, a screenshot, a screen recording, or a
picture downloaded or saved from the internet. A screenshot someone sent on WhatsApp is then
"WhatsApp" and "screenshot".

What decides it, in this order (the first that fits wins):
1. The name or folder of a screenshot or screen recording, in several languages, and iPhone's
   own note in the file (XMP UserComment "Screenshot").
2. Downloaded: Windows' note on files that browsers download (the "Mark of the Web", with the
   website), a downloads or saved-pictures folder, or a web picture format (WebP, GIF, AVIF)
   without camera data. A file with camera data from one of *your* cameras (one you have other
   photos from) stays a camera photo: that is your own photo, downloaded from a cloud.
3. Camera data (make and model), or a camera folder or camera file name.
4. Shape and format: a PNG exactly the size of a monitor, or a picture or video without camera
   data that is as tall as a phone screen (at least 1.9 times as tall as wide; cameras take
   4:3 and 16:9), is a screenshot or a screen recording.
Otherwise it stays unknown (most pictures received in a messenger).

Downloaded pictures get no place and lend none; screenshots and screen recordings lend none
(places.py). The viewer shows why a file got its kind.
"""

from __future__ import annotations

import json
import re
import sqlite3
from urllib.parse import urlparse

from imagesorter import kinds
from imagesorter.filenames import MESSAGING_APPS, classify
from imagesorter.jobs import Stage, WorkItem
from imagesorter.paths import IS_WINDOWS, long_path

KINDS = ("camera", "screenshot", "screen_recording", "download")

_SCREENSHOT_NAME = re.compile(
    r"^(?:screen[ _-]?shot|screenshot|bildschirmfoto|capture d.{1,2}[ée]cran|"
    r"captura de pantalla|captura de ecr[ãa]|schermafbeelding|schermata|zrzut ekranu|sn[íi]mek obrazovky|"
    r"skjermbilde|sk[äa]rmbild|n[äa]ytt[öo]kuva)",
    re.IGNORECASE,
)
_SCREENREC_NAME = re.compile(
    r"^(?:rpreplay|screen[ _-]?rec(?:ording|order)?|screenrecord|screen[ _-]capture|bildschirmaufnahme|"
    r"enregistrement de l.{1,2}[ée]cran|grabaci[óo]n de pantalla|schermopname|registrazione schermo)",
    re.IGNORECASE,
)
_SCREENSHOT_FOLDERS = ("screenshot", "bildschirmfoto", "schermafbeelding", "captures d")
_DOWNLOAD_FOLDERS = ("download", "saved pictures", "gespeicherte bilder", "images enregistrées", "pinterest",
                     "reddit", "twitter", "tumblr", "imgur", "9gag")
_WEB_FORMATS = ("image/webp", "image/gif", "image/avif")
_CAMERA_FOLDERS = ("dcim", "camera", "kamera")

# Monitors and laptops (either way round): a PNG of exactly this size is almost always a screenshot.
SCREENS = {tuple(sorted(s)) for s in [
    (1280, 720), (1280, 800), (1280, 1024), (1366, 768), (1440, 900), (1536, 864), (1600, 900), (1680, 1050),
    (1920, 1080), (1920, 1200), (2048, 1536), (2160, 1440), (2160, 1620), (2256, 1504), (2560, 1080),
    (2560, 1440), (2560, 1600), (2736, 1824), (2880, 1800), (2880, 1920), (3000, 2000), (3024, 1964),
    (3200, 1800), (3440, 1440), (3456, 2234), (3840, 1600), (3840, 2160), (5120, 1440), (5120, 2880),
    (2388, 1668), (2360, 1640), (2732, 2048), (2266, 1488), (2420, 1668),
]}
TALL = 1.9          # height / width: phones' screens are 19.5:9 to 21:9, camera pictures 4:3 or 16:9
MIN_SIDE = 480      # smaller pictures (icons, stickers) are not judged by shape


def _components(rel_paths: list[str]) -> list[str]:
    return [p.casefold() for rel in rel_paths for p in rel.replace("\\", "/").split("/")[:-1]]


def _names(rel_paths: list[str]) -> list[str]:
    return [rel.replace("\\", "/").rsplit("/", 1)[-1] for rel in rel_paths]


def mark_of_the_web(path: str) -> str | None:
    """The website Windows noted for a downloaded file ("" if it only says Internet), or None."""
    if not IS_WINDOWS:
        return None
    try:
        with open(long_path(path) + ":Zone.Identifier", encoding="utf-8", errors="replace") as fh:
            text = fh.read(4096)
    except OSError:
        return None
    zone = re.search(r"^ZoneId=(\d+)", text, re.MULTILINE)
    if not zone or int(zone.group(1)) < 3:      # 3 = Internet, 4 = restricted sites
        return None
    host = re.search(r"^HostUrl=(\S+)", text, re.MULTILINE)
    if not host:
        return None                              # e.g. unpacked from a downloaded zip: not a web picture
    url = host.group(1)
    if url.startswith(("about:", "file:")):
        return None
    return urlparse(url).hostname or ""


def detect(rel_paths: list[str], kind: str, mime: str | None, width: int | None, height: int | None,
           make: str | None, model: str | None, tags: dict, web_host: str | None = None,
           your_cameras: set[tuple[str, str]] | None = None) -> tuple[str | None, str | None]:
    """(kind, why) for one file. Pure: everything it needs is passed in."""
    names = _names(rel_paths)
    folders = _components(rel_paths)
    sources = {classify(rel) for rel in rel_paths}
    camera = " ".join(x for x in (make, model) if x).strip() or None
    rec_word = "screen recording" if kind == "video" else "screenshot"

    # 1. names, folders and iPhone's note
    if any(_SCREENREC_NAME.match(n) for n in names) or "screen_recording" in sources:
        return "screen_recording", "Its name says it is a screen recording."
    if any(_SCREENSHOT_NAME.match(n) for n in names) or "screenshot" in sources:
        return ("screen_recording" if kind == "video" else "screenshot"), f"Its name says it is a {rec_word}."
    note = str(tags.get("XMP:UserComment") or tags.get("EXIF:UserComment") or "").strip().casefold()
    if note == "screenshot":
        return "screenshot", "The phone marked it as a screenshot."
    if any(any(w in f for w in _SCREENSHOT_FOLDERS) for f in folders):
        return ("screen_recording" if kind == "video" else "screenshot"), f"It is in a folder of {rec_word}s."

    # 2. downloaded or saved from the internet
    yours = bool(camera) and (make or "", model or "") in (your_cameras or set())
    if not yours:
        if web_host is not None:
            where = f" from {web_host}" if web_host else ""
            return "download", f"Windows noted that it was downloaded{where}."
        folder = next((f for f in folders if any(w in f for w in _DOWNLOAD_FOLDERS)), None)
        if folder and not any(s in MESSAGING_APPS for s in sources if s):
            extra = f" and was taken with a camera you have no other photos from ({camera})" if camera else ""
            return "download", f"It is in a folder of downloads or saved pictures{extra}."
        if not camera and (mime or "").lower() in _WEB_FORMATS:
            fmt = (mime or "").split("/")[-1].upper()
            return "download", f"A {fmt} picture without camera data: pictures like this come from websites."

    # 3. a camera
    if camera:
        return "camera", f"Taken with a camera: {camera}."
    if "camera" in sources or any(f in _CAMERA_FOLDERS for f in folders):
        if not _tall(width, height, kind, mime):
            return "camera", "It is in a camera folder or has a camera's file name."

    # 4. the shape of a screen
    if width and height and min(width, height) >= MIN_SIDE:
        size = f"{width} × {height}"
        if kind == "photo" and (mime or "").lower() == "image/png" and tuple(sorted((width, height))) in SCREENS:
            return "screenshot", f"A PNG without camera data, exactly the size of a screen ({size})."
        if _tall(width, height, kind, mime):
            return ("screen_recording" if kind == "video" else "screenshot"), \
                f"No camera data, and shaped like a phone screen ({size})."
    return None, None


def _tall(width: int | None, height: int | None, kind: str, mime: str | None) -> bool:
    if not width or not height or min(width, height) < MIN_SIDE:
        return False
    if height >= TALL * width:
        return True
    # Landscape screenshots (games, videos) only as PNG: a wide JPEG is more likely a panorama.
    return kind == "photo" and (mime or "").lower() == "image/png" and width >= TALL * height


def your_cameras(conn: sqlite3.Connection) -> set[tuple[str, str]]:
    """Cameras with at least 3 photos or videos outside downloads folders: yours (or your family's)."""
    rows = conn.execute(
        "SELECT COALESCE(m.make,''), COALESCE(m.model,''), COUNT(*) FROM media m"
        " WHERE (m.make IS NOT NULL OR m.model IS NOT NULL) AND EXISTS (SELECT 1 FROM files f"
        "  WHERE f.content_id=m.content_id AND lower(f.rel_path) NOT LIKE '%download%')"
        " GROUP BY 1, 2 HAVING COUNT(*) >= 3"
    ).fetchall()
    return {(r[0], r[1]) for r in rows}


def run(conn: sqlite3.Connection, items: list[WorkItem]) -> dict[str, str | None]:
    cams = your_cameras(conn)
    out: dict[str, str | None] = {}
    rows = []
    for item in items:
        m = conn.execute("SELECT kind, mime, width, height, make, model, exif_json FROM media WHERE content_id=?",
                         (item.content_id,)).fetchone()
        if m is None:
            out[item.content_id] = "not in the library"
            continue
        rel_paths = [r[0] for r in conn.execute(
            "SELECT rel_path FROM files WHERE content_id=? ORDER BY file_id", (item.content_id,))] or [item.rel_path]
        try:
            tags = json.loads(m["exif_json"]) if m["exif_json"] else {}
        except ValueError:
            tags = {}
        host = mark_of_the_web(item.path)
        origin, why = detect(rel_paths, m["kind"], m["mime"], m["width"], m["height"], m["make"], m["model"],
                             tags, host, cams)
        rows.append((item.content_id, origin, why, host or None))
        out[item.content_id] = None
    conn.executemany("INSERT OR REPLACE INTO media_origin(content_id, origin, why, host) VALUES (?,?,?,?)", rows)
    return out


def after(conn: sqlite3.Connection) -> None:
    kinds.then_places(conn)   # kinds for files that say nothing; then places (downloads lend none)


STAGE = Stage(
    name="origin",
    version=1,
    run=run,
    requires=("metadata",),
    batch_size=500,
    lane="cpu",
    title="Telling photos from screenshots and downloads",
    after=after,
    after_title="Working out places",
)
