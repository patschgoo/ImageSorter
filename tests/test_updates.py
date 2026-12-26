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


# A list of sums signed with the real release key (the setup is the bytes b"a test setup").
SIGNED_SUMS = (b"e559c3c000ca15a8cf8b8b2084a646ee016ea9d47b2b51b38c9c94e7fb736fef  ImageSorter-9.9.9-setup.exe\n"
               b"e559c3c000ca15a8cf8b8b2084a646ee016ea9d47b2b51b38c9c94e7fb736fef  ImageSorter-9.9.9-windows-x64.zip\n")
SIGNED_SIG = __import__("base64").b64decode("i0o5bqpx1cPaGcTulI/jBj4QRradbRLc2qZ5uguvlLABtaFXN0Vo7G19YM1lS+PwJQOePaNoNSHrolptgmXJGMzr4EiiBDgX9SJmRT3kSuE5HoZVJfp/rO82DlnYuErdwSNFpvqx/5WLmYQRbQfJ+kSozOkRidhzSBWXvcKLH/LhYFZxS/wfapmIELIMLc6TbOzBlkbvjMYk+wkoGNAaBdZYz4F0uX1i30K8C8KTILotNeVuJlm1ZzPVZWpLPgKBxBQvTT/qSoPDu4EL2+8jA+o8FM2dDiI26nZBmVHInbEu5x2JP326/YqdgUriqc5RUnqPFsJGEmrx5ujegeQRdQyDdoJhD4hf3Ae70vutRCjzzOapVtYSelNP2vy+Mq5apG+jfl5uUitFxzac7SI7bYBV/gqhyHYS+jyXGWgju756UBG44LGOJYx+PiikQR3iwUBawVnkGr+T+v46fb4vBsvUrPW0EfKOCLltQ2fUA5zvVBldbugcN3NxtAYTv1Xlx4+LFZruvYJyLRJLKSrZVcxktF2NDBzzRDj3UyIYkWEocvDv+9RmZ8zah+vSx1EkwItxdnjRb/17khNKWvpQDW83vsH4+zthf9MprasYAvmop+nw8uuUHVIoCRQ+Iiu0t0Pcvgf4KbeMJx4NRevBdPiCl4BAHbzihzYF3t/KHRo=")


def test_release_signature():
    assert updates.signed_by_release_key(SIGNED_SUMS, SIGNED_SIG)
    assert not updates.signed_by_release_key(SIGNED_SUMS.replace(b"e559", b"f559", 1), SIGNED_SIG)
    assert not updates.signed_by_release_key(SIGNED_SUMS, SIGNED_SIG[:-1] + bytes([SIGNED_SIG[-1] ^ 1]))
    assert not updates.signed_by_release_key(SIGNED_SUMS, b"")
    assert updates.sum_for(SIGNED_SUMS.decode(), "ImageSorter-9.9.9-setup.exe").startswith("e559")


def _setup(sums=True):
    base = updates.DOWNLOADS + "v9.9.9/"
    return {"name": "ImageSorter-9.9.9-setup.exe", "url": base + "ImageSorter-9.9.9-setup.exe", "size": 12, "sha256": None,
            "sums_url": base + "ImageSorter-9.9.9-SHA256SUMS.txt" if sums else None,
            "sig_url": base + "ImageSorter-9.9.9-SHA256SUMS.txt.sig" if sums else None}


def _files(setup_bytes=b"a test setup", sums=SIGNED_SUMS, sig=SIGNED_SIG):
    def opener(req, timeout):
        url = req.full_url
        return FakeResponse(sig if url.endswith(".sig") else sums if url.endswith(".txt") else setup_bytes)
    return opener


def test_update_installs_only_a_signed_setup(tmp_path):
    ok = updates.Installer(tmp_path, opener=_files())
    assert ok.download(_setup()).read_bytes() == b"a test setup"
    with pytest.raises(updates.UpdateError, match="not signed"):
        updates.Installer(tmp_path, opener=_files()).download(_setup(sums=False))
    with pytest.raises(updates.UpdateError, match="not signed"):
        updates.Installer(tmp_path, opener=_files(sums=SIGNED_SUMS + b"x")).download(_setup())
    with pytest.raises(updates.UpdateError, match="does not match"):
        updates.Installer(tmp_path, opener=_files(setup_bytes=b"another one!")).download(_setup())


def test_setup_asset_finds_the_signed_sums():
    base = updates.DOWNLOADS + "v9.9.9/"
    rel = {"assets": [{"name": n, "browser_download_url": base + n, "size": 1} for n in
                      ("ImageSorter-9.9.9-setup.exe", "ImageSorter-9.9.9-SHA256SUMS.txt", "ImageSorter-9.9.9-SHA256SUMS.txt.sig")]}
    a = updates.setup_asset(rel, "9.9.9")
    assert a["sums_url"].endswith("SHA256SUMS.txt") and a["sig_url"].endswith(".sig")


def test_launch_starts_the_setup_with_a_console(tmp_path, monkeypatch):
    seen = {}
    monkeypatch.setattr(updates.subprocess, "CREATE_NO_WINDOW", 0x08000000, raising=False)
    monkeypatch.setattr(updates.subprocess, "DETACHED_PROCESS", 0x00000008, raising=False)
    monkeypatch.setattr(updates.subprocess, "Popen", lambda cmd, **kw: seen.update(cmd=cmd, **kw))
    inst = updates.Installer(tmp_path)
    inst.folder.mkdir()
    inst.launch(inst.folder / "ImageSorter-99.0.0-setup.exe", pid=42, app=Path("O'Neil/ImageSorter.exe"))
    assert seen["creationflags"] == 0x08000000    # PowerShell runs nothing with DETACHED_PROCESS
    assert "-Id 42 " in seen["cmd"][-1] and "/RELAUNCH=1" in seen["cmd"][-1] and "O''Neil" in seen["cmd"][-1]
    assert json.loads((inst.folder / "pending.json").read_text())["version"] == "99.0.0"


def test_an_update_that_was_not_installed_is_shown_once(tmp_path):
    inst = updates.Installer(tmp_path)
    assert inst.recover() is None and inst.snapshot()["phase"] == "idle"
    inst.folder.mkdir()
    for version, missing in (("99.0.0", "99.0.0"), (imagesorter.__version__, None)):
        (inst.folder / "pending.json").write_text(json.dumps({"version": version}))
        inst = updates.Installer(tmp_path)
        assert inst.recover() == missing
        assert inst.snapshot()["phase"] == ("failed" if missing else "idle")
        assert updates.Installer(tmp_path).recover() is None
    (inst.folder / "pending.json").write_text("broken")
    assert inst.recover() is None


def test_the_app_offers_a_failed_update_again(tmp_path):
    from imagesorter.server import AppServer

    (tmp_path / "updates").mkdir()
    (tmp_path / "updates" / "pending.json").write_text(json.dumps({"version": "99.0.0"}))
    app = AppServer(tmp_path)
    try:
        assert app.update_info["latest"] == "99.0.0"
        assert app.updater.snapshot()["error"] == updates.NOT_INSTALLED
    finally:
        app.httpd.server_close()
