"use strict";
// Language and theme, before anything is drawn. Loaded first by index.html and m.html.
//
// Language: the texts are written in English in the code; with another language on (Settings →
// Appearance, or "Automatic" and Windows / the phone in that language), every text goes through tr(),
// which looks it up in that language's dictionary (de.js, fr.js, es.js, it.js, nl.js: only the one
// in use is loaded). Texts with numbers or names in them ("{0} photos placed from it") match a
// pattern; the parts filled in are looked up too. Anything not in the dictionary stays English.
//
// Theme: "system" follows Windows (or the phone), or "light" / "dark". The PC's server writes the
// choices into <html data-theme-pref data-lang-pref> when it serves the page.

const UI = { lang: "en", locale: "en-GB", cache: new Map(), patterns: null };
// The languages ImageSorter speaks besides English: the locale for dates and numbers.
const UI_LOCALES = { de: "de-DE", fr: "fr-FR", es: "es-ES", it: "it-IT", nl: "nl-NL" };
const dictionary = () => window["UI_" + UI.lang.toUpperCase()] || {};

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
  const auto = (navigator.languages && navigator.languages.length ? navigator.languages : [navigator.language || ""])
    .map((l) => String(l).slice(0, 2).toLowerCase()).find((l) => l === "en" || UI_LOCALES[l]);
  const lang = pref === "auto" ? auto : pref;
  UI.lang = UI_LOCALES[lang] ? lang : "en";
  UI.locale = UI_LOCALES[UI.lang] || "en-GB";
  document.documentElement.lang = UI.lang;
  // The dictionary, before the page's own scripts (this runs from <head>, while the page is read).
  if (UI.lang !== "en" && !window["UI_" + UI.lang.toUpperCase()] && document.readyState === "loading" && document.write) {
    document.write(`<script src="/ui/${UI.lang}.js"><\/script>`);
  }
})();

function _patterns() {
  if (UI.patterns) return UI.patterns;
  const esc = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const dict = dictionary();
  UI.patterns = Object.keys(dict).filter((k) => /\{\d\}/.test(k)).map((k) => {
    const order = [];
    const re = new RegExp("^" + k.split(/(\{\d\})/).map((part) => {
      const m = /^\{(\d)\}$/.exec(part);
      if (m) { order.push(+m[1]); return "([\\s\\S]*?)"; }
      return esc(part);
    }).join("") + "$");
    return { re, order, to: dict[k], weight: k.replace(/\{\d\}/g, "").length };
  }).filter((p) => p.weight >= 2).sort((a, b) => b.weight - a.weight);
  return UI.patterns;
}

// A name someone gave (an album, a person, a pin, a place, a trip, a file): shown as it is, never
// looked up in the dictionary, also inside a sentence ("Added to {0}."). It is wrapped in the Unicode
// isolate marks U+2068 and U+2069: they are not drawn, and keep a name in another script from turning
// the sentence around it. Only for showing: never send a wrapped name back to the server.
const NAME_OPEN = "\u2068", NAME_CLOSE = "\u2069";
function nm(s) {
  if (s === null || s === undefined || s === "") return s;
  s = String(s);
  return s.startsWith(NAME_OPEN) ? s : NAME_OPEN + s.replace(/[\u2068\u2069]/g, "") + NAME_CLOSE;
}

// The text without the marks nm() put around names, for sending to the server.
const plainText = (s) => (typeof s === "string" ? s.replace(/[\u2068\u2069]/g, "") : s);

