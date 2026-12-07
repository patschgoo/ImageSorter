"""Appearance: light/dark theme and the translations (de.js, fr.js, es.js, it.js, nl.js, looked up by tr() in i18n.js)."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from test_app import call, server  # noqa: F401 - the server fixture

UI = Path(__file__).resolve().parents[1] / "src" / "imagesorter" / "ui"


LANGS = ("de", "fr", "es", "it", "nl")


def _dictionary(lang: str = "de") -> dict[str, str]:
    src = (UI / f"{lang}.js").read_text(encoding="utf-8")
    assert src.count(f"window.UI_{lang.upper()} = ") == 1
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
    for lang in ("fr", "es", "it", "nl"):
        assert call(server, "POST", "/api/settings", {"key": "language", "value": lang})[0] == 200
        assert f'data-lang-pref="{lang}"'.encode() in call(server, "GET", "/", token=False)[1]
        assert call(server, "GET", f"/ui/{lang}.js", token=False)[0] == 200


def test_the_login_page_is_translated():
    """The NAS login page loads i18n.js, and its texts are in every dictionary."""
    html = (UI / "login.html").read_text(encoding="utf-8")
    assert '<script src="/ui/i18n.js"></script>' in html
    js = html + (UI / "login.js").read_text(encoding="utf-8")
    texts = ["Log in to see your photos and videos.", "Set-up code", "The password again", "Log in",
             "Save the password and log in", "The two passwords are not the same.", "Could not log in ({0})"]
    for t in texts:
        assert t in js or t.replace(" ({0})", "") in js, t
    for lang in LANGS:
        d = _dictionary(lang)
        assert all(t in d and d[t] != t for t in texts), lang


@pytest.mark.parametrize("lang", LANGS)
def test_dictionary_keeps_placeholders_and_spaces(lang):
    d = _dictionary(lang)
    assert len(d) > 1000
    assert set(d) == set(_dictionary("de")), "every language has the same texts as German"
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
      function run(lang, dict) {
        const html = { dataset: { langPref: lang, themePref: "dark" }, lang: "en" };
        const ctx = { window: {}, document: { documentElement: html, querySelector: () => null, addEventListener() {} },
                      navigator: { language: "de-AT" }, matchMedia: () => ({ matches: false, addEventListener() {} }),
                      NodeFilter: {}, Map, RegExp, Object };
        vm.createContext(ctx);
        vm.runInContext(fs.readFileSync(process.argv[1] + "/" + dict + ".js", "utf8"), ctx);
        vm.runInContext(fs.readFileSync(process.argv[1] + "/i18n.js", "utf8") + ";this.UIx = UI; this.trx = tr; this.nounx = nounFor;", ctx);
        return { lang: ctx.UIx.lang, theme: html.dataset.theme, settings: ctx.trx("Settings"), padded: ctx.trx(" Settings "),
                 pattern: ctx.trx("All 12 tags"), nested: ctx.trx("Show everything tagged \u201cbeach\u201d"),
                 unknown: ctx.trx("Some text nobody wrote"), noun: ctx.nounx(3, "photo"), one: ctx.nounx(1, "album") };
      }
      console.log(JSON.stringify([run("auto", "de"), run("en", "de"), run("fr", "fr"), run("nl", "nl"), run("es", "es")]));
    """
    out = subprocess.run(["node", "-e", script, str(UI)], capture_output=True, text=True, encoding="utf-8",
                         timeout=30, check=True)
    de, en, fr, nl, es = json.loads(out.stdout)
    assert de["lang"] == "de" and de["theme"] == "dark"
    assert de["settings"] == "Einstellungen" and de["padded"] == " Einstellungen "
    assert de["pattern"] == "Alle 12 Tags"
    assert de["nested"] == "Alles mit dem Tag „beach“ anzeigen"
    assert de["unknown"] == "Some text nobody wrote"
    assert (de["noun"], de["one"]) == ("Fotos", "Album")
    assert en["lang"] == "en" and en["settings"] == "Settings" and en["pattern"] == "All 12 tags" and en["noun"] == "photos"
    assert (fr["lang"], fr["settings"], fr["padded"]) == ("fr", "Réglages", " Réglages ")
    assert (fr["noun"], fr["one"], nl["noun"], es["noun"]) == ("photos", "album", "foto’s", "fotos")
    assert nl["settings"] == "Instellingen" and es["settings"] == "Ajustes"
    assert fr["unknown"] == "Some text nobody wrote" and "12" in fr["pattern"] and fr["pattern"] != "All 12 tags"


def test_page_scripts_do_not_declare_the_same_name_twice():
    """The page scripts share one scope: a second top-level const/let/class with the same name stops the page."""
    for page in ("index.html", "m.html", "login.html"):
        html = (UI / page).read_text(encoding="utf-8")
        seen: dict[str, str] = {}
        for src in re.findall(r'<script src="/ui/([\w.-]+\.js)"', html):
            for name in re.findall(r"^(?:const|let|class)\s+([A-Za-z_$][\w$]*)", (UI / src).read_text(encoding="utf-8"), re.M):
                assert name not in seen, f"{page}: {name} in {seen.get(name)} and {src}"
                seen[name] = src
