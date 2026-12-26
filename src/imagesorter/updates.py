"""Is there a newer ImageSorter, and installing it.

Asks GitHub when the user clicks "Check for updates", or once a week if they turned that on
(off at first). The request goes to the public GitHub API and carries nothing but the app's
version in the User-Agent.

"Update now" (the installed Windows app only) downloads the new setup from the release,
checks it against the release's list of SHA-256 sums, which the release build signs with
ImageSorter's own release key (the one that signs the Android app; its public half is below),
then closes ImageSorter and runs the setup without questions; the setup starts ImageSorter again
when it is done. A release without a valid signature is not installed by itself, so a changed
release on GitHub alone cannot slip a different setup in.
"""

from __future__ import annotations

import hashlib
import hmac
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

# The public half of the release key (RSA 4096, e = 65537; CN=ImageSorter, the Android app's key).
RELEASE_KEY_N = int(
    "ab32297e6536e6c5e70d2e0f6ca49fd16e711732075ba2579293f418eff82ba8f57e01e4f48722c186ed8f1492811469"
    "9e0b10b9957bfd2e2039d837fb37c6ea7e66dd7c7f1ba0c3e84a511700d3349f27a31a5a25a109717339317fd604e5fe"
    "a144626933dc853cc1652804fe0f5a2d827774ab44a4b61be6fe5f13ec6d19eeb2f1b01e033c4cb8c17e4376348d124a"
    "5c117cdcc59ab63becb8ab4996fd42c4daeac428fb29fa1f4676e35d202bdfb0989685af394bbab1bc48cb9b475624fd"
    "fe14de9269a6e3fcc2da0067de3a82b3cf3e3e9d9c3b507f8e528c30d5105a1ee1f6a1a2e946353be4a20334275e1865"
    "ba2d3ccf5e481477015d64fb39eb801d71c1190e229f74e7d8b19cde5326da056a1978542893e1fe1fcdca6c7a5b94a8"
    "0afffdd75b6bcfe64fbad651033e3add04f471f67a365662da93fbbfde1438e0416ab37363eead929ebddd555d4e3ae0"
    "06b424e134fa2452f66ddba5b8e845babea2bfd54112f8ffb4b32de8e5c4c26daba3574b77b0e7b73463f14f80cdfe83"
    "682adbfac8e7f3a88f3895a2b86858a46a04569b845ef743dc065b5dc65231f6d2860116b750de56405ad0f8e454c6e4"
    "28332df4faddeefd4d2c63b06c18bfe2cf2effe42b8cfd3c91bc5049b10a61af5b77e0f7259bf6534515a6a75979f181"
    "914d1ccae0413c18f5b2ac8a80417fe8e775719fef928f75fae06ceae466a55f", 16)
RELEASE_KEY_E = 65537
_SHA256_INFO = bytes.fromhex("3031300d060960864801650304020105000420")   # DER prefix of a SHA-256 DigestInfo


NOT_INSTALLED = ("The setup did not finish, so this is still the old version. Try again, and wait until "
                 "ImageSorter opens by itself.")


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
    """The newest release, from GitHub's API; when the API is busy or away, from the release page."""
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
        error = UpdateError("GitHub is busy. Try again in a few minutes.") if e.code in (403, 429) else \
            UpdateError(f"GitHub answered with error {e.code}.")
        return _check_page(opener, timeout, error, e)
    except (urllib.error.URLError, OSError, ValueError) as e:
        return _check_page(opener, timeout, UpdateError("Could not reach GitHub. Are you connected to the internet?"), e)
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


TAG_URL = re.compile(re.escape(RELEASES_PAGE) + r"/tag/(v?(\d+(?:\.\d+){1,3}))$")


def _check_page(opener, timeout: float, error: UpdateError, cause: Exception) -> dict:
    """The fallback: github.com/…/releases/latest leads to the newest release's page, whose address
    has the version in it. Its files have fixed names, and the setup is still only installed when
    the signed list of sums (made with the release key) vouches for it."""
    req = urllib.request.Request(RELEASES_PAGE + "/latest", method="HEAD",
                                 headers={"User-Agent": f"ImageSorter/{__version__}"})
    try:
        with opener(req, timeout=timeout) as r:
            final = r.geturl() if hasattr(r, "geturl") else ""
    except (urllib.error.URLError, OSError, ValueError):
        raise error from cause
    m = TAG_URL.match(final or "")
    if not m:
        raise error from cause
    tag, latest = m[1], m[2]
    base = f"{DOWNLOADS}{tag}/"
    setup = {"name": f"ImageSorter-{latest}-setup.exe", "url": f"{base}ImageSorter-{latest}-setup.exe", "size": 0,
             "sha256": None, "sums_url": base + sums_name(latest), "sig_url": base + sums_name(latest) + ".sig"}
    return {"setup": setup, "current": __version__, "latest": latest, "newer": is_newer(latest),
            "url": safe_page(final), "notes": "", "published": None, "via": "page"}


def setup_asset(release: dict, version: str) -> dict | None:
    """The Windows setup of a release, if it has one: name, url, size and SHA-256, and where the
    signed list of sums is (sums_url, sig_url; None for releases made before it existed)."""
    want = f"ImageSorter-{version}-setup.exe"
    urls = {str(a.get("name")): str(a.get("browser_download_url") or "") for a in release.get("assets") or []}
    found = None
    for a in release.get("assets") or []:
        url = str(a.get("browser_download_url") or "")
        if a.get("name") != want or not url.startswith(DOWNLOADS):
            continue
        digest = str(a.get("digest") or "")
        sha = digest[7:].lower() if digest.startswith("sha256:") else None
        found = {"name": want, "url": url, "size": int(a.get("size") or 0), "sha256": sha}
        break
    if found is None:
        return None
    sums, sig = urls.get(sums_name(version), ""), urls.get(sums_name(version) + ".sig", "")
    found["sums_url"] = sums if sums.startswith(DOWNLOADS) else None
    found["sig_url"] = sig if sig.startswith(DOWNLOADS) else None
    return found


