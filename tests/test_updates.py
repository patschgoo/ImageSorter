"""The "Check for updates" button, the release notes and the installer files. No network."""

from __future__ import annotations

import io
import json
import re
import urllib.error
from pathlib import Path

import pytest

import imagesorter
from imagesorter import updates

ROOT = Path(__file__).resolve().parent.parent


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def answer(data=None, error=None):
    seen = {}

    def opener(req, timeout):
        seen["url"], seen["agent"] = req.full_url, req.get_header("User-agent")
        if error:
            raise error
        return FakeResponse(json.dumps(data).encode())

    return opener, seen


def test_version_order():
    assert updates.version_key("v0.10.2") == (0, 10, 2)
    assert updates.version_key("1.2") == (1, 2, 0)
    assert updates.version_key("nonsense") == ()
    assert updates.is_newer("0.10.0", "0.9.9")
    assert updates.is_newer("v1.0.0", "0.3.0")
    assert not updates.is_newer("0.3.0", "0.3.0")
    assert not updates.is_newer("0.2.9", "0.3.0")
    assert not updates.is_newer("", "0.3.0")


def test_newer_release_found():
    opener, seen = answer({
        "tag_name": "v99.0.0", "body": "Faster.",
        "html_url": "https://github.com/patschgoo/ImageSorter/releases/tag/v99.0.0",
    })
    u = updates.check(opener=opener)
    assert u["newer"] and u["latest"] == "99.0.0" and u["current"] == imagesorter.__version__
    assert u["url"].endswith("/releases/tag/v99.0.0") and u["notes"] == "Faster."
    assert seen["url"] == updates.LATEST
    assert seen["agent"] == f"ImageSorter/{imagesorter.__version__}"  # nothing else is sent


def test_same_version_and_no_release_yet():
    opener, _ = answer({"tag_name": f"v{imagesorter.__version__}", "html_url": "https://evil.example/"})
    u = updates.check(opener=opener)
    assert not u["newer"]
    assert u["url"] == updates.RELEASES_PAGE  # never a page outside this project's releases
    err = urllib.error.HTTPError(updates.LATEST, 404, "Not Found", {}, None)
    u = updates.check(opener=answer(error=err)[0])
    assert u["latest"] is None and not u["newer"]


@pytest.mark.parametrize("error,text", [
    (urllib.error.URLError("offline"), "Could not reach GitHub"),
    (urllib.error.HTTPError(updates.LATEST, 403, "rate limited", {}, None), "busy"),
    (urllib.error.HTTPError(updates.LATEST, 500, "boom", {}, None), "error 500"),
])
def test_check_errors(error, text):
    with pytest.raises(updates.UpdateError, match=text):
        updates.check(opener=answer(error=error)[0])


def test_safe_page():
    assert updates.safe_page("https://github.com/patschgoo/ImageSorter/releases/tag/v1.0.0").endswith("v1.0.0")
    assert updates.safe_page("https://github.com/patschgoo/ImageSorter/releases.evil/x") == updates.RELEASES_PAGE
    assert updates.safe_page("file:///C:/Windows/system32/calc.exe") == updates.RELEASES_PAGE
    assert updates.safe_page(None) == updates.RELEASES_PAGE


def test_release_notes_for_this_version():
    import importlib.util

    spec = importlib.util.spec_from_file_location("release_notes", ROOT / "packaging" / "release_notes.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    notes = mod.notes(imagesorter.__version__, changelog)
    assert f"ImageSorter-{imagesorter.__version__}-setup.exe" in notes
    assert "## " + imagesorter.__version__ not in notes  # the heading itself is the release title
    with pytest.raises(SystemExit):
        mod.notes("0.0.1", changelog)


def test_versions_agree():
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert re.search(r'^version = "([^"]+)"', pyproject, re.M).group(1) == imagesorter.__version__


def test_installer_script():
    iss = (ROOT / "packaging" / "ImageSorter.iss").read_text(encoding="utf-8-sig")
    # The AppId must never change, or Windows sees a new app instead of an update.
    assert "AppId={{6E0B3C1F-4B9D-4C7E-9A3E-1D52F7C08A41}" in iss
    assert "PrivilegesRequired=lowest" in iss
    workflow = (ROOT / ".github" / "workflows" / "windows-app.yml").read_text(encoding="utf-8")
    assert "{6E0B3C1F-4B9D-4C7E-9A3E-1D52F7C08A41}_is1" in workflow
    # The app announces itself under the name the installer waits for.
    app = (ROOT / "src" / "imagesorter" / "app.py").read_text(encoding="utf-8")
    name = re.search(r"^AppMutex=(\S+)", iss, re.M).group(1)
    assert f'"{name}"' in app
