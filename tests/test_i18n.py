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


def test_every_set_up_text_has_german():
    """The texts of the "Set up everything" card, banner and buttons (setup.js) are all in de.js."""
    d = _dictionary()
    js = re.sub(r"^\s*//.*$|\s//\s.*$", "", (UI / "setup.js").read_text(encoding="utf-8"), flags=re.M)
    texts = re.findall(r'"([A-Z][^"]*[a-z][^"]*)"', js)
    texts += [re.sub(r"\$\{[^}]*\}", "{0}", t) for t in re.findall(r"`([A-Z][^`]*)`", js) if "{fmtSize" not in t]
    texts += [f"One download of {{0}}, {{1}} {how}. Everything then runs on this PC." for how in ("at 50 Mbit/s", "on your connection")]
    assert len(texts) > 25
    missing = sorted({t for t in texts if t not in d and t.strip() not in d} - {"POST"})
    assert not missing, missing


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


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node.js")
def test_names_people_gave_are_not_translated():
    """An album, person, pin or trip called "Travel" stays "Travel", alone and inside a sentence;
    the same word as the app's own label is still translated."""
    script = """
      const vm = require("vm"), fs = require("fs");
      const html = { dataset: { langPref: "de", themePref: "dark" }, lang: "en" };
      const ctx = { window: {}, document: { documentElement: html, querySelector: () => null, addEventListener() {} },
                    navigator: { language: "de" }, matchMedia: () => ({ matches: false, addEventListener() {} }),
                    NodeFilter: {}, Map, RegExp, Object, String };
      vm.createContext(ctx);
      vm.runInContext(fs.readFileSync(process.argv[1] + "/de.js", "utf8"), ctx);
      vm.runInContext(fs.readFileSync(process.argv[1] + "/i18n.js", "utf8") + ";this.trx = tr; this.nmx = nm; this.plainx = plainText;", ctx);
      const { trx: tr, nmx: nm, plainx: plain } = ctx;
      console.log(JSON.stringify({
        label: tr("Travel"), alone: plain(tr(nm("Travel"))), padded: plain(tr(" " + nm("Home") + " ")),
        sentence: plain(tr(`Added to ${nm("Travel")}.`)), two: plain(tr(`Merge into ${nm("Settings")}?`)),
        fallback: tr(`Merge into ${nm("") || "this person"}?`), nested: plain(tr(`says \u201c${nm("Travel")}\u201d`)),
        twice: nm(nm("Travel")), empty: [nm(""), nm(null), nm(undefined)],
        marks: tr(nm("Travel")).startsWith("\u2068") && tr(nm("Travel")).endsWith("\u2069"),
        list: plain(tr(`Around ${nm("Settings")}`)),
      }));
    """
    out = subprocess.run(["node", "-e", script, str(UI)], capture_output=True, text=True, encoding="utf-8",
                         timeout=30, check=True)
    r = json.loads(out.stdout)
    assert r["label"] == "Reisen"                       # the app's own "Travel" is still German
    assert r["alone"] == "Travel" and r["padded"] == " Home "
    assert r["sentence"] == "Zu Travel hinzugefügt."
    assert r["two"] == "Mit Settings zusammenführen?"
    assert r["fallback"].startswith("Mit ") and "\u2068" not in r["fallback"]   # no name: the words around it still translate
    assert r["nested"] == "sagt „Travel“"
    assert r["twice"] == "\u2068Travel\u2069" and r["empty"] == ["", None, None] and r["marks"]
    assert r["list"] == "Rund um Settings"


def test_names_are_marked_where_they_are_shown():
    """Album, person, place and pin names go through nm() before tr() sees them (PC and phone page)."""
    must = {
        "collect.js": ["h(\"strong\", {}, nm(a.name))", "Album “${nm(name)}” made", "added to “${nm(name)}”"],
        "people.js": ["nm(p.name) || \"Add a name\"", "const name = nm(f.name) ||", "openPlace(\"place\", t.id, nm(t.name)",
                      "`Somewhere in ${nmc(c.name)}`"],
        "travel.js": [".map((n) => nm((t.countries || [])", "nm(p.name) || where || \"Pinned place\""],
        "globe.js": ["`Near ${N(town.name)}`", "`Near ${N(pin.name)}`"],
        "m.js": ["name: nm(p.name) || \"Someone\"", "pick({ id: a.id, name: nm(a.name) })", "state.place = { id: t.id, name: nm(t.name) }",
                 "`Added to ${nm(a.name)}.`", "nm(f.name)))))"],
        "app.js": ["h(\"span\", { class: \"name-tag\" }, nm(n.name))", "“${nm(f.q)}”"],
    }
    for name, needles in must.items():
        src = (UI / name).read_text(encoding="utf-8")
        for n in needles:
            assert n in src, f"{name}: {n}"
    # The name a copy is saved under goes to the server without the marks.
    assert "plainText(S.scope?.name)" in (UI / "collect.js").read_text(encoding="utf-8")