def sums_name(version: str) -> str:
    return f"ImageSorter-{version}-SHA256SUMS.txt"


def signed_by_release_key(message: bytes, signature: bytes, n: int = RELEASE_KEY_N, e: int = RELEASE_KEY_E) -> bool:
    """An RSA PKCS#1 v1.5 signature over SHA-256 (what `openssl dgst -sha256 -sign` makes).
    The whole padded block is compared, so no part of it is parsed."""
    k = (n.bit_length() + 7) // 8
    if len(signature) != k:
        return False
    s = int.from_bytes(signature, "big")
    if s >= n:
        return False
    block = pow(s, e, n).to_bytes(k, "big")
    info = _SHA256_INFO + hashlib.sha256(message).digest()
    expected = b"\x00\x01" + b"\xff" * (k - 3 - len(info)) + b"\x00" + info
    return hmac.compare_digest(block, expected)


def sum_for(sums: str, name: str) -> str | None:
    """The SHA-256 of `name` in a sha256sum list ("<hex>  <name>" lines)."""
    for line in sums.splitlines():
        m = re.fullmatch(r"([0-9a-fA-F]{64}) [ *](.+)", line.strip())
        if m and m.group(2).strip() == name:
            return m.group(1).lower()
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
        expected = self.signed_sum(setup)
        if setup.get("sha256") and setup["sha256"] != expected:
            raise UpdateError("The release's checksums do not agree, so it is not installed. "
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
        if digest.hexdigest() != expected:
            part.unlink(missing_ok=True)
            raise UpdateError("The download does not match the release. Try again.")
        os.replace(part, dest)
        return dest

    def _small(self, url: str, limit: int = 64 * 1024) -> bytes:
        req = urllib.request.Request(url, headers={"User-Agent": f"ImageSorter/{__version__}"})
        with self._opener(req, timeout=30) as r:
            data = r.read(limit + 1)
        if len(data) > limit:
            raise UpdateError("The release's list of checksums is too big.")
        return data

    def signed_sum(self, setup: dict) -> str:
        """The setup's SHA-256 from the release's signed list; UpdateError when it is not signed right."""
        unsigned = UpdateError("This release is not signed with ImageSorter's release key, so it is not "
                               "installed automatically. Download it from the release page instead.")
        sums_url, sig_url = setup.get("sums_url"), setup.get("sig_url")
        if not (sums_url and sig_url and sums_url.startswith(DOWNLOADS) and sig_url.startswith(DOWNLOADS)):
            raise unsigned
        try:
            sums, sig = self._small(sums_url), self._small(sig_url, 4096)
        except (urllib.error.URLError, OSError) as e:
            raise UpdateError("Could not download the release's checksums. Try again.") from e
        if not signed_by_release_key(sums, sig):
            raise unsigned
        expected = sum_for(sums.decode("utf-8", "replace"), setup["name"])
        if not expected:
            raise unsigned
        return expected

    def launch(self, setup_path: Path, pid: int | None = None, app: Path | None = None) -> None:
        """Run the setup quietly as soon as this ImageSorter (pid) has closed; it starts the app again.
        When the setup did not work, the old app (app) is opened again, and says so (see recover)."""
        pid = pid or os.getpid()
        if app is None and getattr(sys, "frozen", False):
            app = Path(sys.executable)
        m = re.fullmatch(r"ImageSorter-([0-9.]+)-setup\.exe", setup_path.name)
        self._pending.write_text(json.dumps({"version": m[1] if m else ""}), encoding="utf-8")
        args = ["/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/RELAUNCH=1", f'/LOG="{self.folder / "setup.log"}"']
        reopen = f"if ($code -ne 0) {{ Start-Process -FilePath {_ps(str(app))} }}" if app else ""
        script = (f"Wait-Process -Id {pid} -Timeout 120 -ErrorAction SilentlyContinue; $code = 1; "
                  f"try {{ $p = Start-Process -FilePath {_ps(str(setup_path))} -ArgumentList {','.join(map(_ps, args))} "
                  "-PassThru -ErrorAction Stop; $null = $p.Handle; $p.WaitForExit(); $code = $p.ExitCode } catch { }; "
                  f"{reopen}")
        # Never DETACHED_PROCESS here: without a console PowerShell ends at once and runs nothing
        # (this is why "Update now" up to 0.17.0 closed ImageSorter and installed nothing).
        subprocess.Popen(["powershell.exe", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-Command", script],
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), close_fds=True)

    @property
    def _pending(self) -> Path:
        return self.folder / "pending.json"

    def recover(self) -> str | None:
        """At the start: did the update that closed ImageSorter work? The version that is still
        missing when it did not (the state then says so), else None."""
        try:
            version = str(json.loads(self._pending.read_text(encoding="utf-8")).get("version") or "")
        except FileNotFoundError:
            return None
        except (OSError, ValueError, AttributeError):
            version = ""
        try:
            self._pending.unlink(missing_ok=True)
        except OSError:
            log.warning("could not remove %s", self._pending)
        if not is_newer(version):
            return None
        log.warning("the update to %s was not installed, see %s", version, self.folder / "setup.log")
        self._set(phase="failed", error=NOT_INSTALLED)
        return version


def due(last_check: str | None, now: float | None = None) -> bool:
    """Is the weekly check due?"""
    try:
        last = float(last_check or 0)
    except ValueError:
        last = 0.0
    return (now or time.time()) - last >= WEEK
