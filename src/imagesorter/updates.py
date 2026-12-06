"""Is there a newer ImageSorter? Asks GitHub, but only when the user clicks "Check for updates".

ImageSorter never checks on its own. The request goes to the public GitHub API and
carries nothing but the app's version in the User-Agent.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request

from imagesorter import __version__

REPO = "patschgoo/ImageSorter"
LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_PAGE = f"https://github.com/{REPO}/releases"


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
        "current": __version__,
        "latest": latest or None,
        "newer": is_newer(latest),
        "url": safe_page(data.get("html_url")),
        "notes": str(data.get("body") or "").split("\n## Install")[0].strip()[:6000],  # what is new, not how to install
        "published": data.get("published_at"),
    }