// On a NAS the texts say NAS where they mean the machine ImageSorter runs on ("Everything runs on this
// PC"). Not where a real PC is meant (Claude Desktop, Windows, waking a PC, the Android app), and on
// the big page only "this PC" and "your PC". Names (nm) stay as they are.
UI.nas = "server" in document.documentElement.dataset;
UI.phonePage = typeof location !== "undefined" && location.pathname.startsWith("/m");
const NAS_ARTICLES = {
  en: "this|your|the", de: "diesem|deinem|dem|am|vom|zum|beim|im", fr: "ce|le|votre|ton|au|du", es: "este|el|tu|al|del|ese",
  it: "questo|il|tuo|sul|al|dal|del|nel|quel", nl: "deze|de|je|die|uw",
};
// German: der PC, but das NAS.
const NAS_GERMAN = { diesen: "dieses", dieser: "dieses", dieses: "dieses", den: "das", der: "das", dein: "dein", deinen: "dein", des: "des" };
function nasWords(s, out) {
  if (!(UI.phonePage ? /\b(this|your|the) PC\b/i : /\b(this|your) PC\b/i).test(s)) return out;
  if (/Claude|Windows|Syncthing|Tailscale|Android|BIOS|cable|\bwak(e|ing)\b|without a PC|OneDrive|Wi-Fi/i.test(s)) return out;
  if (out.includes(NAME_OPEN)) {           // not inside a name
    return out.split(/(\u2068[^\u2069]*\u2069)/).map((part) => (part.startsWith(NAME_OPEN) ? part : nasPart(part))).join("");
  }
  return nasPart(out);
}
function nasPart(out) {
  if (UI.lang === "de") {
    out = out.replace(/(^|[^\p{L}])(diesen|dieser|dieses|den|der|dein|deinen|des) PCs?(?![\p{L}-])/giu, (m, before, word) => {
      const to = NAS_GERMAN[word.toLowerCase()];
      return `${before}${word[0] === word[0].toUpperCase() ? to[0].toUpperCase() + to.slice(1) : to} NAS`;
    });
  }
  return out.replace(new RegExp(`(^|[^\\p{L}])(${NAS_ARTICLES[UI.lang]}) (?:PC|pc)(?![\\p{L}-])`, "giu"), "$1$2 NAS");
}

// A country's name in the language in use: the server knows them in English. Shown as a name (nm).
const COUNTRY_CODES = {      // the names that the browser spells in another way (data/places/countries.tsv)
  "Antigua and Barbuda": "AG", "Aland Islands": "AX", "Bosnia and Herzegovina": "BA", "Saint Barthelemy": "BL",
  "Bonaire, Saint Eustatius and Saba": "BQ", "Cocos Islands": "CC", "Democratic Republic of the Congo": "CD",
  "Republic of the Congo": "CG", "Ivory Coast": "CI", "Cabo Verde": "CV", Curacao: "CW", France: "FR", "United Kingdom": "GB",
  "South Georgia and the South Sandwich Islands": "GS", "Hong Kong": "HK", "Heard Island and McDonald Islands": "HM",
  "Saint Kitts and Nevis": "KN", "Saint Lucia": "LC", "Saint Martin": "MF", Myanmar: "MM", Macao: "MO", "The Netherlands": "NL",
  "Saint Pierre and Miquelon": "PM", Pitcairn: "PN", "Palestinian Territory": "PS", Reunion: "RE", Serbia: "RS", Russia: "RU",
  "Saint Helena": "SH", "Svalbard and Jan Mayen": "SJ", "Sao Tome and Principe": "ST", "Turks and Caicos Islands": "TC",
  "Timor Leste": "TL", Turkey: "TR", "Trinidad and Tobago": "TT", "United States Minor Outlying Islands": "UM", Vatican: "VA",
  "Saint Vincent and the Grenadines": "VC", "Wallis and Futuna": "WF", "Burkina Faso": "BF", Benin: "BJ",
};
function countryName(name) {
  if (!name || UI.lang === "en" || !Intl.DisplayNames) return name;
  if (!UI.countries) {
    const english = new Intl.DisplayNames("en", { type: "region", fallback: "none" });
    const here = new Intl.DisplayNames(UI.lang, { type: "region", fallback: "none" });
    UI.countries = new Map();
    const letters = [..."ABCDEFGHIJKLMNOPQRSTUVWXYZ"];
    for (const a of letters) for (const b of letters) {
      const en = english.of(a + b), to = here.of(a + b);
      if (en && to) UI.countries.set(en, to);
    }
    for (const [en, cc] of Object.entries(COUNTRY_CODES)) if (here.of(cc)) UI.countries.set(en, here.of(cc));
  }
  return UI.countries.get(name) || name;
}
const nmc = (name) => nm(countryName(name));

// An English text in the language in use (or the text itself).
function tr(s) {
  const out = trNames(s);
  return UI.nas && typeof s === "string" ? nasWords(s, out) : out;
}

