"use strict";
// Language and theme, before anything is drawn. Loaded first by index.html and m.html.
//
// Language: the texts are written in English in the code; with German on (Settings → Appearance,
// or "Automatic" and Windows / the phone in German), every text goes through tr(), which looks it
// up in de.js. Texts with numbers or names in them ("{0} photos placed from it") match a pattern;
// the parts filled in are looked up too. Anything not in de.js stays English.
//
// Theme: "system" follows Windows (or the phone), or "light" / "dark". The PC's server writes the
// choices into <html data-theme-pref data-lang-pref> when it serves the page.

const UI = { lang: "en", locale: "en-GB", cache: new Map(), patterns: null };

function applyTheme(pref) {
  const root = document.documentElement;
  root.dataset.themePref = pref || "system";
  const light = pref === "light" || (pref !== "dark" && matchMedia("(prefers-color-scheme: light)").matches);
  root.dataset.theme = light ? "light" : "dark";
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.content = light ? "#F6F7F9" : "#0E1013";
}
applyTheme(document.documentElement.dataset.themePref);
matchMedia("(prefers-color-scheme: light)").addEventListener("change", () => applyTheme(document.documentElement.dataset.themePref));

(function pickLanguage() {
  const pref = document.documentElement.dataset.langPref || "auto";
  const de = pref === "de" || (pref === "auto" && /^de\b/i.test(navigator.language || ""));
  UI.lang = de ? "de" : "en";
  UI.locale = de ? "de-DE" : "en-GB";
  document.documentElement.lang = UI.lang;
})();

function _patterns() {
  if (UI.patterns) return UI.patterns;
  const esc = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  UI.patterns = Object.keys(window.UI_DE || {}).filter((k) => /\{\d\}/.test(k)).map((k) => {
    const order = [];
    const re = new RegExp("^" + k.split(/(\{\d\})/).map((part) => {
      const m = /^\{(\d)\}$/.exec(part);
      if (m) { order.push(+m[1]); return "([\\s\\S]*?)"; }
      return esc(part);
    }).join("") + "$");
    return { re, order, de: window.UI_DE[k], weight: k.replace(/\{\d\}/g, "").length };
  }).filter((p) => p.weight >= 2).sort((a, b) => b.weight - a.weight);
  return UI.patterns;
}

// The German for an English text (or the text itself).
function tr(s) {
  if (UI.lang === "en" || typeof s !== "string" || !/[A-Za-z]{2}/.test(s)) return s;
  const dict = window.UI_DE || {};
  if (Object.prototype.hasOwnProperty.call(dict, s)) return dict[s];
  const cached = UI.cache.get(s);
  if (cached !== undefined) return cached;
  let out = s;
  const trim = /^(\s*)([\s\S]*?)(\s*)$/.exec(s);
  if (trim[2] !== s && Object.prototype.hasOwnProperty.call(dict, trim[2])) {
    out = trim[1] + dict[trim[2]] + trim[3];
  } else {
    for (const p of _patterns()) {
      const m = p.re.exec(s);
      if (!m) continue;
      const parts = {};
      p.order.forEach((n, i) => { parts[n] = m[i + 1]; });
      out = p.de.replace(/\{(\d)\}/g, (_, n) => (parts[n] === undefined ? "" : tr(parts[n])));
      break;
    }
  }
  if (UI.cache.size > 5000) UI.cache.clear();
  UI.cache.set(s, out);
  return out;
}

// "3 photos" / "3 Fotos": the noun in the right number, then the number in front.
const DE_NOUNS = {
  item: ["Eintrag", "Einträge"], photo: ["Foto", "Fotos"], video: ["Video", "Videos"], file: ["Datei", "Dateien"],
  result: ["Ergebnis", "Ergebnisse"], face: ["Gesicht", "Gesichter"], request: ["Anfrage", "Anfragen"],
  point: ["Punkt", "Punkte"], place: ["Ort", "Orte"], picture: ["Bild", "Bilder"], person: ["Person", "Personen"],
  favourite: ["Favorit", "Favoriten"], album: ["Album", "Alben"], tag: ["Tag", "Tags"],
  "photo and video": ["Foto oder Video", "Fotos und Videos"], "other photo": ["anderes Foto", "andere Fotos"],
  note: ["Hinweis", "Hinweise"], "named person": ["benannte Person", "benannte Personen"],
  "more person": ["weitere Person", "weitere Personen"], match: ["Treffer", "Treffer"], day: ["Tag", "Tage"],
  country: ["Land", "Länder"], folder: ["Ordner", "Ordner"], copy: ["Kopie", "Kopien"], drive: ["Laufwerk", "Laufwerke"],
  group: ["Gruppe", "Gruppen"], series: ["Serie", "Serien"], minute: ["Minute", "Minuten"], second: ["Sekunde", "Sekunden"],
  hour: ["Stunde", "Stunden"], phone: ["Handy", "Handys"], scene: ["Szene", "Szenen"], line: ["Zeile", "Zeilen"],
  question: ["Frage", "Fragen"], screenshot: ["Screenshot", "Screenshots"], download: ["Download", "Downloads"],
};
function nounFor(n, word, many) {
  if (UI.lang === "de") {
    const de = DE_NOUNS[word];
    if (de) return n === 1 ? de[0] : de[1];
  }
  return n === 1 ? word : many || word + "s";
}

// The page's own HTML (index.html, m.html): its texts, labels and placeholders.
function translatePage(root = document.body) {
  if (UI.lang === "en" || !root) return;
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  const nodes = [];
  while (walker.nextNode()) nodes.push(walker.currentNode);
  for (const t of nodes) {
    if (t.parentElement && /^(SCRIPT|STYLE)$/.test(t.parentElement.tagName)) continue;
    const s = t.nodeValue, inner = s.trim();
    if (!inner) continue;
    const d = tr(inner.replace(/\s+/g, " "));
    if (d !== inner) t.nodeValue = s.replace(inner, d);
  }
  for (const el of root.querySelectorAll("[aria-label], [title], [placeholder]")) {
    for (const a of ["aria-label", "title", "placeholder"]) {
      if (el.hasAttribute(a)) el.setAttribute(a, tr(el.getAttribute(a)));
    }
  }
}
document.addEventListener("DOMContentLoaded", () => translatePage());
