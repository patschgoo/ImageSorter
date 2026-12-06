"""Dates and sources from file and folder names.

WhatsApp, Telegram, Signal and most other messaging apps strip EXIF, so the
file name is often the only date left. Phone cameras and screenshot tools
also put the time in the name, which helps when EXIF is missing or wrong.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

MESSAGING_APPS = frozenset(
    {"whatsapp", "telegram", "signal", "messenger", "instagram", "snapchat", "viber", "wechat", "discord", "threema"}
)

# Folder name (case-insensitive substring of one path component) -> source.
# Order matters: the first match wins.
_FOLDER_SOURCES: list[tuple[str, str]] = [
    ("sticker", "sticker"),
    ("whatsapp", "whatsapp"),
    ("telegram", "telegram"),
    ("signal", "signal"),
    ("messenger", "messenger"),
    ("instagram", "instagram"),
    ("snapchat", "snapchat"),
    ("viber", "viber"),
    ("wechat", "wechat"),
    ("weixin", "wechat"),
    ("discord", "discord"),
    ("threema", "threema"),
    ("screenshot", "screenshot"),
    ("screen recording", "screen_recording"),
    ("screenrecord", "screen_recording"),
    ("download", "download"),
    ("dcim", "camera"),
    ("camera", "camera"),
]


@dataclass(frozen=True)
class FilenameInfo:
    taken: datetime | None = None   # naive; local wall-clock unless is_utc
    has_time: bool = False          # False: only the date is known
    is_utc: bool = False
    source_app: str | None = None   # from the name pattern itself
    pattern: str | None = None      # which rule matched, for debugging


def _dt(y, mo, d, h=0, mi=0, s=0) -> datetime | None:
    try:
        value = datetime(int(y), int(mo), int(d), int(h), int(mi), int(s))
    except (TypeError, ValueError):
        return None
    if not (1990 <= value.year <= datetime.now().year + 1):
        return None
    return value


def _hour12(h: str, ampm: str | None) -> int:
    hour = int(h)
    if ampm:
        ampm = ampm.strip().upper()
        if ampm == "PM" and hour < 12:
            hour += 12
        elif ampm == "AM" and hour == 12:
            hour = 0
    return hour


_SP = r"[ _  ]"

# (name, compiled regex, builder(match) -> FilenameInfo | None). First match wins.
_RULES: list[tuple[str, re.Pattern[str], object]] = []


def _rule(name: str, pattern: str):
    def deco(fn):
        _RULES.append((name, re.compile(pattern, re.IGNORECASE), fn))
        return fn
    return deco


@_rule("whatsapp", r"^(IMG|VID|AUD|PTT|STK|DOC)-(\d{4})(\d{2})(\d{2})-WA\d+")
def _whatsapp(m):
    source = "sticker" if m.group(1).upper() == "STK" else "whatsapp"
    return FilenameInfo(_dt(m[2], m[3], m[4]), False, False, source)


@_rule(
    "whatsapp_export",
    rf"^WhatsApp{_SP}(?:Image|Video|Audio|Bild|Imagen|Immagine){_SP}(\d{{4}})-(\d{{2}})-(\d{{2}}){_SP}(?:at|um|a\s+las|alle|à|om){_SP}"
    rf"(\d{{1,2}})[.:](\d{{2}})[.:](\d{{2}})(?:{_SP}?([AP]M))?",
)
def _whatsapp_export(m):
    return FilenameInfo(_dt(m[1], m[2], m[3], _hour12(m[4], m[7]), m[5], m[6]), True, False, "whatsapp")


@_rule("telegram", r"^(?:photo|video|file)_(\d{4})-(\d{2})-(\d{2})_(\d{2})-(\d{2})-(\d{2})")
def _telegram(m):
    return FilenameInfo(_dt(m[1], m[2], m[3], m[4], m[5], m[6]), True, False, "telegram")


@_rule("telegram_export", r"^(?:photo|video|file|sticker)_\d+@(\d{2})-(\d{2})-(\d{4})_(\d{2})-(\d{2})-(\d{2})")
def _telegram_export(m):
    return FilenameInfo(_dt(m[3], m[2], m[1], m[4], m[5], m[6]), True, False, "telegram")


@_rule("signal", r"^signal-(\d{4})-(\d{2})-(\d{2})-(\d{2})-?(\d{2})-?(\d{2})")
def _signal(m):
    return FilenameInfo(_dt(m[1], m[2], m[3], m[4], m[5], m[6]), True, False, "signal")


@_rule("fb_epoch", r"^(?:FB_IMG|received)_(1\d{12})\b")
def _fb_epoch(m):
    return _epoch_info(m[1], "messenger")


@_rule(
    "screenshot",
    rf"^Screen{_SP}?shot(?:{_SP}from)?[ _-]+(\d{{4}})-?(\d{{2}})-?(\d{{2}})"
    rf"(?:[ _-]+(?:at{_SP}+)?(\d{{1,2}})[.\-_:]?(\d{{2}})[.\-_:]?(\d{{2}})(?:{_SP}?([AP]M))?)?",
)
def _screenshot(m):
    if m[4] is None:
        return FilenameInfo(_dt(m[1], m[2], m[3]), False, False, "screenshot")
    return FilenameInfo(_dt(m[1], m[2], m[3], _hour12(m[4], m[7]), m[5], m[6]), True, False, "screenshot")


@_rule("screenshot_name", r"^Screen[ _]?shot")
def _screenshot_name(m):
    return FilenameInfo(None, False, False, "screenshot")


@_rule("screen_recording", r"^Screen[_ -]?(?:recording|record)[_ -](\d{4})-?(\d{2})-?(\d{2})[_ -](\d{2})-?(\d{2})-?(\d{2})")
def _screen_recording(m):
    return FilenameInfo(_dt(m[1], m[2], m[3], m[4], m[5], m[6]), True, False, "screen_recording")


@_rule("pixel", r"^PXL_(\d{4})(\d{2})(\d{2})_(\d{2})(\d{2})(\d{2})")
def _pixel(m):
    # Google Pixel names are in UTC.
    taken = _dt(*m.groups())
    return FilenameInfo(taken, True, True, "camera") if taken else None


@_rule(
    "camera",
    r"^(?:IMG|VID|MVIMG|PANO|PORTRAIT|NIGHT|BURST\d*|MOV|PHOTO|VIDEO|DSC|SAVE)?[_-]?"
    r"(\d{4})(\d{2})(\d{2})[_-]?(\d{2})(\d{2})(\d{2})(?!\d{5})",
)
def _camera(m):
    taken = _dt(*m.groups())
    return FilenameInfo(taken, True, False, "camera") if taken else None


@_rule("epoch_ms", r"^(?:[A-Za-z]+[_-])?(1\d{12})(?:[_-].*)?$")
def _epoch_ms(m):
    return _epoch_info(m[1], None)


@_rule(
    "datetime_anywhere",
    r"(?<!\d)((?:19|20)\d{2})[-_.]?(\d{2})[-_.]?(\d{2})[ _T.-]?(\d{2})[-_.:h]?(\d{2})[-_.:m]?(\d{2})(?!\d)",
)
def _datetime_anywhere(m):
    return FilenameInfo(_dt(*m.groups()), True, False, None)


@_rule("date_anywhere", r"(?<!\d)((?:19|20)\d{2})-(\d{2})-(\d{2})(?!\d)")
def _date_anywhere(m):
    return FilenameInfo(_dt(*m.groups()), False, False, None)


def _epoch_info(digits: str, source: str | None) -> FilenameInfo | None:
    try:
        value = datetime.fromtimestamp(int(digits) / 1000, tz=timezone.utc).replace(tzinfo=None)
    except (OverflowError, OSError, ValueError):
        return None
    if not (2005 <= value.year <= datetime.now().year + 1):
        return None
    return FilenameInfo(value, True, True, source)


def parse_name(name: str) -> FilenameInfo:
    """Date, time and app hints from a file name."""
    stem = os.path.splitext(name)[0]
    source = None
    for rule_name, regex, build in _RULES:
        m = regex.search(stem)
        if not m:
            continue
        info = build(m)
        if info is None:
            continue
        if info.taken is None:
            # The app is recognised but there is no usable date: keep the app,
            # keep looking for a date.
            source = source or info.source_app
            continue
        return FilenameInfo(info.taken, info.has_time, info.is_utc, source or info.source_app, rule_name)
    return FilenameInfo(source_app=source)


def source_from_folder(rel_path: str) -> str | None:
    """Source app from the folders a file sits in, e.g. 'WhatsApp/Media/WhatsApp Images'."""
    parts = [p.casefold() for p in rel_path.replace("\\", "/").split("/")[:-1]]
    for part in reversed(parts):  # the closest folder is the strongest hint
        for needle, source in _FOLDER_SOURCES:
            if needle in part:
                return source
    return None


_NAME_ONLY_SOURCES = {"whatsapp", "telegram", "signal", "messenger", "sticker", "screenshot", "screen_recording"}


def classify(rel_path: str, name_info: FilenameInfo | None = None) -> str | None:
    """Best guess of where a file came from.

    A messaging-app or screenshot name wins (it is specific). Otherwise the
    folder wins (Telegram, for example, saves camera-style IMG_ names into its
    own folder). Otherwise a camera-style name means 'camera'.
    """
    name = rel_path.replace("\\", "/").rsplit("/", 1)[-1]
    info = name_info or parse_name(name)
    if info.source_app in _NAME_ONLY_SOURCES:
        return info.source_app
    folder = source_from_folder(rel_path)
    if folder:
        return folder
    return info.source_app


def is_messaging(source_app: str | None) -> bool:
    return source_app in MESSAGING_APPS


def utc_to_local_guess(value: datetime) -> tuple[datetime, int]:
    """Convert a naive UTC time to this PC's local time on that date (a guess)."""
    try:
        aware = value.replace(tzinfo=timezone.utc).astimezone()
    except (OverflowError, OSError, ValueError):
        return value, 0
    offset = aware.utcoffset() or timedelta(0)
    return aware.replace(tzinfo=None), int(offset.total_seconds() // 60)
