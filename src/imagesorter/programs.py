"""Programs ImageSorter can work with but does not ship: Tailscale (the phone page away from
home) and Syncthing (phone photos without cables).

They are not bundled: both run as their own service, update themselves and need their own
sign-in or set-up. Instead ImageSorter can install the official version with winget, the
installer built into Windows 10 and 11, which downloads it from its maker. Windows asks for
permission where a program needs it.

For the phone, ImageSorter can only show where to get the app (a QR code to scan).
"""

from __future__ import annotations

import logging
import os
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from imagesorter import tailscale, tools
from imagesorter.paths import IS_WINDOWS

log = logging.getLogger(__name__)

CREATE_NO_WINDOW = 0x08000000 if IS_WINDOWS else 0


@dataclass(frozen=True)
class Program:
    key: str
    name: str
    winget_id: str
    what: str            # one line: what it is for
    after: str           # what to do once it is installed
    web: str             # the maker's page
    phone: tuple[tuple[str, str], ...] = ()   # (label, link) to get it on a phone


PROGRAMS = {
    "tailscale": Program(
        "tailscale", "Tailscale", "Tailscale.Tailscale",
        "Connects this PC and your phone privately, so the phone page works away from home too.",
        "Sign in with the Tailscale icon in the taskbar (bottom right), with the same account as on the phone.",
        "https://tailscale.com/download",
        (("Android (Google Play)", "https://play.google.com/store/apps/details?id=com.tailscale.ipn"),
         ("iPhone (App Store)", "https://apps.apple.com/app/tailscale/id1470499037")),
    ),
    "syncthing": Program(
        "syncthing", "Syncthing", "BillStewart.SyncthingWindowsSetup",
        "Copies new photos from an Android phone to a folder on this PC, without cables.",
        "Open Syncthing, add your phone as a device and share its camera folder with this PC; then add that folder to ImageSorter.",
        "https://syncthing.net/downloads/",
        (("Android: the Syncthing apps", "https://syncthing.net/downloads/"),),
    ),
}

SYNCTHING_UI = "http://127.0.0.1:8384"


def _syncthing_exe() -> str | None:
    found = tools.which("syncthing")
    if found:
        return found
    if IS_WINDOWS:
        bases = [os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")]
        local = os.environ.get("LOCALAPPDATA")
        if local:
            bases.append(os.path.join(local, "Programs"))
        for base in bases:
            if base and os.path.isfile(os.path.join(base, "Syncthing", "syncthing.exe")):
                return os.path.join(base, "Syncthing", "syncthing.exe")
    return None


def installed(key: str) -> bool:
    if key == "tailscale":
        return tailscale.cli() is not None
    if key == "syncthing":
        if _syncthing_exe():
            return True
        local = os.environ.get("LOCALAPPDATA")
        return bool(IS_WINDOWS and local and (Path(local) / "Syncthing" / "config.xml").is_file())
    raise KeyError(key)


class Installer:
    """Installs one program at a time with winget, in the background."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._state = {"running": None, "message": None, "ok": None, "at": 0.0}

    def snapshot(self) -> dict:
        with self._lock:
            return dict(self._state)

    def start(self, key: str) -> None:
        prog = PROGRAMS[key]
        if not tools.winget_available():
            raise RuntimeError(f"winget is not available on this PC. Download {prog.name} from {prog.web} instead.")
        with self._lock:
            if self._state["running"]:
                raise RuntimeError("Another program is being installed. Please wait a moment.")
            self._state.update(running=key, ok=None, at=time.time(),
                               message=f"Installing {prog.name}… Windows may ask for permission.")
        threading.Thread(target=self._run, args=(prog,), name="install-" + key, daemon=True).start()

    def _run(self, prog: Program) -> None:
        ok, detail = winget_install(prog.winget_id)
        ok = ok or installed(prog.key)
        msg = f"{prog.name} is installed. {prog.after}" if ok else \
            f"Could not install {prog.name} automatically. Download it from {prog.web}. {detail}".strip()
        with self._lock:
            self._state.update(running=None, ok=ok, message=msg, at=time.time())


def winget_install(package_id: str, timeout: int = 900) -> tuple[bool, str]:
    winget = tools.which("winget")
    if not winget:
        return False, "winget is not available on this PC."
    try:
        proc = subprocess.run(
            [winget, "install", "--id", package_id, "-e", "--silent",
             "--accept-source-agreements", "--accept-package-agreements"],
            capture_output=True, timeout=timeout, creationflags=CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, str(e)
    out = (proc.stdout + proc.stderr).decode("utf-8", "replace").strip().splitlines()
    log.info("winget install %s: exit %s: %s", package_id, proc.returncode, " | ".join(out[-3:]))
    return proc.returncode == 0, "\n".join(out[-2:])


def state() -> dict:
    """What Settings shows for each program."""
    out = {}
    for key, p in PROGRAMS.items():
        out[key] = {"name": p.name, "what": p.what, "after": p.after, "web": p.web,
                    "installed": installed(key), "phone": [{"label": a, "url": b} for a, b in p.phone]}
    return out
