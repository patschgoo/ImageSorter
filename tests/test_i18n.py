"""Appearance: light/dark theme and the German texts (de.js, looked up by tr() in i18n.js)."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from test_app import call, server  # noqa: F401 - the server fixture

UI = Path(__file__).resolve().parents[1] / "src" / "imagesorter" / "ui"


def _dictionary() -> dict[str, str]:
    src = (UI / "de.js").read_text(encoding="utf-8")
    return json.loads(src[src.index("= ") + 2: src.rindex(";")])


def test_theme_and_language_settings(server):  # noqa: F811
    s = call(server, "GET", "/api/settings")[1]
    assert s["theme"] == "system" and s["language"] == "auto"
    page = call(server, "GET", "/", token=False)[1]
    assert b'<html lang="en" data-theme-pref="system" data-lang-pref="auto">' in page
    assert call(server, "POST", "/api/settings", {"key": "theme", "value": "light"})[0] == 200
    assert call(server, "POST", "/api/settings", {"key": "language", "value": "de"})[0] == 200
    status, err, _ = call(server, "POST", "/api/settings", {"key": "theme", "value": "pink"})
    assert status == 400 and "choice" in err["error"]
    s = call(server, "GET", "/api/settings")[1]
    assert (s["theme"], s["language"]) == ("light", "de")
    for path in ("/", "/ui/index.html", "/ui/m.html"):
        page = call(server, "GET", path, token=False)[1]
        assert b'data-theme-pref="light" data-lang-pref="de"' in page, path


def test_dictionary_keeps_placeholders_and_spaces():
    d = _dictionary()
    assert len(d) > 1000
    for en, de in d.items():
        assert sorted(re.findall(r"\{\d\}", en)) == sorted(re.findall(r"\{\d\}", de)), en
        assert en[:1].isspace() == de[:1].isspace() and en[-1:].isspace() == de[-1:].isspace(), en


def test_every_page_text_has_german():
    """The texts in index.html and m.html (labels and placeholders too) are all in de.js."""
    d = _dictionary()
    missing = []
    for name in ("index.html", "m.html"):
        html = (UI / name).read_text(encoding="utf-8")
        html = re.sub(r"<(script|style)[\s\S]*?</\1>", "", html)
        texts = [" ".join(m.group(1).split()) for m in re.finditer(r">([^<>]*[A-Za-z]{2}[^<>]*)<", html)]
        texts += re.findall(r'(?:aria-label|placeholder|title)="([^"]+)"', html)
        missing += [t for t in texts if t and t not in d and t != "ImageSorter"]
    assert not missing, missing[:20]


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node.js")
def test_tr_in_german_and_english():
    script = """
      const vm = require("vm"), fs = require("fs");
      function run(lang) {
        const html = { dataset: { langPref: lang, themePref: "dark" }, lang: "en" };
        const ctx = { window: {}, document: { documentElement: html, querySelector: () => null, addEventListener() {} },
                      navigator: { language: "de-AT" }, matchMedia: () => ({ matches: false, addEventListener() {} }),
                      NodeFilter: {}, Map, RegExp, Object };
        vm.createContext(ctx);
        vm.runInContext(fs.readFileSync(process.argv[1] + "/de.js", "utf8"), ctx);
        vm.runInContext(fs.readFileSync(process.argv[1] + "/i18n.js", "utf8") + ";this.UIx = UI; this.trx = tr; this.nounx = nounFor;", ctx);
        return { lang: ctx.UIx.lang, theme: html.dataset.theme, settings: ctx.trx("Settings"), padded: ctx.trx(" Settings "),
                 pattern: ctx.trx("All 12 tags"), nested: ctx.trx("Show everything tagged \u201cbeach\u201d"),
                 unknown: ctx.trx("Some text nobody wrote"), noun: ctx.nounx(3, "photo"), one: ctx.nounx(1, "album") };
      }
      console.log(JSON.stringify([run("auto"), run("en")]));
    """
    out = subprocess.run(["node", "-e", script, str(UI)], capture_output=True, text=True, encoding="utf-8",
                         timeout=30, check=True)
    de, en = json.loads(out.stdout)
    assert de["lang"] == "de" and de["theme"] == "dark"
    assert de["settings"] == "Einstellungen" and de["padded"] == " Einstellungen "
    assert de["pattern"] == "Alle 12 Tags"
    assert de["nested"] == "Alles mit dem Tag „beach“ anzeigen"
    assert de["unknown"] == "Some text nobody wrote"
    assert (de["noun"], de["one"]) == ("Fotos", "Album")
    assert en["lang"] == "en" and en["settings"] == "Settings" and en["pattern"] == "All 12 tags" and en["noun"] == "photos"
