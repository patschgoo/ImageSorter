"""Is there a newer ImageSorter, and installing it.

Asks GitHub when the user clicks "Check for updates", or once a week if they turned that on
(off at first). The request goes to the public GitHub API and carries nothing but the app's
version in the User-Agent.

"Update now" (the installed Windows app only) downloads the new setup from the release,
checks its size and SHA-256 against what GitHub lists for it, then closes ImageSorter and
runs the setup without questions; the setup starts ImageSorter again when it is done.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from imagesorter import __version__

log = logging.getLogger(__name__)

REPO = "patschgoo/ImageSorter"
LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_PAGE = f"https://github.com/{REPO}/releases"
DOWNLOADS = f"https://github.com/{REPO}/releases/download/"
WEEK = 7 * 24 * 3600


class UpdateError(Exception):
    pass


def version_key(v: str) -> tuple[int, ...]:
    """'v0.10.2' -> (0, 10, 2). Anything after the numbers (like '-beta') is ignored."""
    m = re.match(r"v?(\d+(?:\.\d+)*)", (v or "").strip())
    if not m:
        return ()
    parts = [int(x) for x in m.group(1).split(".")]
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts)


def is_newer(latest: str, current: str = __version__) -> bool:
    a, b = version_key(latest), version_key(current)
    return bool(a) and a > b


def safe_page(url: str | None) -> str:
    """Only ever open this project's release pages in the browser."""
    if url and url.startswith(RELEASES_PAGE + "/"):
        return url
    return RELEASES_PAGE


def check(opener=urllib.request.urlopen, timeout: float = 15) -> dict:
    req = urllib.request.Request(LATEST, headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": f"ImageSorter/{__version__}",
    })
    try:
        with opener(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 404:  # no release published yet
            return {"current": __version__, "latest": None, "newer": False, "url": RELEASES_PAGE, "notes": ""}
        if e.code in (403, 429):
            raise UpdateError("GitHub is busy. Try again in a few minutes.") from e
        raise UpdateError(f"GitHub answered with error {e.code}.") from e
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise UpdateError("Could not reach GitHub. Are you connected to the internet?") from e
    latest = str(data.get("tag_name") or "").lstrip("v")
    return {
        "setup": setup_asset(data, latest),
        "current": __version__,
        "latest": latest or None,
        "newer": is_newer(latest),
        "url": safe_page(data.get("html_url")),
        "notes": str(data.get("body") or "").split("\n## Install")[0].strip()[:6000],  # what is new, not how to install
        "published": data.get("published_at"),
    }


def setup_asset(release: dict, version: str) -> dict | None:
    """The Windows setup of a release, if it has one: name, url, size and SHA-256."""
    want = f"ImageSorter-{version}-setup.exe"
    for a in release.get("assets") or []:
        url = str(a.get("browser_download_url") or "")
        if a.get("name") != want or not url.startswith(DOWNLOADS):
            continue
        digest = str(a.get("digest") or "")
        sha = digest[7:].lower() if digest.startswith("sha256:") else None
        return {"name": want, "url": url, "size": int(a.get("size") or 0), "sha256": sha}
    return None


def installed_app() -> Path | None:
    """The folder of the installed Windows app (with its uninstaller), or None for the zip and source."""
    if sys.platform != "win32" or not getattr(sys, "frozen", False):
        return None
    folder = Path(sys.executable).parent
    return folder if (folder / "unins000.exe").is_file() else None


def _ps(text: str) -> str:
    return "'" + text.replace("'", "''") + "'"


class Installer:
    """Downloads the new setup and starts it once ImageSorter has closed."""

    def __init__(self, data_dir: Path, opener=urllib.request.urlopen):
        self.folder = Path(data_dir) / "updates"
        self._opener = opener
        self._lock = threading.Lock()
        self.state: dict = {"phase": "idle"}

    def snapshot(self) -> dict:
        with self._lock:
            return dict(self.state)

    def _set(self, **kw) -> None:
        with self._lock:
            self.state.update(kw)

    def start(self, setup: dict, on_ready) -> None:
        """Download in the background; on_ready(path) is called with the checked setup."""
        with self._lock:
            if self.state.get("phase") in ("downloading", "starting"):
                return
            self.state = {"phase": "downloading", "done": 0, "total": setup.get("size") or 0, "version": setup.get("name")}
        threading.Thread(target=self._run, args=(setup, on_ready), name="update", daemon=True).start()

    def _run(self, setup: dict, on_ready) -> None:
        try:
            path = self.download(setup)
            self._set(phase="starting")
            on_ready(path)
        except Exception as e:  # noqa: BLE001 - shown in Settings
            log.warning("update failed", exc_info=True)
            self._set(phase="failed", error=str(e) if isinstance(e, UpdateError) else "The download did not work. Try again later.")

    def download(self, setup: dict) -> Path:
        url, name = setup["url"], setup["name"]
        if not url.startswith(DOWNLOADS) or not re.fullmatch(r"ImageSorter-[0-9.]+-setup\.exe", name):
            raise UpdateError("That is not an ImageSorter setup.")
        if not setup.get("sha256"):
            # GitHub lists a SHA-256 for every release file; without it the setup cannot be checked.
            raise UpdateError("This release has no checksum, so it is not installed automatically. "
                              "Download it from the release page instead.")
        self.folder.mkdir(parents=True, exist_ok=True)
        for old in self.folder.glob("ImageSorter-*-setup.exe"):
            if old.name != name:
                old.unlink(missing_ok=True)
        dest = self.folder / name
        part = dest.with_suffix(".part")
        req = urllib.request.Request(url, headers={"User-Agent": f"ImageSorter/{__version__}"})
        digest = hashlib.sha256()
        done = 0
        with self._opener(req, timeout=60) as r, open(part, "wb") as out:
            while chunk := r.read(1 << 20):
                out.write(chunk)
                digest.update(chunk)
                done += len(chunk)
                self._set(done=done)
        if setup.get("size") and done != setup["size"]:
            part.unlink(missing_ok=True)
            raise UpdateError("The download was incomplete. Try again.")
        if setup.get("sha256") and digest.hexdigest() != setup["sha256"]:
            part.unlink(missing_ok=True)
            raise UpdateError("The download does not match the release. Try again.")
        os.replace(part, dest)
        return dest

    @staticmethod
    def launch(setup_path: Path, pid: int | None = None) -> None:
        """Run the setup quietly as soon as this ImageSorter (pid) has closed; it starts the app again."""
        pid = pid or os.getpid()
        args = "'/SILENT','/SUPPRESSMSGBOXES','/NORESTART','/RELAUNCH=1'"
        script = (f"Wait-Process -Id {pid} -Timeout 120 -ErrorAction SilentlyContinue; "
                  f"Start-Process -FilePath {_ps(str(setup_path))} -ArgumentList {args}")
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)
        subprocess.Popen(["powershell.exe", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-Command", script],
                         creationflags=flags, close_fds=True)


def due(last_check: str | None, now: float | None = None) -> bool:
    """Is the weekly check due?"""
    try:
        last = float(last_check or 0)
    except ValueError:
        last = 0.0
    return (now or time.time()) - last >= WEEK