function trNames(s) {
  if (UI.lang === "en" || typeof s !== "string" || !/[A-Za-z]{2}/.test(s)) return s;
  if (s.includes(NAME_OPEN)) {
    // Each name becomes a numbered stand-in while the rest is translated, then goes back in as it was.
    const names = [];
    const masked = s.replace(/\u2068[^\u2068\u2069]*\u2069/g, (m) => NAME_OPEN + (names.push(m) - 1) + NAME_CLOSE);
    if (/^\u2068\d+\u2069$/.test(masked)) return s;
    return trText(masked).replace(/\u2068(\d+)\u2069/g, (m, i) => (names[+i] === undefined ? m : names[+i]));
  }
  return trText(s);
}

function trText(s) {
  const dict = dictionary();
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
      out = p.to.replace(/\{(\d)\}/g, (_, n) => (parts[n] === undefined ? "" : tr(parts[n])));
      break;
    }
  }
  if (UI.cache.size > 5000) UI.cache.clear();
  UI.cache.set(s, out);
  return out;
}

// "3 photos" / "3 Fotos": the noun in the right number (one, many), then the number in front.
const NOUNS = {
  de: {
    moment: ["Moment", "Momente"],
    event: ["Ereignis", "Ereignisse"], "best shot": ["bestes Foto", "beste Fotos"], burst: ["Serie", "Serien"],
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
    trip: ["Reise", "Reisen"], "day trip": ["Tagesausflug", "Tagesausflüge"], "GPS point": ["GPS-Punkt", "GPS-Punkte"],
  },
  fr: {
    moment: ["moment", "moments"],
    event: ["événement", "événements"], "best shot": ["meilleure photo", "meilleures photos"], burst: ["rafale", "rafales"],
    item: ["élément", "éléments"], photo: ["photo", "photos"], video: ["vidéo", "vidéos"], file: ["fichier", "fichiers"],
    result: ["résultat", "résultats"], face: ["visage", "visages"], request: ["demande", "demandes"],
    point: ["point", "points"], place: ["lieu", "lieux"], picture: ["image", "images"], person: ["personne", "personnes"],
    favourite: ["favori", "favoris"], album: ["album", "albums"], tag: ["étiquette", "étiquettes"],
    "photo and video": ["photo ou vidéo", "photos et vidéos"], "other photo": ["autre photo", "autres photos"],
    note: ["remarque", "remarques"], "named person": ["personne nommée", "personnes nommées"],
    "more person": ["autre personne", "autres personnes"], match: ["correspondance", "correspondances"], day: ["jour", "jours"],
    country: ["pays", "pays"], folder: ["dossier", "dossiers"], copy: ["copie", "copies"], drive: ["lecteur", "lecteurs"],
    group: ["groupe", "groupes"], series: ["série", "séries"], minute: ["minute", "minutes"], second: ["seconde", "secondes"],
    hour: ["heure", "heures"], phone: ["téléphone", "téléphones"], scene: ["scène", "scènes"], line: ["ligne", "lignes"],
    question: ["question", "questions"], screenshot: ["capture d’écran", "captures d’écran"], download: ["téléchargement", "téléchargements"],
    trip: ["voyage", "voyages"], "day trip": ["excursion d’un jour", "excursions d’un jour"], "GPS point": ["point GPS", "points GPS"],
  },
  es: {
    moment: ["momento", "momentos"],
    event: ["evento", "eventos"], "best shot": ["mejor foto", "mejores fotos"], burst: ["ráfaga", "ráfagas"],
    item: ["elemento", "elementos"], photo: ["foto", "fotos"], video: ["vídeo", "vídeos"], file: ["archivo", "archivos"],
    result: ["resultado", "resultados"], face: ["cara", "caras"], request: ["solicitud", "solicitudes"],
    point: ["punto", "puntos"], place: ["lugar", "lugares"], picture: ["imagen", "imágenes"], person: ["persona", "personas"],
    favourite: ["favorito", "favoritos"], album: ["álbum", "álbumes"], tag: ["etiqueta", "etiquetas"],
    "photo and video": ["foto o vídeo", "fotos y vídeos"], "other photo": ["otra foto", "otras fotos"],
    note: ["aviso", "avisos"], "named person": ["persona con nombre", "personas con nombre"],
    "more person": ["persona más", "personas más"], match: ["coincidencia", "coincidencias"], day: ["día", "días"],
    country: ["país", "países"], folder: ["carpeta", "carpetas"], copy: ["copia", "copias"], drive: ["unidad", "unidades"],
    group: ["grupo", "grupos"], series: ["serie", "series"], minute: ["minuto", "minutos"], second: ["segundo", "segundos"],
    hour: ["hora", "horas"], phone: ["móvil", "móviles"], scene: ["escena", "escenas"], line: ["línea", "líneas"],
    question: ["pregunta", "preguntas"], screenshot: ["captura", "capturas"], download: ["descarga", "descargas"],
    trip: ["viaje", "viajes"], "day trip": ["excursión de un día", "excursiones de un día"], "GPS point": ["punto GPS", "puntos GPS"],
  },
  it: {
    moment: ["momento", "momenti"],
    event: ["evento", "eventi"], "best shot": ["foto migliore", "foto migliori"], burst: ["raffica", "raffiche"],
    item: ["elemento", "elementi"], photo: ["foto", "foto"], video: ["video", "video"], file: ["file", "file"],
    result: ["risultato", "risultati"], face: ["volto", "volti"], request: ["richiesta", "richieste"],
    point: ["punto", "punti"], place: ["luogo", "luoghi"], picture: ["immagine", "immagini"], person: ["persona", "persone"],
    favourite: ["preferito", "preferiti"], album: ["album", "album"], tag: ["tag", "tag"],
    "photo and video": ["foto o video", "foto e video"], "other photo": ["altra foto", "altre foto"],
    note: ["nota", "note"], "named person": ["persona con nome", "persone con nome"],
    "more person": ["altra persona", "altre persone"], match: ["corrispondenza", "corrispondenze"], day: ["giorno", "giorni"],
    country: ["paese", "paesi"], folder: ["cartella", "cartelle"], copy: ["copia", "copie"], drive: ["unità", "unità"],
    group: ["gruppo", "gruppi"], series: ["serie", "serie"], minute: ["minuto", "minuti"], second: ["secondo", "secondi"],
    hour: ["ora", "ore"], phone: ["telefono", "telefoni"], scene: ["scena", "scene"], line: ["riga", "righe"],
    question: ["domanda", "domande"], screenshot: ["screenshot", "screenshot"], download: ["download", "download"],
    trip: ["viaggio", "viaggi"], "day trip": ["gita di un giorno", "gite di un giorno"], "GPS point": ["punto GPS", "punti GPS"],
  },
  nl: {
    moment: ["moment", "momenten"],
    event: ["gebeurtenis", "gebeurtenissen"], "best shot": ["beste foto", "beste foto’s"], burst: ["reeks", "reeksen"],
    item: ["item", "items"], photo: ["foto", "foto’s"], video: ["video", "video’s"], file: ["bestand", "bestanden"],
    result: ["resultaat", "resultaten"], face: ["gezicht", "gezichten"], request: ["verzoek", "verzoeken"],
    point: ["punt", "punten"], place: ["plaats", "plaatsen"], picture: ["afbeelding", "afbeeldingen"], person: ["persoon", "personen"],
    favourite: ["favoriet", "favorieten"], album: ["album", "albums"], tag: ["tag", "tags"],
    "photo and video": ["foto of video", "foto’s en video’s"], "other photo": ["andere foto", "andere foto’s"],
    note: ["melding", "meldingen"], "named person": ["persoon met naam", "personen met naam"],
    "more person": ["andere persoon", "andere personen"], match: ["treffer", "treffers"], day: ["dag", "dagen"],
    country: ["land", "landen"], folder: ["map", "mappen"], copy: ["kopie", "kopieën"], drive: ["schijf", "schijven"],
    group: ["groep", "groepen"], series: ["serie", "series"], minute: ["minuut", "minuten"], second: ["seconde", "seconden"],
    hour: ["uur", "uur"], phone: ["telefoon", "telefoons"], scene: ["scène", "scènes"], line: ["regel", "regels"],
    question: ["vraag", "vragen"], screenshot: ["screenshot", "screenshots"], download: ["download", "downloads"],
    trip: ["reis", "reizen"], "day trip": ["dagtrip", "dagtrips"], "GPS point": ["gps-punt", "gps-punten"],
  },
};
function nounFor(n, word, many) {
  const forms = (NOUNS[UI.lang] || {})[word];
  // French counts 0 and 1 as one; the others only 1.
  if (forms) return n === 1 || (UI.lang === "fr" && n === 0) ? forms[0] : forms[1];
  return n === 1 ? word.replace("photo and video", "photo or video") : many || word + "s";
}

// The page's own HTML (index.html, m.html): its texts, labels and placeholders.
function translatePage(root = document.body) {
  if ((UI.lang === "en" && !UI.nas) || !root) return;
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
