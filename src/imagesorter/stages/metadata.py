"""Stage 'metadata': date, time zone, GPS, camera and size via ExifTool.

Time is taken from the most trustworthy source that exists, in this order:
EXIF capture time (with its time zone if the phone wrote one), the QuickTime
creation date phones put in videos, XMP, the UTC creation date of videos,
the file name (the only date WhatsApp and Telegram leave), and finally the
file's modified time. `time_source` records which one was used, so later
stages (and you) can tell a sure date from a guess. Afterwards dates.py gives
files without a date of their own one from the files taken just before and
after (time_source 'nearby').

Without ExifTool (not installed yet, removed, blocked by antivirus), files are
read the basic way instead: photo EXIF with Pillow (date, zone, GPS, camera,
size) and video tags with FFmpeg (creation date, GPS, length, size). That
covers what phones and cameras usually write. Those files are marked and read
again with ExifTool as soon as it is there (requeue_basic).
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import subprocess
import tempfile
from datetime import datetime, timedelta

from imagesorter import clock, tools
from imagesorter.db import get_setting, transaction
from imagesorter.filenames import FilenameInfo, classify, parse_name, utc_to_local_guess
from imagesorter.jobs import Stage, WorkItem
from imagesorter.paths import IS_WINDOWS, long_path


class ToolMissing(RuntimeError):
    pass


INSTALL_HINT = (
    "ExifTool was not found. Install it with:\n"
    "    winget install OliverBetz.ExifTool\n"
    "then open a new terminal. Or point ImageSorter at it:\n"
    "    imagesorter config exiftool \"C:\\path\\to\\exiftool.exe\""
)


def find_exiftool(conn: sqlite3.Connection | None = None) -> str:
    configured = get_setting(conn, "exiftool") if conn is not None else None
    found = tools.find_exiftool(configured)
    if not found:
        raise ToolMissing(INSTALL_HINT)
    return found


def check(conn: sqlite3.Connection) -> None:
    """Never off: without ExifTool the basic reading is used (see the module docstring)."""


# --- reading without ExifTool -------------------------------------------------

BASIC = "ImageSorter:Reader"        # in exif_json of files read without ExifTool
_EXIF_IFD, _GPS_IFD = 0x8769, 0x8825
_EXIF_NAMES = {271: "Make", 272: "Model", 274: "Orientation", 306: "ModifyDate", 36867: "DateTimeOriginal",
               36868: "CreateDate", 36880: "OffsetTime", 36881: "OffsetTimeOriginal", 36882: "OffsetTimeDigitized",
               37521: "SubSecTimeOriginal", 37522: "SubSecTimeDigitized"}


def _ratio(v) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError, ZeroDivisionError):
        return None


def _dms(v) -> float | None:
    try:
        d, m, sec = (float(x) for x in v)
    except (TypeError, ValueError, ZeroDivisionError):
        return None
    return d + m / 60 + sec / 3600


def read_photo_basic(path: str) -> dict:
    """ExifTool-like tags of a photo from Pillow (HEIC too, with pi-heif)."""
    from PIL import Image

    from imagesorter import imaging  # noqa: F401 - registers the HEIC opener

    tags: dict = {BASIC: "basic"}
    with Image.open(long_path(path)) as img:
        tags["File:ImageWidth"], tags["File:ImageHeight"] = img.size
        mime = Image.MIME.get(img.format or "")
        if mime:
            tags["File:MIMEType"] = mime
        exif = img.getexif()
        merged = dict(exif)
        try:
            merged.update(exif.get_ifd(_EXIF_IFD))
        except (KeyError, ValueError, TypeError):
            pass
        for tag, name in _EXIF_NAMES.items():
            v = merged.get(tag)
            if isinstance(v, bytes):
                v = v.decode("ascii", "replace")
            if isinstance(v, str):
                v = v.strip("\x00 ").strip()
            if v not in (None, ""):
                tags["EXIF:" + name] = v if not hasattr(v, "numerator") else _ratio(v)
        try:
            gps = exif.get_ifd(_GPS_IFD)
        except (KeyError, ValueError, TypeError):
            gps = {}
        lat, lon = _dms(gps.get(2)), _dms(gps.get(4))
        if lat is not None and lon is not None:
            tags["EXIF:GPSLatitude"], tags["EXIF:GPSLongitude"] = lat, lon
            tags["EXIF:GPSLatitudeRef"] = str(gps.get(1) or "N")
            tags["EXIF:GPSLongitudeRef"] = str(gps.get(3) or "E")
            alt = _ratio(gps.get(6))
            if alt is not None:
                tags["EXIF:GPSAltitude"] = alt
                ref = gps.get(5)
                tags["EXIF:GPSAltitudeRef"] = int.from_bytes(ref, "little") if isinstance(ref, bytes) else ref
    return tags


_FF_TAG = re.compile(r"^\s*([A-Za-z0-9_.\-]+)\s*:\s*(.+?)\s*$")
_FF_DURATION = re.compile(r"Duration:\s*(\d+):(\d{2}):(\d{2}(?:\.\d+)?)")
_FF_SIZE = re.compile(r"Video:.*?(\d{2,5})x(\d{2,5})")
_FF_ROTATION = re.compile(r"rotation of (-?\d+(?:\.\d+)?) degrees")


def parse_ffmpeg_info(text: str) -> dict:
    """ExifTool-like tags from what `ffmpeg -i` prints about a video (pure function)."""
    tags: dict = {BASIC: "basic"}
    m = _FF_DURATION.search(text)
    if m:
        tags["QuickTime:Duration"] = round(int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3]), 3)
    m = _FF_SIZE.search(text)
    if m:
        tags["QuickTime:ImageWidth"], tags["QuickTime:ImageHeight"] = int(m[1]), int(m[2])
    m = _FF_ROTATION.search(text)
    rotation = abs(round(float(m[1]))) % 360 if m else None
    for line in text.splitlines():
        t = _FF_TAG.match(line)
        if not t:
            continue
        key, value = t[1].lower(), t[2]
        if key == "com.apple.quicktime.creationdate" and "QuickTime:CreationDate" not in tags:
            tags["QuickTime:CreationDate"] = value            # local time with its zone (iPhone)
        elif key == "creation_time" and "QuickTime:CreateDate" not in tags:
            p = parse_dt(value)
            if p:                                             # UTC, like ExifTool's QuickTime:CreateDate
                tags["QuickTime:CreateDate"] = p[0].strftime("%Y:%m:%d %H:%M:%S")
        elif key in ("location", "com.apple.quicktime.location.iso6709") and "QuickTime:GPSCoordinates" not in tags:
            tags["QuickTime:GPSCoordinates"] = value
        elif key in ("com.android.manufacturer", "com.apple.quicktime.make", "make") and "QuickTime:Make" not in tags:
            tags["QuickTime:Make"] = value
        elif key in ("com.android.model", "com.apple.quicktime.model", "model") and "QuickTime:Model" not in tags:
            tags["QuickTime:Model"] = value
        elif key == "rotate" and rotation is None:
            rotation = abs(round(_num(value) or 0)) % 360
    if rotation:
        tags["QuickTime:Rotation"] = rotation
    return tags


def read_video_basic(path: str, ffmpeg: str | None) -> dict:
    if not ffmpeg:
        return {BASIC: "basic"}
    try:
        r = subprocess.run([ffmpeg, "-hide_banner", "-nostdin", "-i", long_path(path)], capture_output=True,
                           timeout=60, creationflags=tools.CREATE_NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return {BASIC: "basic"}
    return parse_ffmpeg_info(r.stderr.decode("utf-8", "replace"))


def read_basic(path: str, kind: str, ffmpeg: str | None) -> dict:
    """Tags of one file without ExifTool; {} when it cannot be read at all."""
    try:
        if kind == "video":
            return read_video_basic(path, ffmpeg)
        return read_photo_basic(path)
    except Exception:  # noqa: BLE001 - dates from the name and the file time still work
        return {BASIC: "basic"}


def requeue_basic(conn: sqlite3.Connection) -> int:
    """Once ExifTool is there: read the files again that were read without it."""
    if not tools.find_exiftool(get_setting(conn, "exiftool")):
        return 0
    with transaction(conn):
        return conn.execute(
            "UPDATE stage_state SET status='pending', attempts=0, error=NULL, lease_until=NULL"
            " WHERE stage='metadata' AND status IN ('done','failed') AND content_id IN"
            " (SELECT content_id FROM media WHERE exif_json LIKE ?)",
            (f'%"{BASIC}":"basic"%',),
        ).rowcount


def fill_lengths(conn: sqlite3.Connection) -> int:
    """Videos whose length was read but not understood by an older version (MKV, WebM): from the kept tags."""
    rows = conn.execute("SELECT content_id, exif_json FROM media WHERE kind='video' AND duration_s IS NULL"
                        " AND exif_json LIKE '%:Duration\"%'").fetchall()
    found = [(d, cid) for cid, tags in rows if (d := pick_duration(json.loads(tags)))]
    if found:
        with transaction(conn):
            conn.executemany("UPDATE media SET duration_s=? WHERE content_id=?", found)
    return len(found)


# --- running ExifTool -------------------------------------------------------

EXIFTOOL_ARGS = [
    "-json", "-n", "-G",
    "-charset", "filename=utf8",
    "-api", "LargeFileSupport=1",
    "--MakerNotes:all", "--ICC_Profile:all",
    "-q",
]


def _key(path: str) -> str:
    p = path.replace("\\", "/")
    return p.casefold() if IS_WINDOWS else p


def read_tags(exe: str, paths: list[str]) -> tuple[dict[str, dict], str]:
    """Run ExifTool once for many files. Returns ({path key: tags}, stderr)."""
    if not paths:
        return {}, ""
    # An argfile holds one argument per line, so a file name with a line break in it (possible on
    # Linux, e.g. a NAS share) would turn into extra ExifTool options. Such files are read one by
    # one with the name as a plain command-line argument instead.
    odd = [p for p in paths if "\n" in p or "\r" in p]
    if odd:
        found, err = read_tags(exe, [p for p in paths if p not in odd])
        for p in odd:
            try:
                proc = subprocess.run([exe, *EXIFTOOL_ARGS, "--", p], capture_output=True, timeout=120)
                data = json.loads(proc.stdout.decode("utf-8", "replace").strip() or "[]")
            except (OSError, subprocess.SubprocessError, ValueError):
                continue
            for d in data if isinstance(data, list) else []:
                if isinstance(d, dict):
                    found[_key(d.get("SourceFile", ""))] = d
        return found, err
    fd, argfile = tempfile.mkstemp(prefix="imagesorter-", suffix=".args")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(EXIFTOOL_ARGS + paths) + "\n")
        proc = subprocess.run(
            [exe, "-@", argfile],
            capture_output=True,
            timeout=120 + 5 * len(paths),
            creationflags=0x08000000 if IS_WINDOWS else 0,  # CREATE_NO_WINDOW
        )
    finally:
        os.unlink(argfile)
    stderr = proc.stderr.decode("utf-8", "replace")
    out = proc.stdout.decode("utf-8", "replace").strip()
    try:
        data = json.loads(out) if out else []
    except json.JSONDecodeError:
        data = []
    return {_key(d.get("SourceFile", "")): d for d in data if isinstance(d, dict)}, stderr


# --- interpreting tags ------------------------------------------------------

_DT_RE = re.compile(
    r"^\s*(\d{4})[:\-](\d{2})[:\-](\d{2})[ T](\d{2}):(\d{2})(?::(\d{2}))?(\.\d+)?\s*(Z|[+\-]\d{2}:?\d{2})?"
)
_OFF_RE = re.compile(r"^\s*(Z|[+\-]\d{2}:?\d{2})\s*$")
_SENTINELS = {
    datetime(1904, 1, 1), datetime(1970, 1, 1), datetime(1980, 1, 1), datetime(2000, 1, 1),
}


def parse_offset(value) -> int | None:
    if not isinstance(value, str):
        return None
    m = _OFF_RE.match(value)
    if not m:
        return None
    return _offset_minutes(m[1])


def _offset_minutes(text: str) -> int | None:
    if text == "Z":
        return 0
    sign = -1 if text[0] == "-" else 1
    digits = text[1:].replace(":", "")
    minutes = int(digits[:2]) * 60 + int(digits[2:4])
    return sign * minutes if minutes <= 14 * 60 else None


def parse_dt(value) -> tuple[datetime, int | None] | None:
    """EXIF/QuickTime/XMP date string -> (naive datetime, offset minutes or None)."""
    if not isinstance(value, str):
        return None
    m = _DT_RE.match(value)
    if not m:
        return None
    try:
        dt = datetime(int(m[1]), int(m[2]), int(m[3]), int(m[4]), int(m[5]), int(m[6] or 0))
    except ValueError:
        return None
    if dt in _SENTINELS or dt.year < 1826 or dt > datetime.now() + timedelta(days=366):
        return None
    if m[7]:
        dt = dt.replace(microsecond=int((m[7] + "000000")[1:7]))
    return dt, (_offset_minutes(m[8]) if m[8] else None)


def _num(value) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.strip().split()[0])
        except (ValueError, IndexError):
            return None
    return None


def _first(tags: dict, *keys):
    for k in keys:
        v = tags.get(k)
        if v not in (None, "", "0000:00:00 00:00:00"):
            return v
    return None


def _subsec(dt: datetime, value) -> datetime:
    if dt.microsecond or value in (None, ""):
        return dt
    digits = re.sub(r"\D", "", str(value))[:6]
    return dt.replace(microsecond=int(digits.ljust(6, "0"))) if digits else dt


def pick_time(tags: dict, name_info: FilenameInfo, mtime: float | None) -> dict:
    """Choose the capture time. See the module docstring for the order."""
    found: tuple[datetime, int | None, str] | None = None

    for dt_key, off_key, sub_key in (
        ("EXIF:DateTimeOriginal", "EXIF:OffsetTimeOriginal", "EXIF:SubSecTimeOriginal"),
        ("EXIF:CreateDate", "EXIF:OffsetTimeDigitized", "EXIF:SubSecTimeDigitized"),
    ):
        p = parse_dt(tags.get(dt_key))
        if p:
            dt, off = p
            if off is None:
                off = parse_offset(tags.get(off_key))
            if off is None:
                off = parse_offset(tags.get("EXIF:OffsetTime"))
            found = (_subsec(dt, tags.get(sub_key)), off, "exif")
            break

    if found is None:
        p = parse_dt(tags.get("QuickTime:CreationDate"))  # phones: local time with zone
        if p:
            found = (p[0], p[1], "quicktime")

    if found is None:
        for key in ("XMP:DateTimeOriginal", "XMP:CreateDate", "XMP:DateCreated", "IPTC:DateCreated"):
            p = parse_dt(tags.get(key))
            if p:
                found = (p[0], p[1], "xmp")
                break

    if found is None:
        for key in ("QuickTime:CreateDate", "QuickTime:MediaCreateDate", "QuickTime:TrackCreateDate"):
            p = parse_dt(tags.get(key))
            if p:
                dt, off = p
                if off is not None:
                    found = (dt, off, "quicktime")
                else:  # stored in UTC by the spec; local time is a guess until GPS says otherwise
                    local, _ = utc_to_local_guess(dt)
                    return _time_result(local, None, "quicktime_utc", utc=dt)
                break

    if found is None and name_info.taken is not None:
        if name_info.has_time and name_info.is_utc:
            local, _ = utc_to_local_guess(name_info.taken)
            return _time_result(local, None, "filename_utc", utc=name_info.taken)
        if name_info.has_time:
            found = (name_info.taken, None, "filename")
        else:
            day = name_info.taken.date()
            if mtime is not None:
                m_local = datetime.fromtimestamp(mtime)
                if m_local.date() == day:
                    return _time_result(m_local.replace(microsecond=0), None, "filename_date+mtime")
            return _time_result(datetime.combine(day, datetime.min.time()).replace(hour=12), None, "filename_date")

    if found is None:
        for key in ("PNG:CreationTime", "RIFF:DateTimeOriginal", "Matroska:DateTimeOriginal"):
            p = parse_dt(tags.get(key))
            if p:
                found = (p[0], p[1], "other_tag")
                break

    if found is None:
        if mtime is None:
            return _time_result(None, None, None)
        return _time_result(datetime.fromtimestamp(mtime).replace(microsecond=0), None, "mtime")

    return _time_result(*found)


def _iso(dt: datetime) -> str:
    return dt.isoformat(timespec="milliseconds" if dt.microsecond else "seconds")


def _time_result(local: datetime | None, off: int | None, source: str | None, utc: datetime | None = None) -> dict:
    if local is None:
        return {"taken_local": None, "tz_offset_min": None, "taken_utc": None, "taken_sort": None, "time_source": None}
    if utc is None and off is not None:
        utc = local - timedelta(minutes=off)
    return {
        "taken_local": _iso(local),
        "tz_offset_min": off,
        "taken_utc": _iso(utc) + "Z" if utc is not None else None,
        "taken_sort": _iso(local),
        "time_source": source,
    }


def pick_gps(tags: dict) -> tuple[float | None, float | None, float | None]:
    lat = _num(tags.get("Composite:GPSLatitude"))
    lon = _num(tags.get("Composite:GPSLongitude"))
    alt = _num(tags.get("Composite:GPSAltitude"))
    if lat is None or lon is None:
        coords = _first(tags, "QuickTime:GPSCoordinates", "Composite:GPSPosition", "XMP:GPSPosition")
        if isinstance(coords, str):
            parts = re.findall(r"[+\-]?\d+(?:\.\d+)?", coords)
            if len(parts) >= 2:
                lat, lon = float(parts[0]), float(parts[1])
                if len(parts) >= 3 and alt is None:
                    alt = float(parts[2])
    if lat is None or lon is None:
        lat, lon = _num(tags.get("EXIF:GPSLatitude")), _num(tags.get("EXIF:GPSLongitude"))
        if lat is not None and str(tags.get("EXIF:GPSLatitudeRef", "")).upper().startswith("S"):
            lat = -abs(lat)
        if lon is not None and str(tags.get("EXIF:GPSLongitudeRef", "")).upper().startswith("W"):
            lon = -abs(lon)
    if lat is None or lon is None:
        lat, lon = _num(tags.get("XMP:GPSLatitude")), _num(tags.get("XMP:GPSLongitude"))
    if lat is None or lon is None or not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None, None, None
    if abs(lat) < 1e-6 and abs(lon) < 1e-6:  # "no fix" written as 0,0
        return None, None, None
    if alt is not None and str(tags.get("EXIF:GPSAltitudeRef", "0")) == "1" and "Composite:GPSAltitude" not in tags:
        alt = -abs(alt)
    return round(lat, 7), round(lon, 7), (round(alt, 1) if alt is not None else None)


def pick_size(tags: dict) -> tuple[int | None, int | None]:
    w = h = None
    size = tags.get("Composite:ImageSize")
    if isinstance(size, str):
        parts = re.findall(r"\d+", size)
        if len(parts) == 2:
            w, h = int(parts[0]), int(parts[1])
    if w is None:
        for key, value in tags.items():
            if key.endswith(":ImageWidth") and _num(value):
                hv = tags.get(key[: -len("Width")] + "Height")
                if _num(hv):
                    w, h = int(_num(value)), int(_num(hv))
                    break
    if w is None or h is None:
        return None, None
    orientation = _num(tags.get("EXIF:Orientation"))
    rotation = _num(tags.get("QuickTime:Rotation")) or _num(tags.get("Composite:Rotation"))
    if (orientation and int(orientation) in (5, 6, 7, 8)) or (rotation and int(rotation) % 180 == 90):
        w, h = h, w
    return w, h


def _seconds(value) -> float | None:
    """A length in seconds; MKV and WebM made by FFmpeg give it as "00:01:04.500000000"."""
    m = re.fullmatch(r"(\d+):(\d{1,2}):(\d{1,2}(?:\.\d+)?)", value.strip()) if isinstance(value, str) else None
    return int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3]) if m else _num(value)


def pick_duration(tags: dict) -> float | None:
    for key in ("QuickTime:Duration", "Composite:Duration", "Matroska:Duration", "RIFF:Duration", "ASF:PlayDuration"):
        v = _seconds(tags.get(key))
        if v and v > 0:
            return round(v, 3)
    for key, value in tags.items():
        if key.endswith(":Duration"):
            v = _seconds(value)
            if v and v > 0:
                return round(v, 3)
    return None


def _clean_tags(tags: dict) -> dict:
    keep = {}
    for k, v in tags.items():
        if k == "SourceFile" or k.startswith(("File:Directory", "File:FilePermissions", "ExifTool:ExifToolVersion")):
            continue
        if isinstance(v, str) and (v.startswith("(Binary data") or len(v) > 300):
            continue
        keep[k] = v
    return keep


def best_name_info(rel_paths: list[str]) -> FilenameInfo:
    """Of all paths of one file, use the name that says the most about the date."""
    best, best_rank = FilenameInfo(), -1
    for rel in rel_paths:
        info = parse_name(rel.rsplit("/", 1)[-1])
        if info.taken is None:
            rank = 0
        elif info.has_time and info.pattern not in ("datetime_anywhere", "epoch_ms"):
            rank = 3
        elif info.has_time:
            rank = 2
        else:
            rank = 1
        if rank > best_rank:
            best, best_rank = info, rank
    return best


def best_source(rel_paths: list[str], tags: dict) -> str | None:
    sources = [classify(rel) for rel in rel_paths]
    if "camera" in sources:
        return "camera"
    for s in sources:
        if s:
            return s
    if _first(tags, "EXIF:Make", "QuickTime:Make", "QuickTime:AndroidMake"):
        return "camera"
    return None


def extract(tags: dict, rel_paths: list[str], mtime: float | None, kind: str) -> dict:
    """Everything this stage stores for one media item. Pure function (easy to test)."""
    name_info = best_name_info(rel_paths)
    values = pick_time(tags, name_info, mtime)
    lat, lon, alt = pick_gps(tags)
    w, h = pick_size(tags)
    make = _first(tags, "EXIF:Make", "QuickTime:Make", "QuickTime:AndroidMake", "XMP:Make")
    model = _first(tags, "EXIF:Model", "QuickTime:Model", "QuickTime:AndroidModel", "XMP:Model")
    values.update(
        gps_lat=lat, gps_lon=lon, gps_alt=alt,
        make=str(make).strip() if make else None,
        model=str(model).strip() if model else None,
        width=w, height=h,
        duration_s=pick_duration(tags) if kind == "video" else None,
        mime=tags.get("File:MIMEType"),
        source_app=best_source(rel_paths, tags),
        exif_json=json.dumps(_clean_tags(tags), ensure_ascii=False, separators=(",", ":")) if tags else None,
    )
    return values


_COLUMNS = [
    "taken_local", "tz_offset_min", "taken_utc", "taken_sort", "time_source", "gps_lat", "gps_lon", "gps_alt",
    "make", "model", "width", "height", "duration_s", "mime", "source_app", "exif_json",
]


def run(conn: sqlite3.Connection, items: list[WorkItem]) -> dict[str, str | None]:
    exe = tools.find_exiftool(get_setting(conn, "exiftool"))
    if exe:
        tags_by_path, stderr = read_tags(exe, [i.path for i in items])
    else:                                   # no ExifTool: the basic reading, done again once it is there
        ffmpeg = tools.find_ffmpeg(get_setting(conn, "ffmpeg"))
        tags_by_path = {_key(i.path): read_basic(i.path, i.kind, ffmpeg) for i in items
                        if os.path.exists(long_path(i.path))}
        stderr = ""
    if exe and not tags_by_path and any(os.path.exists(long_path(i.path)) for i in items):
        # ExifTool gave nothing at all (blocked by antivirus, crashed): retry later rather than
        # date every file of the batch from its name and never read it again.
        raise RuntimeError("ExifTool gave no output: " + (stderr.strip()[-300:] or "nothing on stderr"))
    results: dict[str, str | None] = {}
    with transaction(conn):
        for item in items:
            tags = tags_by_path.get(_key(item.path))
            if tags is None:
                if not os.path.exists(long_path(item.path)):
                    results[item.content_id] = "file not found"
                    continue
                tags = {}  # ExifTool could not read it: dates from names and file times still work
            rows = conn.execute(
                "SELECT rel_path, mtime_ns FROM files WHERE content_id=? ORDER BY file_id", (item.content_id,)
            ).fetchall()
            rel_paths = [r["rel_path"] for r in rows] or [item.rel_path]
            mtimes = [r["mtime_ns"] for r in rows if r["mtime_ns"]]
            mtime = min(mtimes) / 1e9 if mtimes else None
            values = extract(tags, rel_paths, mtime, item.kind)
            conn.execute(
                f"UPDATE media SET {', '.join(c + '=?' for c in _COLUMNS)} WHERE content_id=?",
                [values[c] for c in _COLUMNS] + [item.content_id],
            )
            conn.execute("DELETE FROM date_guess WHERE content_id=?", (item.content_id,))  # read anew: guess again
            conn.execute("DELETE FROM time_fix WHERE content_id=?", (item.content_id,))
            results[item.content_id] = None
    return results


STAGE = Stage(
    name="metadata",
    version=1,
    run=run,
    batch_size=100,
    lane="cpu",
    title="Dates, GPS, camera and size (ExifTool, or a basic reading without it)",
    check=check,
    after=clock.work_out,
    after_title="Working out dates and places",
)