def test_page_scripts_do_not_declare_the_same_name_twice():
    """The page scripts share one scope: a second top-level const/let/class with the same name stops the page."""
    for page in ("index.html", "m.html", "login.html"):
        html = (UI / page).read_text(encoding="utf-8")
        seen: dict[str, str] = {}
        for src in re.findall(r'<script src="/ui/([\w.-]+\.js)"', html):
            for name in re.findall(r"^(?:const|let|class)\s+([A-Za-z_$][\w$]*)", (UI / src).read_text(encoding="utf-8"), re.M):
                assert name not in seen, f"{page}: {name} in {seen.get(name)} and {src}"
                seen[name] = src


def test_no_null_is_written_on_a_page():
    """The browser's own append() and replaceChildren() write null as the word "null"; only h() leaves it out."""
    bad = []
    for path in sorted(UI.glob("*.js")):
        text = path.read_text(encoding="utf-8")
        for m in re.finditer(r"\.(?:append|prepend|replaceChildren)\(", text):
            depth, i, quote, own = 1, m.end(), None, ""      # own: what is written directly in the call
            while depth and i < len(text):
                c = text[i]
                if quote:
                    if c == "\\":
                        i += 1
                    elif c == quote:
                        quote = None
                elif c in "\"'`":
                    quote = c
                elif c in "([{":
                    depth += 1
                elif c in ")]}":
                    depth -= 1
                elif depth == 1:
                    own += c
                i += 1
            if re.search(r":\s*(?:null|undefined|false)\b|&&", own):
                bad.append(f"{path.name}:{text.count(chr(10), 0, m.start()) + 1}")
    assert bad == []


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_nas_words_and_country_names():
    """On a NAS "this PC" reads NAS (with the right article); countries come in the language in use."""
    script = """
      const vm = require("vm"), fs = require("fs");
      const run = (lang, server, path, code) => {
        const html = { dataset: { langPref: lang, themePref: "dark", ...(server ? { server: "" } : {}) }, lang: "en" };
        const ctx = { window: {}, location: { pathname: path }, document: { documentElement: html, querySelector: () => null, addEventListener() {}, readyState: "complete" },
          navigator: { languages: ["en"] }, matchMedia: () => ({ matches: false, addEventListener() {} }), Intl, console };
        vm.createContext(ctx);
        if (lang !== "en") vm.runInContext(fs.readFileSync(`${process.argv[1]}/${lang}.js`, "utf8"), ctx);
        return vm.runInContext(fs.readFileSync(process.argv[1] + "/i18n.js", "utf8") + ";" + code, ctx);
      };
      const own = 'tr("Everything runs on this PC.")', up = 'tr("Upload to your PC")', lost = 'tr("Only in the cloud (OneDrive), not on this PC.")';
      const lands = '["The Netherlands", "Italy", "Turkey", "Nowhere"].map(countryName)';
      console.log(JSON.stringify({
        pc: run("de", false, "/", own), en: run("en", true, "/", own), de: run("de", true, "/", own), nl: run("nl", true, "/", own),
        up: run("de", true, "/m", up), kept: run("de", true, "/", lost), name: run("en", true, "/", 'plainText(tr("Added to " + nm("this PC") + "."))'),
        lands: run("de", false, "/", lands), same: run("en", false, "/", lands),
      }));
    """
    out = subprocess.run(["node", "-e", script, str(UI)], capture_output=True, text=True, encoding="utf-8",
                         timeout=30, check=True)
    r = json.loads(out.stdout)
    assert r["pc"] == "Alles läuft auf diesem PC."
    assert r["en"] == "Everything runs on this NAS." and r["de"] == "Alles läuft auf diesem NAS."
    assert r["nl"].endswith("deze NAS.")
    assert r["up"] == "Auf deinen PC hochladen".replace("deinen PC", "dein NAS")
    assert "PC" in r["kept"] and "this PC" in r["name"]
    assert r["lands"] == ["Niederlande", "Italien", "Türkei", "Nowhere"]
    assert r["same"] == ["The Netherlands", "Italy", "Turkey", "Nowhere"]
