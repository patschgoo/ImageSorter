"""Start with Windows (Settings, off at first).

When on, Windows starts ImageSorter at sign-in without a window, as an icon in the tray
(app.py --background): the phone page, Syncthing folders and the hourly check for new
files then work without opening ImageSorter. The setting lives in the registry
(HKCU\\...\\Run, for this user only); the uninstaller removes it.
"""

from __future__ import annotations

import logging
import sys

from imagesorter.paths import IS_WINDOWS

log = logging.getLogger(__name__)

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
NAME = "ImageSorter"


def available() -> bool:
    """Only the Windows app (installed or the zip) can start with Windows."""
    return IS_WINDOWS and bool(getattr(sys, "frozen", False))


def command() -> str:
    return f'"{sys.executable}" --background'


def is_on() -> bool:
    if not available():
        return False
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            value, _ = winreg.QueryValueEx(key, NAME)
    except OSError:
        return False
    return isinstance(value, str) and sys.executable.lower() in value.lower()


def set_on(on: bool) -> None:
    if not available():
        raise OSError("Only the ImageSorter app for Windows can start with Windows.")
    import winreg

    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
        if on:
            winreg.SetValueEx(key, NAME, 0, winreg.REG_SZ, command())
        else:
            try:
                winreg.DeleteValue(key, NAME)
            except FileNotFoundError:
                pass
    log.info("start with Windows: %s", "on" if on else "off")
