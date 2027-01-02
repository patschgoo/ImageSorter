"use strict";
// The phone page: search and browse the library from a phone, over Tailscale (see phone.py).
// It looks, and (if allowed on the PC) stars photos and puts them in albums. Nothing is deleted from here.

// Older phones (Android 11 as it was sold) have a web view without this.
if (!Element.prototype.replaceChildren) Element.prototype.replaceChildren = function (...kids) { this.textContent = ""; this.append(...kids); };

const KEY = "imagesorter.phone.key";
const PAGE = 90;
const $ = (id) => document.getElementById(id);

const state = {
  key: localStorage.getItem(KEY),
  view: "library",
  q: "", kind: "", person: null, place: null, country: null, area: null, dates: null,
  items: [], total: 0, offset: 0, mode: "timeline", loading: false, done: false, lastMonth: null, gen: 0,
  me: null,
};

// -- small helpers -----------------------------------------------------------------------
function h(tag, attrs = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === null || v === undefined || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "class") el.className = v;
    else el.setAttribute(k, v === true ? "" : (k === "aria-label" || k === "placeholder" || k === "title") ? tr(String(v)) : v);
  }
  for (const kid of kids.flat()) if (kid !== null && kid !== undefined && kid !== false) el.append(typeof kid === "string" ? tr(kid) : kid);
  return el;
}
// On a NAS this page is /m of ImageSorter itself and the browser's login (a cookie) stands in for pairing.
const ON_NAS = location.pathname.replace(/\/$/, "") === "/m";
function withKey(path) { return state.key ? `${path}${path.includes("?") ? "&" : "?"}t=${encodeURIComponent(state.key)}` : path; }

async function api(path, opts = {}) {
  let r;
  try {
    r = await fetch(path, {
      method: opts.method || "GET",
      headers: { "Content-Type": "application/json", ...(state.key ? { "X-Token": state.key } : {}) },
      body: opts.body ? JSON.stringify(opts.body) : undefined,
      cache: "no-store",
    });
  } catch { throw new Error("The PC does not answer right now."); }       // the browser's own words say nothing ("Failed to fetch")
  const data = await r.json().catch(() => ({}));
  if (r.status === 401 && ON_NAS) { location.replace("/login?next=/m"); throw new Error("Please log in."); }
  if (r.status === 401 && !opts.pairing) { forget(); throw new Error(data.error || "Not paired"); }
  if (!r.ok) throw new Error(data.error || `Error ${r.status}`);
  return data;
}

let toastTimer;
function toast(msg, ms = 3500) {
  const t = $("toast");
  t.textContent = tr(msg); t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { t.hidden = true; }, ms);
}

function parseLocal(iso) {
  const m = iso && /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})/.exec(iso);
  return m ? new Date(+m[1], +m[2] - 1, +m[3], +m[4], +m[5], +m[6]) : null;
}
function fmtDuration(s) {
  s = Math.round(s || 0);
  const hh = Math.floor(s / 3600), mm = Math.floor((s % 3600) / 60), ss = s % 60;
  return hh ? `${hh}:${String(mm).padStart(2, "0")}:${String(ss).padStart(2, "0")}` : `${mm}:${String(ss).padStart(2, "0")}`;
}
// Only a file date (often the day it was copied) is no date: such items come last, under "No date".
const undated = (it) => !it.taken || !it.time_source || it.time_source === "mtime";
function monthOf(it) { return undated(it) ? "none" : it.taken.slice(0, 7); }
function monthLabel(key) {
  if (key === "none") return "No date";
  const [y, m] = key.split("-");
  return new Date(+y, +m - 1, 1).toLocaleDateString(UI.locale, { month: "long", year: "numeric" });
}
function plural(n, word, many) { return `${n.toLocaleString(UI.locale)} ${nounFor(n, word, many)}`; }

// -- pairing ---------------------------------------------------------------------------------
function phoneName() {
  const ua = navigator.userAgent;
  if (/iPhone/.test(ua)) return "iPhone";
  if (/iPad/.test(ua)) return "iPad";
  const m = /Android [\d.]+; ([^;)]+)\)/.exec(ua);
  if (m && m[1] !== "K") return m[1].trim();
  if (/Android/.test(ua)) return "Android phone";
  return "Browser";
}

async function pairWith(code) {
  $("pair-error").textContent = "";
  try {
    const r = await api("/api/phone/pair", { method: "POST", body: { code, name: phoneName() }, pairing: true });
    state.key = r.key;
    localStorage.setItem(KEY, r.key);
    history.replaceState(null, "", "/");
    start();
  } catch (e) {
    history.replaceState(null, "", "/");
    showPair(e.message);
  }
}

// Inside the Android app (android/ in the repository), window.ImageSorterApp is the app's own side:
// its upload button opens the app's Backup screen, and a phone removed on the PC goes back to pairing there.
const APP = window.ImageSorterApp || null;

function forget() {
  state.key = null;
  localStorage.removeItem(KEY);
  if (APP) { APP.unpaired(); return; }
  showPair("This phone is no longer paired. Pair it again in ImageSorter on your PC: Settings → Phone.");
}

function showPair(error = "") {
  closeViewer(true);
  $("app").hidden = true;
  $("pair").hidden = false;
  $("pair-error").textContent = tr(error);
}

$("pair-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const code = $("pair-code").value.trim();
  if (code) pairWith(code);
});

// -- library ------------------------------------------------------------------------------------
function query(offset) {
  const p = new URLSearchParams({ limit: PAGE, offset });
  if (state.q) p.set("q", state.q);
  if (state.kind) p.set("kind", state.kind);
  if (state.person) p.set("person", state.person.id);
  if (state.place) p.set("place", state.place.id);
  if (state.country) p.set("country", state.country.cc);
  if (state.area) p.set("bbox", state.area.box);
  if (state.album) p.set(state.album.fav ? "fav" : "album", state.album.fav ? "1" : state.album.id);
  for (const [k, v] of Object.entries(state.dates || {})) p.set(k, v);
  return `/api/media?${p}`;
}

function reload() {
  state.gen++;
  clearAnswer();
  Object.assign(state, { items: [], total: 0, offset: 0, done: false, loading: false, lastMonth: null });
  $("grid").innerHTML = "";
  $("count").textContent = "";
  $("more").textContent = "";
  renderScope();
  loadMore();
}

async function loadMore() {
  if (state.loading || state.done) return;
  state.loading = true;
  const gen = state.gen;
  $("more").textContent = tr("Loading…");
  let r;
  try {
    r = await api(query(state.offset));
  } catch (e) {
    if (gen === state.gen) { $("more").textContent = tr(e.message); state.loading = false; }
    return;
  }
  if (gen !== state.gen) return;
  state.loading = false;
  state.mode = r.mode;
  state.total = r.total;
  const start = state.items.length;
  state.items.push(...r.items);
  state.offset += r.items.length;
  state.done = r.items.length < PAGE || state.offset >= r.total;
  renderCount(r);
  renderTiles(r.items, start);
  $("more").textContent = state.done ? (state.items.length > 12 ? tr("That is all.") : "") : "";
  if (!state.items.length) renderEmpty();
  else if (!state.done && $("more").getBoundingClientRect().top < innerHeight + 600) loadMore();
}

function renderCount(r) {
  const what = state.kind === "photo" ? "photo" : state.kind === "video" ? "video" : "item";
  const c = $("count");
  c.innerHTML = "";
  if (r.mode === "ranked") c.append(h("strong", {}, plural(r.total, "match")), r.weak ? " · nothing very close, these come nearest" : " · best first");
  else c.append(h("strong", {}, plural(r.total, what)), state.q || state.person || state.place || state.country || state.area || state.dates ? "" : tr(" · newest first"));
}

function renderEmpty() {
  const g = $("grid");
  if (state.q || state.person || state.place || state.country || state.area || state.kind || state.dates) {
    g.append(h("div", { class: "empty" }, h("strong", {}, "Nothing found"), "Try other words, or fewer filters."));
  } else {
    g.append(h("div", { class: "empty" }, h("strong", {}, "The library is empty"), "Add folders in ImageSorter on your PC."));
    lookAgain(5000);
  }
}

// New photos on the PC. An empty library looks again by itself: the phone's first backup lands there a little later.
// Otherwise only when the page comes back into view and nothing is going on in it, so the list never jumps.
let lookTimer;
function lookAgain(ms) {
  clearTimeout(lookTimer);
  lookTimer = setTimeout(async () => {
    const empty = !state.items.length;
    const idle = state.view === "library" && $("viewer").hidden && !state.loading && !document.querySelector(".sheet-backdrop:not([hidden])");
    if (document.hidden || !idle || (!empty && scrollY > 200)) return;      // appShown comes again
    const gen = state.gen;
    let r = null;
    try { r = await api(query(0)); } catch (e) { /* the PC is away: see below */ }
    if (gen !== state.gen) return;
    if (r && r.total !== state.total) reload();
    else if (empty) lookAgain(5000);
  }, ms);
}
function appShown() { if (state.key || ON_NAS) lookAgain(300); }      // the Android app calls it when its Backup screen closes
document.addEventListener("visibilitychange", () => { if (!document.hidden) appShown(); });

function renderTiles(items, start) {
  const g = $("grid");
  items.forEach((it, i) => {
    if (state.mode === "timeline") {
      const m = monthOf(it);
      if (m !== state.lastMonth) { g.append(h("div", { class: "month" }, monthLabel(m))); state.lastMonth = m; }
    }
    const d = undated(it) ? null : parseLocal(it.taken);
    const label = [it.kind === "video" ? "Video" : "Photo",
      d ? d.toLocaleDateString(UI.locale, { day: "numeric", month: "long", year: "numeric" }) : null,
      it.said ? `says “${nm(it.said)}”` : null].filter(Boolean).map(tr).join(", ");
    g.append(h("button", { type: "button", class: `tile${it.online ? "" : " off"}`, "aria-label": label,
      onclick: () => openViewer(start + i) },
      it.thumb ? h("img", { src: withKey(`/thumb/${it.id}`), alt: "", loading: "lazy", decoding: "async" }) : null,
      it.kind === "video" ? h("span", { class: "badge" }, "▶ " + fmtDuration(it.duration)) : null,
      it.kind === "video" && it.at > 1 ? h("span", { class: "badge at" }, "at " + fmtDuration(it.at)) : null,
      it.stacked ? h("span", { class: "badge edited", title: "Edited: the original is behind it (open it to switch)" }, "Edited") : null));
  });
}

function renderScope() {
  const s = $("scope");
  s.innerHTML = "";
  const chip = (text, clear) => h("span", { class: "chip" }, text,
    h("button", { type: "button", "aria-label": `Remove ${text}`, onclick: () => { clear(); reload(); } }, "×"));
  if (state.person) s.append(chip(state.person.name, () => { state.person = null; }));
  if (state.place) s.append(chip(state.place.name, () => { state.place = null; }));
  if (state.country) s.append(chip(state.country.name, () => { state.country = null; }));
  if (state.area) s.append(chip(state.area.name, () => { state.area = null; }));
  if (state.album) s.append(chip(state.album.name, () => { state.album = null; }));
  if (state.dates) s.append(chip(datesLabel(state.dates), () => { state.dates = null; }));
  $("date-btn").classList.toggle("on", !!state.dates);
}

// -- the calendar: a month of days with a picture each, the years, and quick picks ---------------
const cal = { month: null, months: [], undated: 0, gen: 0 };
const pad2 = (n) => String(n).padStart(2, "0");
const isoDay = (d) => `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`;
const dayLabel = (iso, opts) => new Date(+iso.slice(0, 4), +iso.slice(5, 7) - 1, +iso.slice(8, 10) || 1).toLocaleDateString(UI.locale, opts);

function datesLabel(d) {
  if (d.year === "unknown") return "No date";
  if (d.md) return `${dayLabel("2000-" + d.md, { day: "numeric", month: "short" })}, every year`;
  if (d.from === d.to) return d.from.length === 7 ? monthLabel(d.from) : dayLabel(d.from, { day: "numeric", month: "short", year: "numeric" });
  return `${dayLabel(d.from, { day: "numeric", month: "short" })} – ${dayLabel(d.to, { day: "numeric", month: "short", year: "numeric" })}`;
}

function pickDates(d) {
  state.dates = d;
  closeCalendar();
  show("library");
  reload();
}

function datesFilters() {
  const p = new URLSearchParams();
  if (state.kind) p.set("kind", state.kind);
  if (state.person) p.set("person", state.person.id);
  if (state.place) p.set("place", state.place.id);
  if (state.country) p.set("country", state.country.cc);
  if (state.area) p.set("bbox", state.area.box);
  if (state.album) p.set(state.album.fav ? "fav" : "album", state.album.fav ? "1" : state.album.id);
  return p;
}

async function openCalendar() {
  $("cal").hidden = false;
  document.body.classList.add("sheet-open");
  const sheet = $("cal-sheet");
  sheet.replaceChildren(h("p", { class: "sub" }, "Loading…"));
  const d = state.dates;
  cal.month = d && d.from ? d.from.slice(0, 7) : null;
  await renderCalendar();
}

function closeCalendar() {
  $("cal").hidden = true;
  document.body.classList.remove("sheet-open");
}

async function renderCalendar() {
  const gen = ++cal.gen;
  const p = datesFilters();
  if (cal.month) p.set("month", cal.month);
  let r;
  try { r = await api(`/api/dates?${p}`); } catch (e) { $("cal-sheet").replaceChildren(h("p", { class: "warn" }, e.message)); return; }
  if (gen !== cal.gen) return;
  cal.months = r.months;
  cal.undated = r.undated;
  if (!cal.month || !r.days) {
    // First open: the newest month with pictures.
    if (!r.months.length) { drawCalendar(null); return; }
    cal.month = r.months[0][0];
    return renderCalendar();
  }
  drawCalendar(r.days);
}

function drawCalendar(days) {
  const sheet = $("cal-sheet");
  const close = h("div", { class: "sheet-tools" },
    days ? h("button", { type: "button", class: "icon-btn", "aria-label": "Fullscreen", onclick: openFullCal }, svgIcon(FS_ICONS.expand)) : null,
    h("button", { type: "button", class: "icon-btn", "aria-label": "Close", onclick: closeCalendar }, h("span", { "aria-hidden": "true" }, "×")));
  const quick = h("div", { class: "cal-quick" },
    h("button", { type: "button", class: "pill", onclick: () => pickDates(null) }, "All dates"),
    h("button", { type: "button", class: "pill", onclick: () => pickDates({ md: isoDay(new Date()).slice(5) }) }, "This day in other years"),
    cal.undated ? h("button", { type: "button", class: "pill", onclick: () => pickDates({ year: "unknown" }) }, `No date (${cal.undated.toLocaleString(UI.locale)})`) : null);
  if (!days) {
    sheet.replaceChildren(h("div", { class: "sheet-head" }, h("strong", {}, "Dates"), close), h("p", { class: "sub" }, "No photos or videos with a date."), quick);
    return;
  }
  const ym = cal.month;
  const keys = cal.months.map((m) => m[0]);
  const at = keys.indexOf(ym);
  const older = keys.find((k) => k < ym), newer = [...keys].reverse().find((k) => k > ym);
  const go = (k) => { if (k) { cal.month = k; renderCalendar(); } };
  const first = new Date(+ym.slice(0, 4), +ym.slice(5, 7) - 1, 1);
  const len = new Date(first.getFullYear(), first.getMonth() + 1, 0).getDate();
  const grid = h("div", { class: "cal-days" });
  for (const w of ["M", "T", "W", "T", "F", "S", "S"]) grid.append(h("span", { class: "wd" }, w));
  for (let i = 0; i < (first.getDay() + 6) % 7; i++) grid.append(h("span", {}));
  for (let n = 1; n <= len; n++) {
    const day = `${ym}-${pad2(n)}`;
    const d = days[day];
    if (!d) { grid.append(h("span", { class: "day none" }, String(n))); continue; }
    const picked = state.dates && state.dates.from === day && state.dates.to === day;
    grid.append(h("button", { type: "button", class: `day has${picked ? " picked" : ""}`,
      "aria-label": `${dayLabel(day, { day: "numeric", month: "long", year: "numeric" })}: ${plural(d.n, "item")}`,
      onclick: () => pickDates({ from: day, to: day }) },
      h("img", { src: withKey(`/thumb/${d.cover}`), alt: "", loading: "lazy" }),
      h("span", { class: "n" }, String(n)), h("span", { class: "c" }, String(d.n))));
  }
  const total = at >= 0 ? cal.months[at][1] : 0;
  const years = [];
  for (const [k, n] of cal.months) {
    const y = k.slice(0, 4);
    if (years.length && years[years.length - 1].y === y) years[years.length - 1].n += n;
    else years.push({ y, n, newest: k });
  }
  const strip = h("div", { class: "cal-years", role: "group", "aria-label": "Years" },
    years.map((y) => h("button", { type: "button", class: "pill", "aria-pressed": String(y.y === ym.slice(0, 4)), onclick: () => go(y.newest) },
      h("strong", {}, y.y), " ", h("span", { class: "sub" }, y.n.toLocaleString(UI.locale)))));
  sheet.replaceChildren(
    h("div", { class: "sheet-head" }, h("strong", {}, "Dates"), close),
    strip,
    h("div", { class: "cal-head" },
      h("button", { type: "button", class: "icon-btn", "aria-label": "Older month with pictures", disabled: !older, onclick: () => go(older) }, h("span", { "aria-hidden": "true" }, "‹")),
      h("button", { type: "button", class: "cal-title", onclick: () => pickDates({ from: ym, to: ym }) },
        h("strong", {}, monthLabel(ym)), h("span", { class: "sub" }, `${plural(total, "item")} · tap for the whole month`)),
      h("button", { type: "button", class: "icon-btn", "aria-label": "Newer month with pictures", disabled: !newer, onclick: () => go(newer) }, h("span", { "aria-hidden": "true" }, "›"))),
    grid, quick);
  strip.querySelector('[aria-pressed="true"]')?.scrollIntoView({ inline: "center", block: "nearest" });
}

// -- the calendar in fullscreen: a month with 1, 2 or 6 pictures on each day, and a day by the hour --
const FS_ICONS = {
  expand: '<path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/>',
  left: '<path d="M15 18l-6-6 6-6"/>', right: '<path d="M9 18l6-6-6-6"/>', close: '<path d="M6 6l12 12M18 6L6 18"/>',
};
function svgIcon(path) {
  const span = document.createElement("span");
  span.innerHTML = `<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${path}</svg>`;
  return span.firstChild;
}
const FULL_SHAPES = { 1: [1, 1], 2: [1, 2], 6: [2, 3] };   // pictures per day: columns × rows
const full = { tab: "month", month: null, day: null, per: 2, gen: 0, cache: null };
try { const n = +localStorage.getItem("imagesorter.phone.calendar.per"); if (FULL_SHAPES[n]) full.per = n; } catch { /* fine */ }

function openFullCal() {
  full.month = cal.month;
  full.tab = "month";
  closeCalendar();
  let box = $("cal-full");
  if (!box) {
    box = h("div", { class: "cal-full", id: "cal-full", role: "dialog", "aria-modal": "true", "aria-label": "Calendar" });
    document.body.append(box);
  }
  document.body.classList.add("sheet-open");
  renderFullCal();
}

function closeFullCal() {
  full.gen++;
  $("cal-full")?.remove();
  document.body.classList.remove("sheet-open");
}

async function fullDays(ym) {
  const p = datesFilters();
  p.set("month", ym);
  p.set("per", String(full.per));
  const key = String(p);
  if (full.cache?.key !== key) full.cache = { key, r: await api(`/api/dates?${p}`) };
  return full.cache.r;
}

async function renderFullCal() {
  const box = $("cal-full");
  if (!box) return;
  const gen = ++full.gen;
  try {
    if (full.tab === "day") await fullCalDay(box, gen); else await fullCalMonth(box, gen);
  } catch (e) {
    if (gen === full.gen) box.replaceChildren(h("div", { class: "full-head" }, h("strong", {}, "Dates"),
      h("button", { type: "button", class: "icon-btn", "aria-label": "Close", onclick: closeFullCal }, svgIcon(FS_ICONS.close))), h("p", { class: "warn" }, e.message));
  }
}

function fullCount(n, videos) {
  const p = n - (videos || 0);
  return [p ? plural(p, "photo") : "", videos ? plural(videos, "video") : ""].filter(Boolean).join(", ");
}

async function fullCalMonth(box, gen) {
  const ym = full.month;
  const r = await fullDays(ym);
  if (gen !== full.gen) return;
  const keys = r.months.map((m) => m[0]);
  const older = keys.find((k) => k < ym), newer = [...keys].reverse().find((k) => k > ym);
  const go = (k) => k && (() => { full.month = k; renderFullCal(); });
  const days = Object.values(r.days || {});
  const total = days.reduce((a, d) => a + d.n, 0), videos = days.reduce((a, d) => a + d.videos, 0);
  const years = [];
  for (const [k, n] of r.months) {
    const y = k.slice(0, 4);
    if (years.length && years[years.length - 1].y === y) years[years.length - 1].n += n;
    else years.push({ y, n, newest: k });
  }
  const strip = h("div", { class: "cal-years", role: "group", "aria-label": "Years" },
    years.map((y) => h("button", { type: "button", class: "pill", "aria-pressed": String(y.y === ym.slice(0, 4)), onclick: go(y.newest) },
      h("strong", {}, y.y), " ", h("span", { class: "sub" }, y.n.toLocaleString(UI.locale)))));
  const per = h("div", { class: "full-per", role: "group", "aria-label": "Pictures per day" },
    Object.keys(FULL_SHAPES).map((n) => h("button", { type: "button", "aria-pressed": String(+n === full.per),
      onclick: () => { full.per = +n; try { localStorage.setItem("imagesorter.phone.calendar.per", n); } catch { /* fine */ } renderFullCal(); } }, n)));
  const head = h("div", { class: "full-head" },
    h("div", { class: "full-row" },
      h("button", { type: "button", class: "icon-btn", "aria-label": "Older month with pictures", disabled: !older, onclick: go(older) }, svgIcon(FS_ICONS.left)),
      h("div", { class: "full-title" }, h("strong", {}, monthLabel(ym)),
        h("span", { class: "sub" }, total ? `${fullCount(total, videos)} · ${plural(days.length, "day")}` : "Nothing this month")),
      h("button", { type: "button", class: "icon-btn", "aria-label": "Newer month with pictures", disabled: !newer, onclick: go(newer) }, svgIcon(FS_ICONS.right)),
      h("button", { type: "button", class: "icon-btn", "aria-label": "Close", onclick: closeFullCal }, svgIcon(FS_ICONS.close))),
    strip,
    h("div", { class: "full-row per-row" }, h("span", { class: "sub" }, "Pictures per day"), per));
  const [cols, rows] = FULL_SHAPES[full.per];
  const first = new Date(+ym.slice(0, 4), +ym.slice(5, 7) - 1, 1);
  const len = new Date(first.getFullYear(), first.getMonth() + 1, 0).getDate();
  const weeks = Math.ceil(((first.getDay() + 6) % 7 + len) / 7);
  const grid = h("div", { class: "full-month", style: `grid-template-rows: auto repeat(${weeks}, minmax(0, 1fr))` });
  for (const w of ["M", "T", "W", "T", "F", "S", "S"]) grid.append(h("span", { class: "wd" }, w));
  for (let i = 0; i < (first.getDay() + 6) % 7; i++) grid.append(h("span", {}));
  for (let n = 1; n <= len; n++) {
    const day = `${ym}-${pad2(n)}`;
    const d = r.days?.[day];
    if (!d) { grid.append(h("span", { class: "day none" }, String(n))); continue; }
    const pics = (d.covers || [d.cover]).slice(0, cols * rows);
    const more = d.n - pics.length;
    const rowsUsed = Math.max(1, Math.ceil(pics.length / cols)), fitCols = Math.max(1, Math.ceil(pics.length / rowsUsed));
    const fit = { cols: fitCols, span: fitCols * rowsUsed - pics.length + 1 };
    grid.append(h("button", { type: "button", class: "day has",
      "aria-label": `${dayLabel(day, { day: "numeric", month: "long", year: "numeric" })}: ${plural(d.n, "item")}`, onclick: () => { full.tab = "day"; full.day = day; renderFullCal(); } },
      h("span", { class: "mosaic", style: `grid-template-columns: repeat(${fit.cols}, 1fr)` },
        pics.map((id, i) => h("span", { class: "pic", style: i === pics.length - 1 && fit.span > 1 ? `grid-column: span ${fit.span}` : null }, h("img", { src: withKey(`/thumb/${id}`), alt: "", loading: "lazy" }),
          more > 0 && i === pics.length - 1 ? h("span", { class: "more" }, `+${more + 1}`) : null))),
      h("span", { class: "n" }, String(n)), h("span", { class: "c" }, String(d.n))));
  }
  const md = isoDay(new Date()).slice(5);
  box.replaceChildren(head, grid, h("div", { class: "full-foot" },
    h("button", { type: "button", class: "pill", onclick: () => { closeFullCal(); pickDates({ md }); } }, "This day in other years"),
    h("button", { type: "button", class: "pill primary", onclick: () => { closeFullCal(); pickDates({ from: ym, to: ym }); } }, "Whole month")));
  strip.querySelector('[aria-pressed="true"]')?.scrollIntoView({ inline: "center", block: "nearest" });
}

async function fullCalDay(box, gen) {
  const day = full.day;
  const p = datesFilters();
  p.set("from", day); p.set("to", day); p.set("limit", "1000");
  const [r, list] = await Promise.all([fullDays(day.slice(0, 7)), api(`/api/media?${p}`)]);
  if (gen !== full.gen) return;
  const items = [...list.items].sort((a, b) => (a.taken || "").localeCompare(b.taken || ""));
  const withPics = Object.keys(r.days || {}).sort();
  const at = withPics.indexOf(day);
  const prev = withPics[at - 1], next = withPics[at + 1];
  const goDay = (d) => d && (() => { full.day = d; renderFullCal(); });
  const short = (d) => dayLabel(d, { day: "numeric", month: "short" });
  const videos = items.filter((it) => it.kind === "video").length;
  const head = h("div", { class: "full-head" },
    h("div", { class: "full-row" },
      h("button", { type: "button", class: "icon-btn", "aria-label": `Back to ${monthLabel(day.slice(0, 7))}`, onclick: () => { full.tab = "month"; renderFullCal(); } }, svgIcon(FS_ICONS.left)),
      h("div", { class: "full-title left" }, h("strong", {}, dayLabel(day, { weekday: "short", day: "numeric", month: "long", year: "numeric" })),
        h("span", { class: "sub" }, fullCount(items.length, videos))),
      h("button", { type: "button", class: "icon-btn", "aria-label": "Close", onclick: closeFullCal }, svgIcon(FS_ICONS.close))),
    h("nav", { class: "full-strip", "aria-label": "Days with pictures" }, withPics.map((d) => h("button", {
      type: "button", class: d === day ? "on" : "", "aria-current": d === day ? "date" : null, "aria-label": short(d), onclick: goDay(d) },
      h("img", { src: withKey(`/thumb/${r.days[d].cover}`), alt: "", loading: "lazy" }), h("span", { class: "n" }, String(+d.slice(8)))))));
  const main = h("div", { class: "full-day" });
  let hour = null, tiles = null;
  for (const it of items) {
    const hh = (it.taken || "").slice(11, 13) || "00";
    if (hh !== hour) {
      hour = hh;
      tiles = h("div", { class: "tiles" });
      const n = items.filter((x) => ((x.taken || "").slice(11, 13) || "00") === hh).length;
      main.append(h("section", {}, h("h2", {}, `${hh}:00 `, h("span", { class: "sub" }, `· ${plural(n, "item")}`)), tiles));
    }
    tiles.append(h("button", { type: "button", class: "pic", "aria-label": it.kind === "video" ? "Video" : "Photo", onclick: () => fullOpen(day, it.id) },
      it.thumb ? h("img", { src: withKey(`/thumb/${it.id}`), alt: "", loading: "lazy" }) : null,
      it.kind === "video" ? h("span", { class: "badge" }, "▶ " + fmtDuration(it.duration)) : null));
  }
  if (!items.length) main.append(h("p", { class: "sub" }, "Nothing on this day."));
  box.replaceChildren(head, main, h("div", { class: "full-foot" },
    h("button", { type: "button", class: "pill", disabled: !prev, onclick: goDay(prev) }, `‹ ${prev ? short(prev) : ""}`),
    h("button", { type: "button", class: "pill primary grow", onclick: () => { closeFullCal(); pickDates({ from: day, to: day }); } }, "Show in library"),
    h("button", { type: "button", class: "pill", disabled: !next, onclick: goDay(next) }, `${next ? short(next) : ""} ›`)));
  box.querySelector(".full-strip .on")?.scrollIntoView({ inline: "center", block: "nearest" });
}

// The viewer opens over the fullscreen calendar, with the library behind showing that day.
async function fullOpen(day, id) {
  state.dates = { from: day, to: day };
  show("library");
  reload();
  for (let i = 0; i < 200; i++) {
    const at = state.items.findIndex((x) => x.id === id);
    if (at >= 0) { openViewer(at); return; }
    if (state.done && !state.loading) return;
    if (!state.loading) loadMore();
    await new Promise((r) => setTimeout(r, 50));
  }
}

$("date-btn").addEventListener("click", openCalendar);
$("cal").addEventListener("click", (e) => { if (e.target === $("cal")) closeCalendar(); });

addEventListener("scroll", () => {
  if (state.view === "library" && $("more").getBoundingClientRect().top < innerHeight + 800) loadMore();
}, { passive: true });

$("search-form").addEventListener("submit", (e) => {
  e.preventDefault();
  state.q = $("q").value.trim();
  $("q").blur();
  show("library");
  reload();
});
$("q").addEventListener("search", () => {      // the clear (×) button of the search field
  if (state.view !== "library") return;
  if (!$("q").value && state.q) { state.q = ""; reload(); }
});
$("q").addEventListener("input", () => { if (state.view !== "library") show(state.view, true); });
for (const b of document.querySelectorAll("#kind button")) {
  b.addEventListener("click", () => {
    state.kind = b.dataset.kind;
    for (const o of document.querySelectorAll("#kind button")) o.setAttribute("aria-pressed", String(o === b));
    show("library");
    reload();
  });
}

// -- asking a question (answered by the model on the PC) ---------------------------------------------
function clearAnswer() {
  $("answer").hidden = true;
  $("answer").innerHTML = "";
}

async function askQuestion() {
  const question = $("q").value.trim();
  if (!question) { toast("Type a question first, then tap Ask."); return; }
  $("q").blur();
  show("library");
  state.gen++;
  const gen = state.gen;
  Object.assign(state, { q: "", items: [], total: 0, offset: 0, done: true, loading: false, lastMonth: null });
  $("grid").innerHTML = "";
  $("count").textContent = "";
  $("more").textContent = "";
  const box = $("answer");
  box.hidden = false;
  box.innerHTML = "";
  const wait = h("p", { class: "sub" }, "Thinking on your PC…");
  box.append(h("strong", {}, question), wait);
  const started = Date.now();
  const tick = setInterval(() => { wait.textContent = tr(`Thinking on your PC… ${Math.round((Date.now() - started) / 1000)} s`); }, 1000);
  let r;
  try {
    r = await api("/api/ask", { method: "POST", body: { question } });
  } catch (e) {
    clearInterval(tick);
    if (gen === state.gen) wait.replaceWith(h("p", { class: "warn" }, e.message));
    return;
  } finally {
    clearInterval(tick);
  }
  if (gen !== state.gen) return;
  const text = h("p", { class: "answer-text" });
  for (const part of r.answer.split(/(\[\d+\])/)) {
    const m = /^\[(\d+)\]$/.exec(part);
    if (m && +m[1] <= r.items.length) text.append(h("button", { type: "button", class: "ref", onclick: () => openViewer(+m[1] - 1) }, m[1]));
    else text.append(part);
  }
  box.innerHTML = "";
  box.append(h("strong", {}, question), text,
    h("p", { class: "sub" }, `Answered on your PC in ${Math.round(r.took_s)} s. It can be wrong: check the photos and videos below.`));
  state.mode = "ranked";
  state.items = r.items;
  state.total = r.items.length;
  renderTiles(r.items, 0);
  document.querySelectorAll("#grid .tile").forEach((t, i) => { if (i < 9) t.append(h("span", { class: "badge num" }, String(i + 1))); });
}
$("ask-btn").addEventListener("click", askQuestion);

// -- people and places ----------------------------------------------------------------------------
// On People and Places the search box finds a name in the list; the library search is kept for later.
const lists = { people: null, places: null, travel: null, events: null };
const nameFilter = () => $("q").value.trim().toLocaleLowerCase();
const matches = (...names) => { const f = nameFilter(); return !f || names.some((n) => n && n.toLocaleLowerCase().includes(f)); };
const noneFound = (v) => v.append(h("div", { class: "empty" }, h("strong", {}, `Nothing called “${nm($("q").value.trim())}”`),
  h("button", { type: "button", class: "btn", onclick: () => { $("q").value = ""; show(state.view, true); } }, "Show all")));

async function renderPeople(cached = false) {
  const v = $("view-people");
  let r = cached && lists.people;
  if (!r) {
    v.innerHTML = "";
    try { r = lists.people = await api("/api/people"); } catch (e) { v.append(h("p", { class: "empty" }, e.message)); return; }
  }
  v.innerHTML = "";
  if (nameFilter() && !r.people.some((p) => p.name && matches(p.name))) { noneFound(v); return; }
  const named = r.people.filter((p) => p.name && matches(p.name));
  if (!r.people.length) {
    v.append(h("div", { class: "empty" }, h("strong", {}, "No people yet"),
      "Turn on People in ImageSorter on your PC; faces are found while it indexes."));
    return;
  }
  const grid = (list) => h("div", { class: "people" }, list.map((p) => h("button", { type: "button", class: "person",
    onclick: () => { state.person = { id: p.id, name: nm(p.name) || "Someone" }; state.place = state.country = state.area = state.album = null; show("library"); reload(); } },
    p.cover ? h("img", { src: withKey(`/face/${p.cover}`), alt: "", loading: "lazy" }) : h("span", { class: "noface" }),
    h("span", {}, nm(p.name) || "Not named"), h("small", {}, plural(p.items, "item")))));
  if (named.length) { v.append(h("h2", {}, "People"), grid(named)); }
  const others = nameFilter() ? [] : r.people.filter((p) => !p.name);
  if (others.length) {
    v.append(h("h2", {}, "Not named yet"), grid(others.slice(0, 60)));
    v.append(h("p", { class: "sub", style: "margin: 4px 16px" }, "Names are given in ImageSorter on your PC."));
  }
}

async function renderPlaces(cached = false) {
  const v = $("places-list");
  let r = cached && lists.places;
  if (!r) {
    v.innerHTML = "";
    try { r = lists.places = await api("/api/places"); } catch (e) { v.append(h("p", { class: "empty" }, e.message)); return; }
  }
  v.innerHTML = "";
  if (!r.countries.length) {
    $("map-box").hidden = true;
    v.append(h("div", { class: "empty" }, h("strong", {}, "No places yet"),
      "Places come from the location your phone or camera saved in each photo."));
    return;
  }
  const noMap = !!nameFilter() || !r.points.length, globe = placesMode() === "globe";
  $("places-switch").hidden = noMap;
  for (const b of $("places-switch").querySelectorAll("button")) b.setAttribute("aria-pressed", String(b.dataset.mode === placesMode()));
  $("map-box").hidden = noMap || globe;
  $("globe-box").hidden = $("pins-list").hidden = noMap || !globe;
  if (!$("map-box").hidden) showMap(r);
  if (!$("globe-box").hidden) showGlobe(r);
  const list = h("div", { class: "list" });
  for (const c of r.countries) {
    const towns = c.towns.filter((t) => matches(t.name, t.region, c.name));
    const hit = matches(c.name);
    if (!hit && !towns.length) continue;
    list.append(h("button", { type: "button", class: "row country",
      onclick: () => { state.country = { cc: c.cc, name: nm(c.name) }; state.place = state.person = state.area = state.album = null; show("library"); reload(); } },
      h("span", { class: "grow" }, nm(c.name)), h("span", { class: "n" }, c.count.toLocaleString(UI.locale))));
    for (const t of (nameFilter() ? towns : c.towns.slice(0, 12))) {
      list.append(h("button", { type: "button", class: "row town",
        onclick: () => { state.place = { id: t.id, name: nm(t.name) }; state.country = state.person = state.area = state.album = null; show("library"); reload(); } },
        h("span", { class: "grow" }, nm(t.name), t.region ? h("small", {}, " · " + nm(t.region)) : null),
        h("span", { class: "n" }, t.count.toLocaleString(UI.locale))));
    }
  }
  if (!list.children.length) { noneFound(v); return; }
  v.append(h("h2", {}, nameFilter() ? `Places for “${nm($("q").value.trim())}”` : plural(r.with_gps, "item") + tr(" with a place")), list);
}

// -- the globe (globe.js): your photos as points, and pins for places you want to go ---------------------
let GLOBE = null;
const placesMode = () => (localStorage.getItem("places-view") === "map" ? "map" : "globe");
$("places-switch").addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (b) { localStorage.setItem("places-view", b.dataset.mode); renderPlaces(true); }
});

function showPins(pins) {
  const box = $("pins-list"), can = !!(state.me && state.me.edit);
  const up = () => $("globe-box").scrollIntoView({ block: "nearest", behavior: "smooth" });
  box.replaceChildren(
    h("h2", {}, h("span", {}, "Places to visit"),
      can ? h("button", { type: "button", class: "link", onclick: () => { GLOBE.startPin(); up(); } }, "Pin a place") : null),
    pins.length ? h("div", { class: "list" }, pins.map((p) => h("button", { type: "button", class: "row pin", onclick: () => { GLOBE.showPin(p.id); up(); } },
      h("span", { class: "grow" }, document.createTextNode(p.name), h("small", {}, document.createTextNode(" · " + ((p.note || "").split("\n")[0] || [p.city, p.country].filter(Boolean).join(", "))))))))
      : h("p", { class: "sub pins-none" }, can ? "No pins yet. Pin a place you want to go." : "No pins yet."));
}

function showGlobe(r) {
  const towns = r.countries.flatMap((c) => c.towns.map((t) => ({ ...t, country: c.name })));
  if (!GLOBE) {
    const send = (method, path, body) => api(path, { method, body });
    GLOBE = Globe.create($("globe-box"), {
      world: "/ui/world.json", labels: "/ui/labels.json", terrain: "/ui/terrain.jpg", terrainSmall: "/ui/terrain-small.jpg", tiles: r.map,
      thumb: (id) => withKey(`/thumb/${id}`), canEdit: !!(state.me && state.me.edit),
      api: {
        find: async (q) => (await api(`/api/places/find?where=1&q=${encodeURIComponent(q)}`)).places.filter((p) => p.lat != null),
        near: (lat, lon) => api(`/api/places/near?lat=${lat}&lon=${lon}`),
        addPin: (pin) => send("POST", "/api/pins", pin),
        changePin: (id, change) => send("POST", `/api/pins/${id}`, change),
        removePin: (id) => send("DELETE", `/api/pins/${id}`),
      },
      onOpen: (a) => {
        state.area = { box: a.box, name: a.title };
        state.person = state.place = state.country = state.album = null;
        show("library");
        reload();
      },
      onPins: showPins,
    });
    showPins([]);
    api("/api/pins").then((p) => { GLOBE.setPins(p.pins); showPins(p.pins); }).catch(() => {});
  }
  GLOBE.setData({ points: r.points, towns });
}

// -- the map: Natural Earth outlines (ui/world.json, no map service) with your photos in groups ------------
let WORLD = null;
const MAP = { points: [], towns: [], scale: 1, ox: 0, oy: 0, clusters: [], images: new Map(), fitted: false, ptrs: new Map() };

function project(lon, lat) {
  const s = Math.sin(Math.max(-85, Math.min(85, lat)) * Math.PI / 180);
  return [(lon + 180) / 360 * 256, (0.5 - Math.log((1 + s) / (1 - s)) / (4 * Math.PI)) * 256];
}

async function loadWorld() {
  if (WORLD) return WORLD;
  const raw = await (await fetch("/ui/world.json")).json();
  const decode = (lines) => lines.map((enc) => {
    const out = new Float32Array(enc.length);
    let lon = 0, lat = 0;
    for (let i = 0; i < enc.length; i += 2) {
      if (i === 0) { lon = enc[0]; lat = enc[1]; } else { lon += enc[i]; lat += enc[i + 1]; }
      const [x, y] = project(lon / 100, lat / 100);
      out[i] = x; out[i + 1] = y;
    }
    return out;
  });
  WORLD = { land: decode(raw.land), borders: decode(raw.borders) };
  return WORLD;
}

async function showMap(r) {
  const same = MAP.points.length === r.points.length && MAP.points[0] && MAP.points[0][2] === r.points[0][2];
  MAP.points = r.points.map((p) => { const [x, y] = project(p[1], p[0]); return Object.assign([...p], { x, y }); });
  MAP.towns = r.countries.flatMap((c) => c.towns.map((t) => ({ ...t, country: c.name })));
  try { await loadWorld(); } catch { $("map-box").hidden = true; return; }
  if (!same || !MAP.fitted) { fitMap(); MAP.fitted = true; }
  drawMap();
}

function fitMap() {
  const c = $("map");
  const W = c.clientWidth || 360, H = c.clientHeight || 300;
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const p of MAP.points) { x0 = Math.min(x0, p.x); y0 = Math.min(y0, p.y); x1 = Math.max(x1, p.x); y1 = Math.max(y1, p.y); }
  const span = Math.max(x1 - x0, (y1 - y0) * W / H, 0.05);
  MAP.scale = Math.max(Math.min(W / span * 0.75, 2 ** 15), Math.min(W, H) / 256);
  MAP.ox = W / 2 - (x0 + x1) / 2 * MAP.scale;
  MAP.oy = H / 2 - (y0 + y1) / 2 * MAP.scale;
}

function zoomMap(f, cx, cy) {
  const c = $("map");
  const W = c.clientWidth, H = c.clientHeight;
  cx = cx ?? W / 2; cy = cy ?? H / 2;
  const ns = Math.min(Math.max(MAP.scale * f, Math.min(W, H) / 256), 2 ** 16);
  MAP.ox = cx - (cx - MAP.ox) * ns / MAP.scale;
  MAP.oy = cy - (cy - MAP.oy) * ns / MAP.scale;
  MAP.scale = ns;
  drawMap();
}

function roundRect(g, x, y, w, hh, r) {
  g.beginPath();
  g.moveTo(x + r, y);
  g.arcTo(x + w, y, x + w, y + hh, r);
  g.arcTo(x + w, y + hh, x, y + hh, r);
  g.arcTo(x, y + hh, x, y, r);
  g.arcTo(x, y, x + w, y, r);
  g.closePath();
}

function mapImage(id) {
  let img = MAP.images.get(id);
  if (!img) {
    img = new Image();
    img.onload = () => requestAnimationFrame(drawMap);
    img.src = withKey(`/thumb/${id}`);
    MAP.images.set(id, img);
  }
  return img;
}

function drawMap() {
  const c = $("map");
  if (!WORLD || $("map-box").hidden) return;
  const dpr = window.devicePixelRatio || 1;
  const W = c.clientWidth, H = c.clientHeight;
  if (!W || !H) return;
  if (c.width !== Math.round(W * dpr) || c.height !== Math.round(H * dpr)) { c.width = Math.round(W * dpr); c.height = Math.round(H * dpr); }
  const css = getComputedStyle(document.documentElement);
  const col = (n) => css.getPropertyValue(n).trim();
  const g = c.getContext("2d");
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.fillStyle = col("--map-sea");
  g.fillRect(0, 0, W, H);
  const { scale, ox, oy } = MAP;
  const copies = [];
  for (let k = -1; k <= 1; k++) { const off = k * 256 * scale; if (ox + off < W && ox + off + 256 * scale > 0) copies.push(off); }
  const path = (lines, close) => {
    g.beginPath();
    for (const off of copies) {
      for (const L of lines) {
        g.moveTo(L[0] * scale + ox + off, L[1] * scale + oy);
        for (let i = 2; i < L.length; i += 2) g.lineTo(L[i] * scale + ox + off, L[i + 1] * scale + oy);
        if (close) g.closePath();
      }
    }
  };
  path(WORLD.land, true);
  g.fillStyle = col("--map-land"); g.fill("evenodd");
  g.strokeStyle = col("--map-coast"); g.lineWidth = 1; g.stroke();
  path(WORLD.borders, false);
  g.strokeStyle = col("--map-border"); g.setLineDash([3, 3]); g.stroke(); g.setLineDash([]);
  const cell = 56;
  const groups = new Map();
  for (const p of MAP.points) {
    const sx = p.x * scale + ox, sy = p.y * scale + oy;
    if (sx < -cell || sy < -cell || sx > W + cell || sy > H + cell) continue;
    const key = Math.floor(sx / cell) + ":" + Math.floor(sy / cell);
    let gr = groups.get(key);
    if (!gr) { gr = { count: 0, x: 0, y: 0, id: p[2], s: 90, n: -90, w: 180, e: -180 }; groups.set(key, gr); }
    const n = p[5] || 1;                    // one point can be several photos at one spot (places.points)
    gr.count += n; gr.x += sx * n; gr.y += sy * n;
    gr.s = Math.min(gr.s, p[0]); gr.n = Math.max(gr.n, p[0]); gr.w = Math.min(gr.w, p[1]); gr.e = Math.max(gr.e, p[1]);
  }
  MAP.clusters = [...groups.values()].map((gr) => ({ ...gr, sx: gr.x / gr.count, sy: gr.y / gr.count,
    size: gr.count > 1 ? Math.min(50, 36 + Math.log2(gr.count) * 3) : 36 }));
  MAP.clusters.sort((a, b) => a.count - b.count);
  for (const cl of MAP.clusters) {
    const sz = cl.size, x = cl.sx - sz / 2, y = cl.sy - sz / 2;
    g.fillStyle = "#F3F4F7";
    roundRect(g, x - 2, y - 2, sz + 4, sz + 4, 8); g.fill();
    const img = mapImage(cl.id);
    g.save();
    roundRect(g, x, y, sz, sz, 6); g.clip();
    if (img.complete && img.naturalWidth) {
      const k = Math.max(sz / img.naturalWidth, sz / img.naturalHeight);
      g.drawImage(img, cl.sx - img.naturalWidth * k / 2, cl.sy - img.naturalHeight * k / 2, img.naturalWidth * k, img.naturalHeight * k);
    } else { g.fillStyle = "#2A2F39"; g.fillRect(x, y, sz, sz); }
    g.restore();
    if (cl.count > 1) {
      const label = cl.count > 999 ? `${Math.round(cl.count / 100) / 10}k` : String(cl.count);
      g.font = "600 12px system-ui, sans-serif";
      const tw = g.measureText(label).width + 12;
      g.fillStyle = col("--accent");
      roundRect(g, x + sz - tw + 6, y - 8, tw, 20, 10); g.fill();
      g.fillStyle = col("--on-accent");
      g.textBaseline = "middle";
      g.fillText(label, x + sz - tw + 12, y + 2);
    }
  }
}

function tapMap(x, y) {
  const c = MAP.clusters.find((k) => Math.abs(k.sx - x) <= k.size / 2 + 6 && Math.abs(k.sy - y) <= k.size / 2 + 6);
  if (!c) return;
  const pad = 0.002;
  const box = [c.s - pad, c.w - pad, c.n + pad, c.e + pad].map((n) => n.toFixed(5)).join(",");
  const mid = [(c.s + c.n) / 2, (c.w + c.e) / 2];
  let best = null, bd = Infinity;
  for (const t of MAP.towns) {
    const d = (t.lat - mid[0]) ** 2 + ((t.lon - mid[1]) * Math.cos(mid[0] * Math.PI / 180)) ** 2;
    if (d < bd) { bd = d; best = t; }
  }
  state.area = { box, name: best ? `Around ${nm(best.name)}` : "This area" };
  state.person = state.place = state.country = state.album = null;
  show("library");
  reload();
}

(function bindMap() {
  const c = $("map");
  let pinch = null, drag = null, moved = false;
  const pos = (e) => { const r = c.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
  c.addEventListener("pointerdown", (e) => {
    c.setPointerCapture(e.pointerId);
    MAP.ptrs.set(e.pointerId, pos(e));
    if (MAP.ptrs.size === 1) { drag = { p: pos(e), ox: MAP.ox, oy: MAP.oy }; moved = false; }
    if (MAP.ptrs.size === 2) {
      const [a, b] = [...MAP.ptrs.values()];
      pinch = { d: Math.hypot(a[0] - b[0], a[1] - b[1]), scale: MAP.scale };
      drag = null; moved = true;
    }
  });
  c.addEventListener("pointermove", (e) => {
    if (!MAP.ptrs.has(e.pointerId)) return;
    MAP.ptrs.set(e.pointerId, pos(e));
    if (pinch && MAP.ptrs.size === 2) {
      const [a, b] = [...MAP.ptrs.values()];
      const d = Math.hypot(a[0] - b[0], a[1] - b[1]);
      zoomMap(pinch.scale * d / pinch.d / MAP.scale, (a[0] + b[0]) / 2, (a[1] + b[1]) / 2);
    } else if (drag) {
      const [x, y] = pos(e);
      if (Math.abs(x - drag.p[0]) + Math.abs(y - drag.p[1]) > 6) moved = true;
      MAP.ox = drag.ox + x - drag.p[0]; MAP.oy = drag.oy + y - drag.p[1];
      drawMap();
    }
  });
  const up = (e) => {
    MAP.ptrs.delete(e.pointerId);
    if (MAP.ptrs.size < 2) pinch = null;
    if (!MAP.ptrs.size) {
      if (drag && !moved && e.type === "pointerup") tapMap(...pos(e));
      drag = null;
    }
  };
  c.addEventListener("pointerup", up);
  c.addEventListener("pointercancel", up);
  c.addEventListener("dblclick", (e) => zoomMap(2, ...pos(e)));
  $("map-in").addEventListener("click", () => zoomMap(2));
  $("map-out").addEventListener("click", () => zoomMap(0.5));
  $("map-all").addEventListener("click", () => { fitMap(); drawMap(); });
  new ResizeObserver(() => drawMap()).observe($("map-box"));
})();

async function renderAlbums(cached = false) {
  const v = $("view-albums");
  if (ev.part === "events") { renderEvents(cached); return; }
  if (ev.part === "folders") { renderSortHistory(v); return; }
  let r = cached && lists.albums;
  if (!r) {
    v.replaceChildren(albumSwitch());
    try { r = lists.albums = await api("/api/albums"); } catch (e) { v.append(h("p", { class: "empty" }, e.message)); return; }
  }
  if (state.view !== "albums" || ev.part !== "albums") return;
  v.replaceChildren(albumSwitch());
  const pick = (album) => { state.album = album; state.person = state.place = state.country = state.area = null; show("library"); reload(); };
  const list = h("div", { class: "list" });
  if (matches("Favourites")) {
    list.append(h("button", { type: "button", class: "row country", onclick: () => pick({ fav: true, name: "Favourites" }) },
      h("span", { class: "grow" }, "★ Favourites"), h("span", { class: "n" }, r.favorites.toLocaleString(UI.locale))));
  }
  for (const a of r.albums.filter((x) => matches(x.name))) {
    list.append(h("button", { type: "button", class: "row town", onclick: () => pick({ id: a.id, name: nm(a.name) }) },
      h("span", { class: "grow" }, nm(a.name)), h("span", { class: "n" }, a.count.toLocaleString(UI.locale))));
  }
  if (!list.children.length) { noneFound(v); return; }
  v.append(list,
    h("p", { class: "sub", style: "margin: 8px 16px" }, state.me && state.me.edit
      ? "Star a photo or add it to an album with the buttons at the top of a photo. Albums are renamed and deleted on your PC."
      : "Albums and favourites are made in ImageSorter on your PC."));
}


// -- Events (events.py): in Albums, the library sorted into trips, days out, celebrations and times at home ---
// Three pages: the events by year, one event (its best shots, then its photos by moment) and one burst.
const ev = { part: "events", page: "list", event: null, kind: "", bestOnly: false, burst: null, sel: null, gen: 0 };
const EVENT_KINDS = [["", "All"], ["trip", "Trips"], ["out", "Days out"], ["party", "Celebrations"], ["home", "At home"]];
const KIND_LABEL = { trip: "Trip", out: "Day out", party: "Celebration", home: "At home" };
const OCCASION = { birthday: "Birthday", christmas: "Christmas", wedding: "Wedding", new_year: "New Year's Eve",
  halloween: "Halloween", party: "Party" };
const STAR = '<path d="M12 3.5l2.6 5.3 5.9.9-4.2 4.1 1 5.8-5.3-2.8-5.3 2.8 1-5.8-4.2-4.1 5.9-.9z"/>';
const BURST = '<rect x="7" y="7" width="13" height="13" rx="2"/><path d="M4 16V6a2 2 0 0 1 2-2h10"/>';

function albumSwitch() {
  const b = (part, label, short) => h("button", { type: "button", "aria-pressed": String(ev.part === part),
    "data-full": short ? tr(label) : null, "data-short": short ? tr(short) : null,   // "My albums", or "Albums" where it would wrap (fitText)
    onclick: () => { if (ev.part !== part) { ev.part = part; renderAlbums(true); } } }, label);
  return h("div", { class: "segmented album-switch", role: "group", "aria-label": "Albums" }, b("events", "Events"), b("albums", "My albums", "Albums"),
    b("folders", "Folders"));
}

const joinNames = (names) => { try { return new Intl.ListFormat(UI.locale, { type: "conjunction" }).format(names); } catch { return names.join(", "); } };

// The event's name in the language in use; names people gave stay as they are.
function eventTitle(e) {
  if (e.named) return nm(e.title);
  if (e.kind === "trip" || (e.trip && !e.occasion)) return tripTitle(e);
  const who = e.people && e.people.length ? joinNames(e.people.map(nm)) : "";
  if (e.occasion) {
    const what = OCCASION[e.occasion] || "Celebration";
    return who ? `${what} with ${who}` : what;      // "Birthday with {0}" and so on are each in the dictionaries
  }
  if (e.kind === "out") return e.town ? nm(e.town) : "Day out";
  return who ? `At home with ${who}` : "At home";
}

// "Saturday 14 September 2024 · afternoon", or the days of a longer event.
function eventWhen(e) {
  if (e.days > 1) return `${tripDates({ start: e.start.slice(0, 10), end: e.end.slice(0, 10) })} · ${plural(e.days, "day")}`;
  const d = dayOf(e.start), h0 = +e.start.slice(11, 13), h1 = +e.end.slice(11, 13);
  const part = h1 - h0 >= 8 ? "all day" : h0 < 12 ? "morning" : h0 < 17 ? "afternoon" : "evening";
  return `${d.toLocaleDateString(UI.locale, { weekday: "long", day: "numeric", month: "long", year: "numeric" })} · ${tr(part)}`;
}

function eventWhere(e) {
  if (e.kind === "home" || (e.kind === "party" && (e.km === null || e.km <= 3))) return tr("At home");
  return [e.town, e.country].filter(Boolean).map(nm).filter((x, i, a) => a.indexOf(x) === i).join(", ");
}

function eventsPage(page, extra = {}) {
  history.pushState({ events: page }, "");
  Object.assign(ev, { page }, extra);
  renderEvents(true);
  scrollTo(0, 0);
}
const eventsBack = () => (history.state && history.state.events ? history.back() : eventsPage("list"));
addEventListener("popstate", () => {
  const page = history.state && history.state.events;
  if (ev.page === "burst" && page === "event") { ev.page = "event"; ev.burst = null; if (state.view === "albums") renderEvents(true); return; }
  if (ev.page !== "list" && !page) {
    Object.assign(ev, { page: "list", event: null, burst: null });
    if (state.view === "albums") renderEvents(true);
  }
});

async function renderEvents(cached = false) {
  const v = $("view-albums");
  let r = cached && lists.events;
  if (!r) {
    v.replaceChildren(albumSwitch(), h("p", { class: "sub events-loading" }, "Loading…"));
    try { r = lists.events = await api("/api/events"); } catch (e) { v.replaceChildren(albumSwitch(), h("p", { class: "empty" }, e.message)); return; }
  }
  if (state.view !== "albums" || ev.part !== "events") return;
  if (ev.page === "event" && ev.event) renderEvent(v, ev.event);
  else if (ev.page === "burst" && ev.burst) renderBurst(v);
  else renderEventList(v, r);
}

function renderEventList(v, r) {
  v.replaceChildren(albumSwitch(), h("div", { class: "travel-head" }, h("div", { class: "grow" }, h("h1", {}, "Events"),
    h("p", { class: "sub" }, "ImageSorter groups your photos into events by when and where they were taken. New photos join by themselves."))));
  if (r.scored < r.photos) {
    v.append(h("p", { class: "sub events-note" }, `Best shots are still being worked out: ${r.scored.toLocaleString(UI.locale)} of ${plural(r.photos, "photo")} so far.`));
  }
  if (!r.events.length) {
    v.append(h("div", { class: "empty" }, h("strong", {}, "No events yet"),
      "Events show up once photos have dates. A trip needs places; an afternoon at home needs about a dozen photos."));
    return;
  }
  const kinds = EVENT_KINDS.filter(([k]) => !k || r.counts[k]);
  if (kinds.length > 2 && !nameFilter()) {
    v.append(h("div", { class: "event-chips" }, kinds.map(([k, label]) => h("button", { type: "button", class: "chip",
      "aria-pressed": String(ev.kind === k), onclick: () => { ev.kind = k; renderEvents(true); } }, label))));
  }
  const shown = r.events.filter((e) => (!ev.kind || e.kind === ev.kind || nameFilter()) &&
    matches(eventTitle(e), e.town || "", e.country || "", ...(e.people || [])));
  if (!shown.length) { noneFound(v); return; }
  const years = new Map();
  for (const e of shown) {
    const y = e.start.slice(0, 4);
    if (!years.has(y)) years.set(y, []);
    years.get(y).push(e);
  }
  for (const [y, list] of years) {
    v.append(h("div", { class: "travel-year" }, h("strong", {}, y), h("span", { class: "sub" }, plural(list.length, "event"))),
      h("div", { class: "trip-grid" }, list.map(eventCard)));
  }
}

function eventCard(e) {
  return h("button", { type: "button", class: "trip-card event-card", onclick: () => openEvent(e) },
    h("span", { class: "trip-cover n1 event-cover" },
      h("img", { src: withKey(`/thumb/${e.cover}`), alt: "", loading: "lazy", onerror: (x) => { x.target.style.visibility = "hidden"; } }),
      h("span", { class: "ev-kind" }, e.occasion ? OCCASION[e.occasion] : KIND_LABEL[e.kind]),
      e.best ? h("span", { class: "ev-best" }, svgIcon(STAR), plural(e.best, "best shot")) : null),
    h("strong", {}, eventTitle(e)),
    h("span", { class: "trip-when" }, eventWhen(e)),
    h("span", { class: "trip-n" }, [eventWhere(e), tripCounts(e.photos, e.videos)].filter(Boolean).join(" · ")));
}

async function openEvent(e) {
  eventsPage("event", { event: { ...e, detail: null } });
}

async function renderEvent(v, e) {
  const gen = ++ev.gen;
  const canEdit = !!(state.me && state.me.edit);
  const who = e.people && e.people.length ? tr(`with ${joinNames(e.people.map(nm))}`) : "";
  const head = h("div", { class: "trip-head" },
    h("button", { type: "button", class: "travel-back", onclick: eventsBack }, svgIcon('<path d="M15 5l-7 7 7 7"/>'), "Events"),
    h("div", { class: "event-title" }, h("h1", {}, eventTitle(e)),
      canEdit ? h("button", { type: "button", class: "icon-btn", "aria-label": "Rename", onclick: () => renameEvent(e) },
        svgIcon('<path d="M4 20h4L19 9l-4-4L4 16v4z"/>')) : null),
    h("p", {}, eventWhen(e)),
    h("p", { class: "sub" }, [eventWhere(e), tripCounts(e.photos, e.videos), who].filter(Boolean).join(" · ")),
    h("div", { class: "trip-actions" },
      canEdit ? h("button", { type: "button", class: "btn primary", onclick: () => keepEvent(e) },
        svgIcon('<rect x="4" y="6" width="16" height="14" rx="2.5"/><path d="M7 3.5h10M12 10v6M9 13h6"/>'),
        e.album ? "Update the album" : "Keep as album") : null,
      h("button", { type: "button", class: "btn", "aria-pressed": String(ev.bestOnly),
        onclick: () => { ev.bestOnly = !ev.bestOnly; renderEvent(v, e); } },
      ev.bestOnly ? `Show all ${(e.photos + e.videos).toLocaleString(UI.locale)}` : "Best shots only")));
  const body = h("div", { class: "trip-days" });
  v.replaceChildren(albumSwitch(), head, body);
  let d = e.detail;
  if (!d) {
    body.append(h("p", { class: "sub" }, "Loading…"));
    try { d = e.detail = await api(`/api/events/${e.id}`); } catch (err) { body.replaceChildren(h("p", { class: "warn" }, err.message)); return; }
    if (gen !== ev.gen || state.view !== "albums" || ev.page !== "event") return;
  }
  body.replaceChildren();
  const all = d.moments.flatMap((m) => m.items);
  if (d.best_items.length) {
    body.append(h("div", { class: "trip-day-head event-best-head" }, h("strong", {}, "Best shots"),
      h("span", { class: "sub" }, `${d.best_items.length.toLocaleString(UI.locale)} of ${(e.photos + e.videos).toLocaleString(UI.locale)}, one per moment`)),
    h("div", { class: "best-grid" }, d.best_items.map((it, i) => h("button", { type: "button", class: "tile" + (i === 0 ? " wide" : ""),
      "aria-label": "Photo", onclick: () => openFromEvent(e, d.best_items, it.id) },
    h("img", { src: withKey(i === 0 ? `/preview/${it.id}` : `/thumb/${it.id}`), alt: "", loading: "lazy", decoding: "async" }),
    it.score !== null ? h("span", { class: "badge score" }, svgIcon(STAR), String(it.score)) : null))));
  }
  if (ev.bestOnly) return;
  for (const m of d.moments) {
    const t0 = parseLocal(m.start);
    const bursts = m.items.filter((it) => it.burst).length;
    const videos = m.items.filter((it) => it.kind === "video").length;
    const label = e.kind === "trip"
      ? t0.toLocaleDateString(UI.locale, { weekday: "long", day: "numeric", month: "long" })
      : t0.toLocaleTimeString(UI.locale, { hour: "2-digit", minute: "2-digit" });
    body.append(h("section", { class: "trip-day" },
      h("div", { class: "trip-day-head" }, h("strong", {}, label),
        h("span", { class: "sub" }, [m.towns.map(nm).join(", "), tripCounts(m.items.length - videos, videos),
          bursts ? plural(bursts, "burst") : ""].filter(Boolean).join(" · "))),
      h("div", { class: "grid" }, m.items.map((it) => h("button", { type: "button", class: "tile",
        "aria-label": it.burst ? `Burst of ${it.burst} photos` : it.kind === "video" ? "Video" : "Photo",
        onclick: () => (it.burst ? eventsPage("burst", { burst: it, sel: null }) : openFromEvent(e, all, it.id)) },
      it.thumb ? h("img", { src: withKey(`/thumb/${it.id}`), alt: "", loading: "lazy", decoding: "async" }) : null,
      it.burst ? h("span", { class: "badge burst" }, svgIcon(BURST), String(it.burst)) : null,
      it.best ? h("span", { class: "best-dot", title: "Best shot" }, svgIcon(STAR)) : null,
      it.kind === "video" ? h("span", { class: "badge" }, "▶ " + fmtDuration(it.duration)) : null)))));
  }
}

// The viewer goes through these items (the event's photos, or its best shots).
function openFromEvent(e, items, id) {
  clearFilters();
  state.dates = { from: e.start.slice(0, 10), to: e.end.slice(0, 10) };
  state.gen++;
  clearAnswer();
  Object.assign(state, { items: [...items], total: items.length, offset: items.length, done: true, loading: false, lastMonth: null, mode: "timeline" });
  $("grid").innerHTML = "";
  $("more").textContent = "";
  renderScope();
  renderCount({ mode: "timeline", total: items.length });
  renderTiles(state.items, 0);
  const at = state.items.findIndex((x) => x.id === id);
  if (at >= 0) openViewer(at);
}

function renameEvent(e) {
  const sheet = $("pick-sheet");
  $("pick").hidden = false;
  document.body.classList.add("sheet-open");
  const name = h("input", { type: "text", value: e.named ? e.title : plainText(tr(eventTitle(e))), "aria-label": "Name of the event", maxlength: "80", enterkeyhint: "done" });
  const save = async (value) => {
    try { await api(`/api/events/${e.id}`, { method: "POST", body: { name: value } }); } catch (err) { toast(err.message); return; }
    closePick();
    lists.events = null;
    const r = lists.events = await api("/api/events").catch(() => null);
    const again = r && r.events.find((x) => x.id === e.id);
    if (again) { ev.event = { ...again, detail: e.detail }; renderEvents(true); }
  };
  sheet.replaceChildren(
    h("div", { class: "sheet-head" }, h("strong", {}, "Rename the event"),
      h("button", { type: "button", class: "icon-btn", "aria-label": "Close", onclick: closePick }, h("span", { "aria-hidden": "true" }, "×"))),
    h("form", { class: "rename-form", onsubmit: (x) => { x.preventDefault(); if (name.value.trim()) save(name.value.trim()); } },
      name, h("button", { type: "submit", class: "btn primary" }, "Save")),
    ...(e.named ? [h("button", { type: "button", class: "btn", onclick: () => save(null) }, "Back to the name ImageSorter gave it")] : []));
  name.focus();
}

async function keepEvent(e) {
  let r;
  try { r = await api(`/api/events/${e.id}/album`, { method: "POST" }); } catch (err) { toast(err.message); return; }
  lists.albums = null;
  lists.events = null;
  e.album = r.album.id;
  toast(`Kept as the album ${nm(r.album.name)}.`);
  renderEvent($("view-albums"), e);
}

async function renderBurst(v) {
  const gen = ++ev.gen;
  const canEdit = !!(state.me && state.me.edit);
  const back = h("button", { type: "button", class: "travel-back", onclick: eventsBack }, svgIcon('<path d="M15 5l-7 7 7 7"/>'),
    ev.event ? eventTitle(ev.event) : "Events");
  v.replaceChildren(albumSwitch(), back, h("p", { class: "sub" }, "Loading…"));
  let b;
  try { b = await api(`/api/burst/${ev.burst.id}`); } catch (err) { v.replaceChildren(albumSwitch(), back, h("p", { class: "warn" }, err.message)); return; }
  if (gen !== ev.gen || ev.page !== "burst") return;
  const sel = b.items.find((x) => x.id === ev.sel) || b.items.find((x) => x.id === b.best) || b.items[0];
  const t0 = parseLocal(b.items[0].taken);
  const secs = b.seconds !== null ? Math.max(1, Math.round(b.seconds)) : null;
  const isBest = sel.id === b.best;
  v.replaceChildren(albumSwitch(), back,
    h("div", { class: "trip-head" }, h("h1", {}, "Burst"),
      h("p", { class: "sub" }, [secs !== null ? `${plural(b.items.length, "photo")} within ${plural(secs, "second")}` : plural(b.items.length, "photo"),
        t0 ? t0.toLocaleTimeString(UI.locale, { hour: "2-digit", minute: "2-digit" }) : ""].filter(Boolean).join(" · "))),
    h("div", { class: "burst-pick" + (isBest ? " best" : "") },
      h("img", { src: withKey(`/preview/${sel.id}`), alt: "" }),
      h("span", { class: "ev-best" }, isBest ? "Best shot" : sel.score !== null ? `Score ${sel.score}` : "Not scored yet",
        isBest && sel.score !== null ? ` · ${sel.score}` : "")),
    h("p", { class: "burst-why" }, isBest ? (sel.pick === 1 ? "You picked this one." : "The sharpest and best lit of the burst, with eyes open where there are faces.")
      : sel.why || "Good, but the best one scores higher."),
    h("div", { class: "burst-grid" }, b.items.map((it) => h("button", { type: "button", class: "tile",
      "aria-pressed": String(it.id === sel.id), "aria-label": it.score !== null ? `Photo, score ${it.score}` : "Photo",
      onclick: () => { ev.sel = it.id; renderBurst(v); } },
    h("img", { src: withKey(`/thumb/${it.id}`), alt: "", loading: "lazy" }),
    it.score !== null ? h("span", { class: "badge" + (it.id === b.best ? " score" : "") }, String(it.score)) : null))),
    h("div", { class: "trip-actions" },
      canEdit && !isBest ? h("button", { type: "button", class: "btn primary", onclick: () => pickBest(sel.id, v) }, "Use this one as the best") : null,
      h("button", { type: "button", class: "btn", onclick: () => openFromEvent(ev.event, b.items, sel.id) }, "Open in the viewer")),
    h("p", { class: "sub" }, "Nothing is deleted here. In the event, the burst shows as one photo with its count."));
}

async function pickBest(id, v) {
  try { await api(`/api/best/${id}`, { method: "POST", body: { pick: 1 } }); } catch (err) { toast(err.message); return; }
  toast("This is now the best shot of the burst.");
  lists.events = null;
  if (ev.event) ev.event.detail = null;
  renderBurst(v);
}

// In the viewer's Info: why a photo is (or is not) a best shot.
const PART_LABEL = { sharp: "Sharpness", light: "Exposure", eyes: "Eyes open", frontal: "Facing the camera", framing: "No face cut off" };
function qualityInfo(d, id) {
  const q = d.quality;
  if (!q) return null;
  const canEdit = !!(state.me && state.me.edit);
  const rows = Object.entries(q.parts).filter(([, val]) => val !== null).map(([k, val]) =>
    h("div", { class: "q-row" }, h("span", {}, PART_LABEL[k]),
      h("span", { class: "q-bar", role: "img", "aria-label": `${Math.round(val * 100)} %` }, h("span", { style: `width:${Math.round(val * 100)}%` }))));
  return h("div", { class: "q-box" },
    h("div", { class: "q-head" }, h("strong", {}, "Best-shot score"), h("span", { class: "q-score" }, String(q.score))),
    rows,
    h("p", { class: "sub" }, q.faces ? "Worked out on your PC from the photo itself." :
      "Worked out on your PC from the photo itself. Eyes and faces count when People is on."),
    canEdit ? h("button", { type: "button", class: "btn", onclick: async () => {
      const pick = q.hand === -1 ? 0 : -1;
      try { d.quality = (await api(`/api/best/${id}`, { method: "POST", body: { pick } })).quality; } catch (err) { toast(err.message); return; }
      lists.events = null;
      toast(pick === -1 ? "This photo is no longer picked as a best shot." : "This photo can be a best shot again.");
      const box = qualityInfo(d, id);
      document.querySelector(".q-box").replaceWith(box);
    } }, q.hand === -1 ? "Can be a best shot again" : "Not a best shot") : null);
}

// -- Travel: the trips worked out from where and when photos were taken (trips.py), and the places pinned to visit ---
// Three pages in the tab: the trips by year, one trip day by day, and the pins. Back (the phone's too) goes to the trips.
const NEAR_KM = 50;
const travel = { page: "list", trip: null, dayTrips: false, gen: 0 };
const dayOf = (iso) => new Date(+iso.slice(0, 4), +iso.slice(5, 7) - 1, +iso.slice(8, 10));

function kmBetween(lat1, lon1, lat2, lon2) {
  const r = Math.PI / 180, a = Math.sin((lat2 - lat1) * r / 2) ** 2 +
    Math.cos(lat1 * r) * Math.cos(lat2 * r) * Math.sin((lon2 - lon1) * r / 2) ** 2;
  return 12742 * Math.asin(Math.sqrt(a));
}

// "10–14 May 2024" in the language in use.
function tripDates(t) {
  const fmt = new Intl.DateTimeFormat(UI.locale, { day: "numeric", month: "long", year: "numeric" });
  return t.start === t.end || !fmt.formatRange ? fmt.format(dayOf(t.start)) : fmt.formatRange(dayOf(t.start), dayOf(t.end));
}

// "Florence, Siena and Rome", "Florenz, Siena und Rom": the names joined the way the language does.
function tripTitle(t) {
  const names = (t.names && t.names.length ? t.names : [t.title]).map(nm);
  try { return new Intl.ListFormat(UI.locale, { type: "conjunction" }).format(names); } catch { return nm(t.title); }
}

const tripCounts = (photos, videos) => [photos ? plural(photos, "photo") : "", videos ? plural(videos, "video") : ""].filter(Boolean).join(", ");

function travelPage(page, trip = null) {
  history.pushState({ travel: page }, "");
  travel.page = page;
  travel.trip = trip;
  renderTravel(true);
  scrollTo(0, 0);
}
const travelBack = () => (history.state && history.state.travel ? history.back() : travelPage("list"));
addEventListener("popstate", () => {
  if (travel.page !== "list" && !(history.state && history.state.travel)) {
    travel.page = "list";
    travel.trip = null;
    if (state.view === "travel") renderTravel(true);
  }
});

async function renderTravel(cached = false) {
  const v = $("view-travel");
  let r = cached && lists.travel;
  if (!r) {
    v.replaceChildren(h("p", { class: "sub travel-loading" }, "Loading…"));
    try {
      const [t, p] = await Promise.all([api("/api/travel"), api("/api/pins").catch(() => ({ pins: [] }))]);
      r = lists.travel = { ...t, pins: p.pins || [] };
    } catch (e) { v.replaceChildren(h("p", { class: "empty" }, e.message)); return; }
  }
  if (state.view !== "travel") return;
  // Typing in the search box filters the trips; a trip or the pins page stays as it is.
  const key = travel.page === "list" ? "" : travel.page + (travel.trip ? travel.trip.id : "");
  if (cached && key && v.dataset.shown === key) return;
  v.dataset.shown = key;
  if (travel.page === "trip" && travel.trip) renderTrip(v, travel.trip);
  else if (travel.page === "pins") renderTravelPins(v, r);
  else renderTripList(v, r);
}

function backButton() {
  return h("button", { type: "button", class: "travel-back", onclick: travelBack },
    svgIcon('<path d="M15 5l-7 7 7 7"/>'), "Travel");
}

function renderTripList(v, r) {
  const home = r.home, away = r.trips.filter((t) => t.days > 1);
  const canEdit = !!(state.me && state.me.edit);
  v.replaceChildren(h("div", { class: "travel-head" },
    h("div", { class: "grow" }, h("h1", {}, "Travel"),
      h("p", { class: "sub" }, home
        ? `${plural(away.length, "trip")} away from ${nm(home.name) || "home"}, worked out from where and when your photos were taken.`
        : "Trips show up here once photos have places.")),
    home && canEdit ? h("button", { type: "button", class: "btn", onclick: () => pickHome(home) },
      svgIcon(TRAVEL_ICONS.pin), `Home: ${nm(home.name) || "?"}`) : null));
  if (!nameFilter()) {
    const pins = r.pins;
    v.append(h("button", { type: "button", class: "travel-pins-row", onclick: () => travelPage("pins") },
      h("span", { class: "pin-badge" }, svgIcon(TRAVEL_ICONS.pin)),
      h("span", { class: "grow" }, h("strong", {}, "Places to visit"),
        h("small", {}, pins.length ? pins.slice(0, 3).map((p) => nm(p.name || p.city || "Pinned place")).join(", ") + (pins.length > 3 ? " …" : "") : "No pins yet.")),
      svgIcon('<path d="M9 5l7 7-7 7"/>')));
  }
  if (!home || !r.trips.length) {
    v.append(h("div", { class: "empty" }, h("strong", {}, "No trips yet"),
      `ImageSorter takes the town with photos on the most days as home. Days with photos more than ${NEAR_KM} km from there make a trip. Phones save where a photo was taken; see Places for camera photos without GPS.`));
    return;
  }
  const dayTrips = r.trips.length - away.length;
  if (dayTrips && !nameFilter()) {
    v.append(h("div", { class: "travel-chips" }, h("button", { type: "button", class: "chip", "aria-pressed": String(travel.dayTrips),
      onclick: () => { travel.dayTrips = !travel.dayTrips; renderTravel(true); } },
    travel.dayTrips ? "Day trips shown" : `Show ${plural(dayTrips, "day trip")} too`)));
  }
  const shown = r.trips.filter((t) => (travel.dayTrips || t.days > 1 || nameFilter()) &&
    matches(...(t.names || [t.title]), ...t.towns.map((x) => x.name), ...t.countries.map((c) => c.name)));
  if (!shown.length) { if (nameFilter()) noneFound(v); return; }
  const years = new Map();
  for (const t of shown) {
    const y = t.start.slice(0, 4);
    if (!years.has(y)) years.set(y, []);
    years.get(y).push(t);
  }
  for (const [y, list] of years) {
    const days = list.reduce((a, t) => a + t.days, 0);
    v.append(h("div", { class: "travel-year" }, h("strong", {}, y), h("span", { class: "sub" }, `${plural(list.length, "trip")} · ${plural(days, "day")} away`)),
      h("div", { class: "trip-grid" }, list.map(tripCard)));
  }
}

function tripCard(t) {
  const covers = t.cover.slice(0, t.cover.length >= 3 ? 3 : 1);
  const named = new Set(t.names || [t.title]);
  const where = [...t.towns.slice(0, 3).map((x) => x.name).filter((x) => !named.has(x)),
    ...t.countries.map((c) => c.name).filter((c) => !named.has(c))].slice(0, 4).map(nm).join(", ");
  return h("button", { type: "button", class: "trip-card", onclick: () => travelPage("trip", t) },
    h("span", { class: `trip-cover n${covers.length}` },
      covers.length ? covers.map((id) => h("img", { src: withKey(`/thumb/${id}`), alt: "", loading: "lazy", onerror: (e) => { e.target.style.visibility = "hidden"; } }))
        : svgIcon(TRAVEL_ICONS.pin)),
    h("strong", {}, tripTitle(t)),
    h("span", { class: "trip-when" }, `${tripDates(t)} · ${plural(t.days, "day")}`),
    where ? h("span", { class: "sub" }, where) : null,
    h("span", { class: "trip-n" }, tripCounts(t.photos, t.videos), t.km ? ` · ${t.km.toLocaleString(UI.locale)} km` : ""));
}

// One trip, day by day: the photos of each day oldest first, with the towns of that day.
async function renderTrip(v, t) {
  const gen = ++travel.gen;
  const countries = t.countries.map((c) => nm(c.name)).join(", ");
  const head = h("div", { class: "trip-head" }, backButton(),
    h("h1", {}, tripTitle(t)),
    h("p", {}, `${tripDates(t)} · ${plural(t.days, "day")}`),
    h("p", { class: "sub" }, [countries, tripCounts(t.photos, t.videos), t.km ? `${t.km.toLocaleString(UI.locale)} km` : ""].filter(Boolean).join(" · ")),
    h("div", { class: "trip-actions" },
      h("button", { type: "button", class: "btn", onclick: () => { clearFilters(); pickDates({ from: t.start, to: t.end }); } },
        svgIcon(TRAVEL_ICONS.grid), "Open in Library")));
  const body = h("div", { class: "trip-days" }, h("p", { class: "sub" }, "Loading…"));
  v.replaceChildren(head, body);
  let r;
  try { r = await api(`/api/media?from=${t.start}&to=${t.end}&limit=1000`); } catch (e) { body.replaceChildren(h("p", { class: "warn" }, e.message)); return; }
  if (gen !== travel.gen || state.view !== "travel") return;
  const items = r.items;                       // newest first, as the library has them
  const perDay = new Map((t.per_day || []).map((d) => [d.day, d]));
  const byDay = new Map();
  for (const it of [...items].reverse()) {
    const d = (it.taken || "").slice(0, 10);
    if (!byDay.has(d)) byDay.set(d, []);
    byDay.get(d).push(it);
  }
  body.replaceChildren();
  for (const [d, list] of [...byDay].sort((a, b) => a[0].localeCompare(b[0]))) {
    const towns = ((perDay.get(d) || {}).towns || []).map(nm).join(", ");
    const videos = list.filter((it) => it.kind === "video").length;
    body.append(h("section", { class: "trip-day" },
      h("div", { class: "trip-day-head" }, h("strong", {}, dayOf(d).toLocaleDateString(UI.locale, { weekday: "long", day: "numeric", month: "long" })),
        h("span", { class: "sub" }, [towns, tripCounts(list.length - videos, videos)].filter(Boolean).join(" · "))),
      h("div", { class: "grid" }, list.map((it) => h("button", { type: "button", class: "tile", "aria-label": it.kind === "video" ? "Video" : "Photo",
        onclick: () => openFromTrip(t, items, r.total, it.id) },
      it.thumb ? h("img", { src: withKey(`/thumb/${it.id}`), alt: "", loading: "lazy", decoding: "async" }) : null,
      it.kind === "video" ? h("span", { class: "badge" }, "▶ " + fmtDuration(it.duration)) : null)))));
  }
  if (!byDay.size) body.append(h("p", { class: "sub" }, "Nothing found"));
}

function clearFilters() {
  state.q = ""; state.kind = "";
  state.person = state.place = state.country = state.area = state.album = null;
  for (const o of document.querySelectorAll("#kind button")) o.setAttribute("aria-pressed", String(o.dataset.kind === ""));
}

// The viewer goes through the trip's photos: the library behind it is set to the trip's days, with these items.
function openFromTrip(t, items, total, id) {
  clearFilters();
  state.dates = { from: t.start, to: t.end };
  state.gen++;
  clearAnswer();
  Object.assign(state, { items: [...items], total, offset: items.length, done: items.length >= total, loading: false, lastMonth: null, mode: "timeline" });
  $("grid").innerHTML = "";
  $("more").textContent = "";
  renderScope();
  renderCount({ mode: "timeline", total });
  renderTiles(state.items, 0);
  const at = state.items.findIndex((x) => x.id === id);
  if (at >= 0) openViewer(at);
}

// Places pinned on the globe, with your photos from nearby and whether a trip went near.
async function renderTravelPins(v, r) {
  const canEdit = !!(state.me && state.me.edit);
  v.replaceChildren(h("div", { class: "trip-head" }, backButton(),
    h("div", { class: "travel-head flat" }, h("h1", { class: "grow" }, "Places to visit"),
      canEdit ? h("button", { type: "button", class: "btn primary", onclick: () => toGlobe(null, true) }, svgIcon('<path d="M12 5v14M5 12h14"/>'), "Pin a place") : null),
    h("p", { class: "sub" }, "Pin places you want to see on the globe in Places. They are listed here with your photos from nearby.")));
  if (!r.pins.length) { v.append(h("p", { class: "sub pins-none" }, canEdit ? "No pins yet. Pin a place you want to go." : "No pins yet.")); return; }
  let pts = (lists.places && lists.places.points) || null;
  if (!pts) { try { lists.places = await api("/api/places"); pts = lists.places.points; } catch { pts = []; } }
  if (state.view !== "travel" || travel.page !== "pins") return;
  const list = h("div", { class: "pin-cards" });
  for (const p of r.pins) {
    const near = pts.reduce((a, q) => a + (Math.abs(q[0] - p.lat) < 1 && kmBetween(p.lat, p.lon, q[0], q[1]) <= NEAR_KM ? q[5] || 1 : 0), 0);
    const been = r.trips.find((t) => t.towns.some((x) => x.lat != null && kmBetween(p.lat, p.lon, x.lat, x.lon) <= NEAR_KM));
    const where = [p.city, p.country].filter(Boolean).map(nm).join(", ");
    const dlat = NEAR_KM / 111, dlon = NEAR_KM / (111 * Math.max(0.2, Math.cos(p.lat * Math.PI / 180)));
    const box = [p.lat - dlat, p.lon - dlon, p.lat + dlat, p.lon + dlon].map((x) => x.toFixed(4)).join(",");
    const name = nm(p.name) || where || "Pinned place";
    list.append(h("div", { class: "pin-card" },
      h("div", { class: "pin-top" }, h("span", { class: "pin-dot" }, svgIcon(TRAVEL_ICONS.pin)),
        h("div", { class: "grow" }, h("strong", {}, name),
          p.note ? h("span", { class: "pin-note" }, nm(p.note)) : null,
          h("span", { class: "sub" }, where && p.name ? `${where} · ` : "", been ? `You were near here: ${tripDates(been)}` : "Not been yet"))),
      h("div", { class: "pin-actions" },
        near ? h("button", { type: "button", class: "btn", onclick: () => {
          clearFilters();
          state.area = { box, name };
          show("library");
          reload();
        } }, svgIcon(TRAVEL_ICONS.photo), `${plural(near, "photo")} from nearby`) : null,
        h("button", { type: "button", class: "btn", onclick: () => toGlobe(p.id) }, svgIcon(TRAVEL_ICONS.globe), "Show on the globe"))));
  }
  v.append(list);
}

// Places, on the globe: a pin shown, or a new pin started.
async function toGlobe(pinId, newPin = false) {
  localStorage.setItem("places-view", "globe");
  $("q").value = "";
  show("places");
  for (let i = 0; i < 100 && !(GLOBE && !$("globe-box").hidden); i++) await new Promise((r) => setTimeout(r, 50));
  if (!GLOBE || $("globe-box").hidden) return;
  $("globe-box").scrollIntoView({ block: "nearest" });
  if (newPin) { GLOBE.startPin(); return; }
  try { const p = await api("/api/pins"); GLOBE.setPins(p.pins); showPins(p.pins); } catch { /* the globe has its own */ }
  GLOBE.showPin(pinId);
}

// Home: a town picked by name, or back to the town with photos on the most days.
function pickHome(home) {
  const back = $("home"), sheet = $("home-sheet");
  let picked = null, timer = null;
  const close = () => { back.hidden = true; document.body.classList.remove("sheet-open"); };
  const field = h("input", { type: "text", class: "field", placeholder: "Town", "aria-label": "Town", autocomplete: "off", enterkeyhint: "search" });
  const results = h("div", { class: "list pick-list", role: "listbox", "aria-label": "Places" });
  const save = h("button", { type: "button", class: "btn primary grow", disabled: true, onclick: () => done(picked) }, "Set as home");
  const done = async (place) => {
    try { await api("/api/travel/home", { method: "POST", body: { home: place } }); } catch (e) { toast(e.message); return; }
    close();
    lists.travel = null;
    renderTravel();
  };
  const find = async () => {
    const q = field.value.trim();
    if (q.length < 2) { results.replaceChildren(); return; }
    let r;
    try { r = await api(`/api/places/find?q=${encodeURIComponent(q)}`); } catch { return; }
    if (field.value.trim() !== q) return;
    const towns = r.places.filter((x) => x.level === "town").slice(0, 8);
    results.replaceChildren(...towns.map((p) => {
      const row = h("button", { type: "button", class: "row", role: "option", "aria-selected": "false", onclick: () => {
        picked = p;
        for (const o of results.children) o.setAttribute("aria-selected", String(o === row));
        save.disabled = false;
      } }, h("span", { class: "grow" }, nm(p.name), p.sub ? h("small", {}, " · ", nm(p.sub)) : null));
      return row;
    }));
    if (!towns.length) results.replaceChildren(h("p", { class: "sub pins-none" }, "No town of that name."));
    else results.firstChild.click();
  };
  field.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(find, 200); });
  sheet.replaceChildren(
    h("div", { class: "sheet-head" }, h("strong", {}, "Where is home?"),
      h("button", { type: "button", class: "icon-btn", "aria-label": "Close", onclick: close }, h("span", { "aria-hidden": "true" }, "×"))),
    h("p", { class: "sub" }, home.set
      ? `Trips are the days with photos more than ${NEAR_KM} km from here.`
      : `ImageSorter took ${nm(home.name) || "this town"}: it has photos on the most days. Trips are the days with photos more than ${NEAR_KM} km from home.`),
    field, results,
    h("div", { class: "home-actions" },
      home.set ? h("button", { type: "button", class: "btn", onclick: () => done(null) }, "Work it out again") : null,
      h("button", { type: "button", class: "btn", onclick: close }, "Cancel"), save));
  back.hidden = false;
  document.body.classList.add("sheet-open");
  field.focus();
}
$("home").addEventListener("click", (e) => { if (e.target === $("home")) { $("home").hidden = true; document.body.classList.remove("sheet-open"); } });

const TRAVEL_ICONS = {
  pin: '<path d="M12 21s-6.5-6.1-6.5-11.2a6.5 6.5 0 0 1 13 0C18.5 14.9 12 21 12 21z"/><circle cx="12" cy="9.8" r="2.4"/>',
  globe: '<circle cx="12" cy="12" r="8.5"/><path d="M3.5 12h17M12 3.5c2.5 2.6 2.5 14.4 0 17M12 3.5c-2.5 2.6-2.5 14.4 0 17"/>',
  grid: '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
  photo: '<rect x="3.5" y="5" width="17" height="14" rx="2.5"/><path d="M3.5 15l4.5-4 4 3.5 2.5-2 6 4"/>',
};

const PLACEHOLDER = { people: "Find a person", places: "Find a place", albums: "Find an album or event", travel: "Find a trip" };

function show(view, cached = false) {
  const was = state.view;
  state.view = view;
  if (view !== was) {
    // Leaving the library keeps its search; the box starts empty to find a name. Coming back puts the search back.
    $("q").value = view === "library" ? state.q : "";
    $("q").placeholder = tr(PLACEHOLDER[view] || libraryPlaceholder());
    $("ask-btn").hidden = view !== "library" || !(state.me && state.me.ask);
  }
  for (const b of document.querySelectorAll(".tabs button")) {
    if (b.dataset.view === view) b.setAttribute("aria-current", "page"); else b.removeAttribute("aria-current");
  }
  for (const name of ["library", "people", "places", "travel", "albums"]) $(`view-${name}`).hidden = name !== view;
  if (view === "people") renderPeople(cached);
  if (view === "travel") renderTravel(cached);
  if (view === "albums") renderAlbums(cached);
  if (view === "places") renderPlaces(cached);
  if (!cached) scrollTo(0, 0);
}
// Big system text (Android's font size reaches the page as bigger text) must not push a word out of its box: in CSS a
// word too wide for its box is never split, it runs out of it. So the boxes where that can happen shrink their text:
// the bottom tabs and the buttons of a switch together (one size for all), a page title alone; never under 10px.
function fitTogether(els) {
  els = els.filter((e) => e.isConnected && e.offsetParent !== null);
  if (!els.length) return;
  for (const e of els) e.style.fontSize = "";
  const full = parseFloat(getComputedStyle(els[0]).fontSize);
  const floor = Math.min(1, 10 / full);
  const over = () => els.some((e) => e.scrollWidth > e.clientWidth + 0.5);
  for (let k = 1; over() && k > floor;) {
    k = Math.max(floor, k * 0.92);
    for (const e of els) e.style.fontSize = `${(k * 100).toFixed(1)}%`;   // a share of the parent's size, so text zoom is not applied twice
  }
}
const textRows = (el) => {
  const r = document.createRange(); r.selectNodeContents(el);
  return new Set([...r.getClientRects()].filter((x) => x.width > 0).map((x) => Math.round(x.top))).size;
};
function fitText() {
  fitTogether([...document.querySelectorAll(".tabs button span")]);
  for (const g of document.querySelectorAll("main .segmented")) {
    const bs = [...g.querySelectorAll("button")], long = bs.filter((b) => b.dataset.short);
    for (const b of long) b.textContent = b.dataset.full;
    fitTogether(bs);
    // A label with a short form ("My albums" → "Albums") uses it where the long one would take a second row.
    if (long.some((b) => textRows(b) > 1)) { for (const b of long) if (textRows(b) > 1) b.textContent = b.dataset.short; fitTogether(bs); }
  }
  for (const t of document.querySelectorAll("main h1")) fitTogether([t]);
  fitWatch.takeRecords();   // its own changes are no reason to fit again
}
let fitQueued = false;
const fitSoon = () => { if (!fitQueued) { fitQueued = true; requestAnimationFrame(() => { fitQueued = false; fitText(); }); } };
new ResizeObserver(fitSoon).observe(document.querySelector(".tabs"));
const fitWatch = new MutationObserver(fitSoon);
fitWatch.observe(document.querySelector("main"), { childList: true, subtree: true });
document.fonts && document.fonts.ready.then(fitSoon);
for (const b of document.querySelectorAll(".tabs button")) {
  b.addEventListener("click", () => {
    // Travel again while on a trip or the pins: back to the trips.
    if (b.dataset.view === "travel" && state.view === "travel" && travel.page !== "list") { travelBack(); return; }
    if (b.dataset.view === "albums" && state.view === "albums" && ev.part === "events" && ev.page !== "list") { eventsPage("list", { event: null, burst: null }); return; }
    if (b.dataset.view === "albums" && state.view === "albums" && ev.part === "folders" && sorted.run) { sortBack(); return; }
    show(b.dataset.view);
  });
}


// -- Sorted folders: the history of Clean up → Sort folders on the PC (sortfolders.py) ------------
// Every run with every file it moved; undo and do again when the PC allows changes from the phone.
const sorted = { run: null, show: "all", moves: [], total: 0, gen: 0 };
const SORT_STATE = { done: "Done", stopped: "Stopped", undone: "Undone", running: "Running", undoing: "Undoing", redoing: "Redoing" };
const SORT_HOW = { event: "By year, month and event", month: "By year and month", place: "By country, town and year" };

function sortWhenText(t) {
  return t ? new Date(t * 1000).toLocaleString(UI.locale, { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "";
}
function sortRunName(r) {
  return `${tr("Run {0}").replace("{0}", r.id)} · ${tr(r.auto ? "New photos kept sorted" : SORT_HOW[r.layout] || r.layout)}${tr(r.mode === "copy" ? " · copied" : r.mode === "link" ? " · links" : "")}`;
}
function sortDoneText(r) {
  const c = r.counts || {};
  const verb = tr(r.mode === "copy" ? "copied" : r.mode === "link" ? "linked" : "moved");
  if (r.state === "undone") return tr("{0} moved, then undone {1}").replace("{0}", (c.move || 0).toLocaleString(UI.locale)).replace("{1}", sortWhenText(r.undone_at));
  return [`${(c.done ?? c.move ?? 0).toLocaleString(UI.locale)} ${verb}`, c.renamed ? `${c.renamed.toLocaleString(UI.locale)} ${tr("renamed")}` : "",
    c.skipped ? `${c.skipped.toLocaleString(UI.locale)} ${tr("left out")}` : ""].filter(Boolean).join(" · ");
}
// The last part of a path: on a phone the whole path is too long to read.
const sortTail = (p, n = 3) => { const parts = String(p || "").split(/[\\/]/).filter(Boolean); return (parts.length > n ? "…/" : "") + parts.slice(-n).join("/"); };

async function renderSortHistory(v) {
  const gen = ++sorted.gen;
  if (sorted.run) { renderSortRun(v, gen); return; }
  v.replaceChildren(albumSwitch(), h("p", { class: "sub" }, "Loading…"));
  let r;
  try { r = await api("/api/sort"); } catch (e) { v.replaceChildren(albumSwitch(), h("p", { class: "warn" }, e.message)); return; }
  if (gen !== sorted.gen || state.view !== "albums" || ev.part !== "folders") return;
  v.replaceChildren(albumSwitch(), h("div", { class: "travel-head" }, h("div", { class: "grow" }, h("h1", {}, "Sorted folders"),
    h("p", { class: "sub" }, "Every time ImageSorter sorted your folders on the PC (Clean up → Sort folders), with every file it moved."))));
  const busy = ["sorting", "undoing", "redoing"].includes((r.state || {}).phase);
  if (busy) v.append(h("p", { class: "sub sort-busy" }, `${tr(r.state.phase === "undoing" ? "Putting files back…" : "Sorting…")} ${r.state.done.toLocaleString(UI.locale)} / ${r.state.total.toLocaleString(UI.locale)}`));
  if (!r.runs.length) {
    v.append(h("div", { class: "empty" }, h("strong", {}, "Nothing sorted yet."), "Sort folders is in Clean up in ImageSorter on your PC."));
    return;
  }
  v.append(h("div", { class: "sort-runs" }, r.runs.map((run) => h("button", { type: "button", class: "sort-run-card",
    onclick: () => { sorted.run = { id: run.id }; sorted.show = "all"; history.pushState({ sorted: true }, ""); renderSortHistory(v); } },
  h("span", { class: "sort-top" }, h("strong", {}, sortRunName(run)), h("span", { class: `state ${run.auto && run.state === "done" ? "auto" : run.state}` },
    run.auto && run.state === "done" ? "Auto" : SORT_STATE[run.state] || run.state)),
  h("span", {}, sortWhenText(run.started_at)),
  h("span", { class: "sub" }, sortDoneText(run))))));
  if (busy) setTimeout(() => { if (state.view === "albums" && ev.part === "folders" && !sorted.run) renderSortHistory(v); }, 1500);
}

async function renderSortRun(v, gen, more = false) {
  const back = h("button", { type: "button", class: "travel-back", onclick: sortBack }, svgIcon('<path d="M15 5l-7 7 7 7"/>'), "Sorted folders");
  if (!more) v.replaceChildren(albumSwitch(), back, h("p", { class: "sub" }, "Loading…"));
  let d, st;
  try {
    d = await api(`/api/sort/runs/${sorted.run.id}?show=${sorted.show}&offset=${more ? sorted.moves.length : 0}`);
    st = (await api("/api/sort")).state || {};
  } catch (e) { v.replaceChildren(albumSwitch(), back, h("p", { class: "warn" }, e.message)); return; }
  if (gen !== sorted.gen || state.view !== "albums" || ev.part !== "folders") return;
  sorted.moves = more ? [...sorted.moves, ...d.moves] : d.moves;
  sorted.total = d.total;
  const r = d.run, c = r.counts || {};
  const busy = ["sorting", "undoing", "redoing"].includes(st.phase);
  const canEdit = !!(state.me && state.me.edit);
  const change = async (what) => {
    if (what === "undo" && !confirm(tr("Every file goes back where it was, but only files that are still exactly where this run put them. Anything you moved or changed since stays where it is."))) return;
    try { await api(`/api/sort/runs/${r.id}/${what}`, { method: "POST", body: {} }); } catch (e) { toast(e.message, 6000); return; }
    toast(what === "undo" ? "Putting files back…" : "Sorting again…");
    const poll = async () => {
      const s = (await api("/api/sort").catch(() => ({ state: {} }))).state || {};
      if (["undoing", "redoing"].includes(s.phase) && sorted.run && sorted.run.id === r.id) { setTimeout(poll, 1000); return; }
      if (sorted.run && sorted.run.id === r.id) renderSortHistory(v);
    };
    setTimeout(poll, 800);
  };
  const head = h("div", { class: "trip-head" }, back, h("h1", {}, sortRunName(r)),
    h("p", {}, sortWhenText(r.started_at)),
    h("p", { class: "sub" }, r.state === "undone"
      ? tr("Undone {0}: the files are back where they were. Do it again moves them again.").replace("{0}", sortWhenText(r.undone_at))
      : [sortDoneText(r), c.folders_removed ? `${c.folders_removed.toLocaleString(UI.locale)} ${tr("empty folders removed")}` : ""].filter(Boolean).join(" · ")),
    canEdit ? h("div", { class: "trip-actions" },
      ["done", "stopped"].includes(r.state) ? h("button", { type: "button", class: "btn primary", disabled: busy, onclick: () => change("undo") },
        svgIcon('<path d="M9 14 4 9l5-5"/><path d="M4 9h10.5a5.5 5.5 0 0 1 0 11H11"/>'), tr("Undo run {0}").replace("{0}", r.id)) : null,
      r.state === "undone" ? h("button", { type: "button", class: "btn primary", disabled: busy, onclick: () => change("redo") },
        tr("Do run {0} again").replace("{0}", r.id)) : null)
      : h("p", { class: "sub" }, "Undo and do again are on your PC (or allow changes from the phone in Settings → Phone there)."),
    h("div", { class: "event-chips" }, [["all", "All"], ["renamed", "Renamed"], ["skipped", "Left out"]].map(([k, label]) =>
      h("button", { type: "button", class: "chip", "aria-pressed": String(sorted.show === k), onclick: () => { sorted.show = k; renderSortRun(v, ++sorted.gen); } }, label))));
  const tag = { done: "Moved", skipped: "Left out", undone: "Put back", planned: "Planned" };
  const list = h("div", { class: "sort-moves" }, sorted.moves.map((m) => h("div", { class: "sort-move" },
    h("span", { class: "sort-top" }, h("span", { class: `state ${m.state}` }, tag[m.state] || m.state), m.sidecar ? h("span", { class: "sub" }, "sidecar") : null),
    h("span", { class: "mono from" }, nm(sortTail(m.src))),
    m.dst ? h("span", { class: "mono" }, "→ ", nm(sortTail(m.dst))) : null,
    m.note ? h("span", { class: "sub" }, tr(m.note.replace(/^with .*/, "Goes with its photo.").replace(/^name taken.*/, "Name taken by another file."))) : null)));
  v.replaceChildren(albumSwitch(), head, list);
  if (sorted.moves.length < sorted.total) {
    v.append(h("button", { type: "button", class: "btn more", onclick: () => renderSortRun(v, sorted.gen, true) },
      tr("Show more ({0} left)").replace("{0}", (sorted.total - sorted.moves.length).toLocaleString(UI.locale))));
  }
}

function sortBack() {
  if (history.state && history.state.sorted) { history.back(); return; }
  sorted.run = null;
  renderSortHistory($("view-albums"));
}
addEventListener("popstate", () => {
  if (sorted.run && !(history.state && history.state.sorted)) {
    sorted.run = null;
    if (state.view === "albums" && ev.part === "folders") renderSortHistory($("view-albums"));
  }
});

// -- viewer ------------------------------------------------------------------------------------------
let viewing = -1;
let viewerGen = 0;

let openedFrom = null;  // what had the keyboard when the viewer opened: it gets it back on closing

function openViewer(i) {
  if (viewing < 0) {
    history.pushState({ viewer: true }, "");
    openedFrom = document.activeElement;
  }
  viewing = i;
  $("viewer").hidden = false;
  document.body.style.overflow = "hidden";
  fillViewer();
  if (i >= state.items.length - 6) loadMore();
  $("v-close").focus();
}

// Previous / next: the buttons on the photo, swiping, and the arrow keys.
function stepViewer(by) {
  const next = viewing + by;
  if (viewing < 0 || next < 0 || next >= state.items.length) return;
  viewing = next;
  fillViewer();
  if (next >= state.items.length - 6) loadMore();
}
$("v-prev").addEventListener("click", () => stepViewer(-1));
$("v-next").addEventListener("click", () => stepViewer(1));

function closeViewer(fromCode = false) {
  if (viewing < 0) return;
  viewing = -1;
  const v = $("viewer");
  v.hidden = true;
  $("pick").hidden = true;
  $("v-stage").innerHTML = "";
  sharing = null;
  document.body.style.overflow = "";
  if (!fromCode && history.state && history.state.viewer) history.back();
  if (openedFrom && openedFrom.isConnected) openedFrom.focus({ preventScroll: true });
  openedFrom = null;
}
$("v-close").addEventListener("click", () => closeViewer());
addEventListener("popstate", () => { if (viewing >= 0) closeViewer(true); });

// version: an edited photo or video and its original (edits.py) are one tile; Edited / Original switches.
async function fillViewer(version = null) {
  const base = state.items[viewing];
  const it = version && version !== base.id ? { ...base, id: version, at: null, thumb: true } : base;
  const gen = ++viewerGen;
  shown = it.id;
  const stage = $("v-stage"), info = $("v-info");
  stage.innerHTML = "";
  info.innerHTML = "";
  $("v-title").textContent = "";
  viewed = null;
  $("v-star").hidden = $("v-album").hidden = true;
  $("v-share").hidden = true;
  $("v-download").disabled = true;
  const total = Math.max(state.total, state.items.length);
  $("v-count").textContent = total > 1 ? tr(`${(viewing + 1).toLocaleString(UI.locale)} of ${total.toLocaleString(UI.locale)}`) : "";
  $("v-prev").hidden = viewing <= 0;
  $("v-next").hidden = viewing >= state.items.length - 1;
  $("viewer").scrollTop = 0;
  if (it.thumb) stage.append(h("img", { src: withKey(`/thumb/${it.id}`), alt: "" }));
  let d;
  try { d = await api(`/api/media/${it.id}`); } catch (e) { info.append(h("p", { class: "warn" }, e.message)); return; }
  if (gen !== viewerGen) return;

  viewed = d;
  showEditButtons(d);
  showSaveButtons(d);
  const date = parseLocal(d.taken_local);
  const path = d.files && d.files[0] ? d.files[0].path : "";
  $("v-title").textContent = path.split(/[\\/]/).pop();
  stage.innerHTML = "";
  let video = null;
  if (d.preview.type === "offline") {
    if (it.thumb) stage.append(h("img", { src: withKey(`/thumb/${it.id}`), alt: "" }));
    stage.append(h("div", { class: "offline" }, "The drive this is on is not connected to the PC."));
  } else if (d.kind === "video") {
    video = h("video", { src: withKey(`/file/${it.id}`), poster: it.thumb ? withKey(`/thumb/${it.id}`) : null,
      controls: true, playsinline: true, preload: "metadata", "aria-label": d.understood && d.understood.summary ? d.understood.summary : "Video" });
    if (it.at > 1) video.addEventListener("loadedmetadata", () => { video.currentTime = it.at; }, { once: true });
    video.addEventListener("error", () => toast("This phone cannot play this video format."));
    stage.append(video);
  } else {
    stage.append(h("img", { src: withKey(`/preview/${it.id}`), alt: d.understood ? d.understood.summary : "" }));
  }

  const dated = date && d.time_source && d.time_source !== "mtime";
  info.append(h("div", { class: "when" }, dated
    ? (d.time_source === "nearby" ? "About " : "") +
      date.toLocaleDateString(UI.locale, { weekday: "long", day: "numeric", month: "long", year: "numeric" }) +
      (d.time_source === "filename_date" ? "" : ", " + date.toLocaleTimeString(UI.locale, { hour: "2-digit", minute: "2-digit" }))
    : "No date"));
  const versions = versionSwitch(it, d);
  if (versions) info.append(versions);
  if (video && state.me && state.me.edit) {
    // Mark the part around where the video is now: it goes to the clip bin on the PC (clips.py).
    info.append(h("div", { class: "clip-mark" },
      h("button", { type: "button", class: "btn", onclick: async () => {
        const t = video.currentTime > 0.5 ? video.currentTime : it.at || 0;
        try {
          const r = await api("/api/clips", { method: "POST", body: { id: it.id, at: t } });
          toast(`Marked ${fmtDuration(r.start)} – ${fmtDuration(r.end)}. It is in the clip bin on your PC (${plural(r.bin, "moment")}).`, 5000);
        } catch (e) { toast(e.message); }
      } }, "Mark for editing"),
      h("p", { class: "sub" }, "Marks the part around where the video is now. Saving it as a video happens on the PC.")));
  }
  if (d.place && d.place.cc) {
    const p = d.place;
    const where = p.city ? [p.city, p.area || p.region, p.country].map(nm) : p.area ? [p.area, p.country].map(nm) : [`Somewhere in ${p.region ? nm(p.region) + ", " : ""}${nm(p.country)}`];
    info.append(h("div", { class: "where" }, [...new Set(where.filter(Boolean))].join(", ") +
      (p.how === "gps" || p.how === "log" || p.manual ? "" : " (probably)")));
  }
  const people = d.faces.filter((f) => f.person && f.name && !f.hidden);
  if (people.length) {
    info.append(h("div", { class: "faces" }, people.map((f) => h("button", { type: "button", class: "chip",
      onclick: () => { closeViewer(); state.person = { id: f.person, name: nm(f.name) }; state.place = state.country = state.area = null; show("library"); reload(); } },
      h("img", { src: withKey(`/face/${f.face}`), alt: "" }), nm(f.name)))));
  }
  if (d.understood && d.understood.summary) info.append(h("p", {}, d.understood.summary));
  if (d.understood && d.understood.tags.length) {
    info.append(h("div", { class: "tags" }, d.understood.tags.slice(0, 12).map((t) => h("button", { type: "button", class: "chip",
      onclick: () => { closeViewer(); state.q = t; $("q").value = t; show("library"); reload(); } }, t))));
  }
  if (d.speech && d.speech.length) {
    info.append(h("h3", {}, "What is said"));
    info.append(h("ul", { class: "said" }, d.speech.map((l) => h("li", {}, h("button", { type: "button",
      onclick: () => { if (video) { video.currentTime = l.t0; video.play().catch(() => {}); $("viewer").scrollTop = 0; } } },
      h("time", {}, fmtDuration(l.t0)), h("span", {}, l.text))))));
  }
  if (d.text) info.append(h("h3", {}, "Text in the picture"), h("p", { class: "sub" }, d.text.slice(0, 400)));
  const best = qualityInfo(d, it.id);
  if (best) info.append(best);
  if (path) info.append(h("div", { class: "file" }, path));
}

function versionSwitch(it, d) {
  if (!d.versions || d.versions.length < 2) return null;
  const now = d.versions.find((v) => v.id === it.id);
  const why = now && now.role === "edited" && now.why ? now.why
    : now && now.role === "original" ? "The original, before it was edited. The library shows the edit." : null;
  return h("div", { class: "versions" },
    h("div", { class: "segmented", role: "group", "aria-label": "Versions" }, d.versions.map((v) =>
      h("button", { type: "button", "aria-pressed": String(v.id === it.id),
        onclick: () => { if (v.id !== it.id) fillViewer(v.id); } }, v.label))),
    why ? h("p", { class: "sub" }, why) : null);
}

// -- stars and albums (when the PC allows it: Settings → Phone) --------------------------------------
let viewed = null;      // the item open in the viewer, as /api/media/<id> gave it
let shown = null;       // its id: the tile's, or the other version picked with Edited / Original

function showEditButtons(d) {
  const can = !!(state.me && state.me.edit);
  $("v-star").hidden = $("v-album").hidden = !can;
  $("v-star").setAttribute("aria-pressed", String(!!d.favorite));
  $("v-star").querySelector("span").textContent = tr(d.favorite ? "Starred" : "Star");
}

$("v-star").addEventListener("click", async () => {
  if (!viewed) return;
  const id = shown;
  const on = !viewed.favorite;
  try {
    await api("/api/favorite", { method: "POST", body: { ids: [id], on } });
  } catch (e) { toast(e.message); return; }
  viewed.favorite = on;
  showEditButtons(viewed);
  lists.albums = null;
  toast(on ? "Starred: it is in Favourites." : "Star taken away.");
});

function closePick() {
  $("pick").hidden = true;
  if (viewing < 0) document.body.classList.remove("sheet-open");
}
$("pick").addEventListener("click", (e) => { if (e.target === $("pick")) closePick(); });

async function openAlbumPick() {
  if (!viewed) return;
  const it = { id: shown };
  const sheet = $("pick-sheet");
  $("pick").hidden = false;
  sheet.replaceChildren(h("p", { class: "sub" }, "Loading…"));
  let r;
  try { r = await api("/api/albums"); } catch (e) { sheet.replaceChildren(h("p", { class: "warn" }, e.message)); return; }
  const inAlbum = new Set((viewed.albums || []).map((a) => a.id));
  const close = h("button", { type: "button", class: "icon-btn", "aria-label": "Close", onclick: closePick },
    h("span", { "aria-hidden": "true" }, "×"));
  const list = h("div", { class: "list pick-list", role: "group", "aria-label": "Albums" });
  for (const a of r.albums) {
    const row = h("button", { type: "button", class: "row", role: "checkbox", "aria-checked": String(inAlbum.has(a.id)) },
      h("span", { class: "tick", "aria-hidden": "true" }, inAlbum.has(a.id) ? "✓" : ""),
      h("span", { class: "grow" }, nm(a.name)), h("span", { class: "n" }, a.count.toLocaleString(UI.locale)));
    row.addEventListener("click", async () => {
      const had = inAlbum.has(a.id);
      try {
        await api(`/api/albums/${a.id}`, { method: "POST", body: had ? { remove: [it.id] } : { add: [it.id] } });
      } catch (e) { toast(e.message); return; }
      if (had) inAlbum.delete(a.id); else inAlbum.add(a.id);
      row.setAttribute("aria-checked", String(!had));
      row.querySelector(".tick").textContent = had ? "" : "✓";
      viewed.albums = r.albums.filter((x) => inAlbum.has(x.id)).map((x) => ({ id: x.id, name: x.name }));
      lists.albums = null;
      toast(had ? `Taken out of ${nm(a.name)}.` : `Added to ${nm(a.name)}.`);
    });
    list.append(row);
  }
  const name = h("input", { type: "text", placeholder: "New album", "aria-label": "Name of a new album", maxlength: "80", enterkeyhint: "done" });
  const form = h("form", { class: "pick-new" }, name, h("button", { type: "submit", class: "btn primary" }, "Make"));
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const n = name.value.trim();
    if (!n) return;
    try { await api("/api/albums", { method: "POST", body: { name: n, ids: [it.id] } }); } catch (err) { toast(err.message); return; }
    lists.albums = null;
    toast(`Made the album ${n} with this in it.`);
    const d = await api(`/api/media/${it.id}`).catch(() => null);
    if (d) viewed.albums = d.albums;
    openAlbumPick();
  });
  sheet.replaceChildren(
    h("div", { class: "sheet-head" }, h("strong", {}, "Albums"), close),
    r.albums.length ? list : h("p", { class: "sub" }, "No albums yet: make the first one."),
    form,
    h("p", { class: "sub" }, "Albums are renamed and deleted in ImageSorter on your PC."));
}
$("v-album").addEventListener("click", openAlbumPick);

// swipe left / right for the next and previous one
let touch = null;
$("v-stage").addEventListener("touchstart", (e) => {
  if (e.touches.length === 1) touch = { x: e.touches[0].clientX, y: e.touches[0].clientY, t: Date.now() };
}, { passive: true });
$("v-stage").addEventListener("touchend", (e) => {
  if (!touch || e.target.tagName === "VIDEO") { touch = null; return; }
  const dx = e.changedTouches[0].clientX - touch.x, dy = e.changedTouches[0].clientY - touch.y;
  const quick = Date.now() - touch.t < 600;
  touch = null;
  if (!quick || Math.abs(dx) < 60 || Math.abs(dx) < Math.abs(dy) * 1.5) return;
  stepViewer(dx < 0 ? 1 : -1);
}, { passive: true });

// -- download and share -----------------------------------------------------------------------------
// Download: the file itself, or for HEIC / RAW / TIFF the choice of the original or a JPEG copy (/jpeg/<id>,
// made on the PC). Share: the same choice, then the phone's own share menu (navigator.share with the file,
// which phone browsers allow only on https, or the Android app's). Nothing leaves the phone by itself.
const SHARE_MAX = 200 * 1024 * 1024;     // bigger videos are not read into the phone's memory to share
let sharing = null;                      // { key, file }: a file fetched for Share, kept for a second tap

function canShareFiles() {
  if (APP) return !!APP.share;
  try {
    return !!(navigator.canShare && navigator.canShare({ files: [new File([""], "x.jpg", { type: "image/jpeg" })] }));
  } catch { return false; }
}

function showSaveButtons(d) {
  const can = d.preview.type !== "offline";
  $("v-download").disabled = !can;
  $("v-share").hidden = !can || !canShareFiles();
}

function fileName() {
  const path = viewed && viewed.files && viewed.files[0] ? viewed.files[0].path : "";
  return path.split(/[\\/]/).pop() || shown;
}

// What one choice gives: the address on the PC, the file's name and type.
function saveTarget(jpeg) {
  const name = fileName();
  if (jpeg) return { path: `/jpeg/${shown}`, name: name.replace(/\.[^.]*$/, "") + ".jpg", mime: "image/jpeg" };
  return { path: `/file/${shown}`, name, mime: viewed.mime || (viewed.kind === "video" ? "video/mp4" : "image/jpeg") };
}

function saveChoice(what) {
  if (!viewed) return;
  if (!viewed.jpeg_copy) { (what === "share" ? shareNow : downloadNow)(saveTarget(false)); return; }
  const sheet = $("pick-sheet");
  sheet.setAttribute("aria-label", tr(what === "share" ? "Share" : "Download"));
  const close = h("button", { type: "button", class: "icon-btn", "aria-label": "Close", onclick: closePick },
    h("span", { "aria-hidden": "true" }, "×"));
  const size = (n) => n ? `${(n / 1048576).toLocaleString(UI.locale, { maximumFractionDigits: 1 })} MB` : "";
  const ext = (fileName().split(".").pop() || "").toUpperCase();
  const row = (jpeg, title, sub, n) => h("button", { type: "button", class: "row save-row", onclick: () => {
    closePick();
    (what === "share" ? shareNow : downloadNow)(saveTarget(jpeg));
  } }, h("span", { class: "grow" }, h("strong", {}, title), h("small", {}, sub)), n ? h("span", { class: "n" }, n) : null);
  $("pick").hidden = false;
  sheet.replaceChildren(
    h("div", { class: "sheet-head" }, h("strong", {}, what === "share" ? "Share" : "Download"), close),
    row(false, "Original", ext ? `The file exactly as it is on your PC (${ext})` : "The file exactly as it is on your PC", size(viewed.size)),
    row(true, "JPEG copy", "Opens in every app and on every phone", ""),
    h("p", { class: "sub" }, what === "share" ? "Then your phone’s own share menu opens." : "It goes to your phone’s Downloads."));
  sheet.querySelector(".save-row").focus();
}

function downloadNow(t) {
  if (APP && APP.download) {
    APP.download(t.path + "?download=1", t.name);
  } else {
    const a = h("a", { href: withKey(t.path + "?download=1"), download: t.name, hidden: true });
    document.body.append(a);
    a.click();
    a.remove();
  }
  toast(`Downloading ${nm(t.name)}…`);
}

async function shareNow(t) {
  if (viewed && viewed.kind === "video" && t.path.startsWith("/file/") && viewed.size > SHARE_MAX && !APP) {
    toast("This video is too big to share from here: download it, then share it from your phone’s gallery.", 6000);
    return;
  }
  if (APP) {
    toast("Getting the file from your PC…");
    APP.share(t.path, t.name, t.mime);
    return;
  }
  const key = t.path;
  if (!sharing || sharing.key !== key) {
    toast("Getting the file from your PC…", 60000);
    let blob;
    try {
      const r = await fetch(withKey(t.path), { headers: state.key ? { "X-Token": state.key } : {} });
      if (!r.ok) throw new Error(r.status === 409 ? "The drive this is on is not connected to the PC." : `HTTP ${r.status}`);
      blob = await r.blob();
    } catch (e) { toast(e.message); return; }
    if (shown !== null && !t.path.endsWith(shown)) return;      // moved on to another photo meanwhile
    sharing = { key, file: new File([blob], t.name, { type: t.mime }) };
    $("toast").hidden = true;
  }
  try {
    await navigator.share({ files: [sharing.file] });
  } catch (e) {
    if (e.name === "AbortError") return;                       // closed the share menu
    // Safari wants the share right after the tap; a slow download uses that up. The file is here now.
    toast(e.name === "NotAllowedError" ? "Ready: tap Share again." : e.message, 6000);
  }
}
window.appShared = (ok) => { if (ok) $("toast").hidden = true; };

$("v-download").addEventListener("click", () => saveChoice("download"));
$("v-share").addEventListener("click", () => saveChoice("share"));

// -- the keyboard in the viewer ------------------------------------------------------------------------
// Arrows: previous / next; Esc: back (or closes the sheet over it); D: download. Tab stays inside the
// viewer (or the sheet over it) while it is open.
function trapTab(e, box) {
  const all = [...box.querySelectorAll("button, [href], input, video[controls], [tabindex]:not([tabindex='-1'])")]
    .filter((el) => !el.disabled && !el.hidden && el.offsetParent !== null);
  if (!all.length) return;
  const first = all[0], last = all[all.length - 1];
  if (!box.contains(document.activeElement)) { e.preventDefault(); first.focus(); }
  else if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
  else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
}

document.addEventListener("keydown", (e) => {
  if (viewing < 0 || e.altKey || e.ctrlKey || e.metaKey) return;
  const sheetOpen = !$("pick").hidden;
  if (e.key === "Tab") { trapTab(e, sheetOpen ? $("pick-sheet") : $("viewer")); return; }
  if (e.key === "Escape") {
    e.preventDefault();
    if (sheetOpen) { closePick(); $("v-download").focus(); } else closeViewer();
    return;
  }
  if (sheetOpen) return;
  const tag = e.target.tagName;
  if (tag === "INPUT" || tag === "TEXTAREA" || tag === "VIDEO") return;    // a video's own keys seek and play
  if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
    e.preventDefault();
    stepViewer(e.key === "ArrowRight" ? 1 : -1);
  } else if ((e.key === "d" || e.key === "D") && !$("v-download").disabled) {
    e.preventDefault();
    saveChoice("download");
  }
});

// -- upload from the phone -------------------------------------------------------------------------------
// Photos and videos from the phone's gallery go to the PC as they are (HEIC, HEVC, RAW), one at a time, into
// "Phone uploads/<this phone>" in a library folder chosen on the PC; the PC then adds them to the library.
const IS_IOS = /iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
const IS_ANDROID = /Android/i.test(navigator.userAgent);
const up = { queue: [], busy: false, xhr: null, stop: false, lock: null, saved: 0, known: 0, failed: [], bytes: 0, total: 0, sent: 0 };

function closeUpload() {
  if (up.busy) return;          // closes by itself when done; Stop is the way out
  $("up").hidden = true;
  document.body.classList.remove("sheet-open");
}
$("up").addEventListener("click", (e) => { if (e.target === $("up")) closeUpload(); });
$("up-btn").addEventListener("click", () => (APP ? APP.openBackup() : openUpload()));
for (const id of ["up-media", "up-files"]) {
  $(id).addEventListener("change", (e) => {
    const files = [...e.target.files];
    e.target.value = "";
    if (files.length) startUpload(files);
  });
}

function openUpload() {
  if (up.busy) { $("up").hidden = false; return; }
  const sheet = $("up-sheet");
  const close = h("button", { type: "button", class: "icon-btn", "aria-label": "Close", onclick: closeUpload },
    h("span", { "aria-hidden": "true" }, "×"));
  sheet.replaceChildren(...[
    h("div", { class: "sheet-head" }, h("strong", {}, "Upload to your PC"), close),
    h("p", { class: "sub" }, "Photos and videos are copied to ImageSorter on your PC as they are, in full quality. Nothing is taken off this phone."),
    h("div", { class: "up-pick" },
      h("button", { type: "button", class: "btn primary", onclick: () => $("up-media").click() },
        "Choose photos and videos", h("span", {}, "From the gallery")),
      h("button", { type: "button", class: "btn", onclick: () => $("up-files").click() },
        IS_IOS ? "Choose from Files" : "Choose files",
        h("span", {}, IS_ANDROID ? "Keeps the place a photo was taken: open DCIM/Camera" : IS_IOS ? "Also from iCloud Drive or a USB stick" : "Any folder"))),
    IS_IOS ? h("p", { class: "sub up-tip" }, "iPhone: to keep HEIC photos and HEVC videos exactly as they are, tap Options at the top of the photo picker and choose Current. With Automatic, the iPhone may send a JPEG copy instead.") : null,
    IS_ANDROID ? h("p", { class: "sub up-tip" }, "Android: the gallery picker leaves out where photos were taken. If the place matters, use Choose files and pick them from DCIM/Camera.") : null,
    h("p", { class: "sub up-tip" }, "Photos your library already has are not saved again.")].filter(Boolean));
  $("up").hidden = false;
  document.body.classList.add("sheet-open");
}

function fmtBytes(n) {
  const u = ["B", "KB", "MB", "GB"];
  let i = 0;
  while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
  return `${n.toLocaleString(UI.locale, { maximumFractionDigits: i ? 1 : 0 })} ${u[i]}`;
}

function sendOne(file, onProgress) {
  return new Promise((resolve, reject) => {
    const q = new URLSearchParams({ name: file.name || "photo.jpg" });
    if (file.lastModified) q.set("mtime", String(file.lastModified));
    const xhr = up.xhr = new XMLHttpRequest();
    xhr.open("POST", `/api/phone/upload?${q}`);
    if (state.key) xhr.setRequestHeader("X-Token", state.key);
    xhr.setRequestHeader("Content-Type", "application/octet-stream");
    xhr.upload.onprogress = (e) => onProgress(e.loaded);
    xhr.onload = () => {
      let data = {};
      try { data = JSON.parse(xhr.responseText); } catch { /* not JSON */ }
      if (xhr.status === 401 && ON_NAS) { location.replace("/login?next=/m"); return; }
      if (xhr.status >= 200 && xhr.status < 300) resolve(data);
      else reject(Object.assign(new Error(data.error || `Error ${xhr.status}`), { status: xhr.status }));
    };
    xhr.onerror = () => reject(new Error("The connection to the PC was lost."));
    xhr.onabort = () => reject(new Error("Stopped."));
    xhr.send(file);
  });
}

async function startUpload(files) {
  Object.assign(up, { queue: files, busy: true, stop: false, saved: 0, known: 0, failed: [], sent: 0, unsupported: 0,
    total: files.reduce((a, f) => a + f.size, 0) });
  try { up.lock = await navigator.wakeLock?.request("screen"); } catch { up.lock = null; }
  const sheet = $("up-sheet");
  const bar = h("div");
  const line = h("p", { class: "sub", "aria-live": "polite" });
  const list = h("ul", { class: "up-list" });
  const rows = files.map((f) => h("li", {}, h("span", { class: "grow" }, nm(f.name) || "photo"), h("span", { class: "st" }, fmtBytes(f.size))));
  list.append(...rows);
  const stopBtn = h("button", { type: "button", class: "btn", onclick: () => { up.stop = true; if (up.xhr) up.xhr.abort(); } }, "Stop");
  sheet.replaceChildren(
    h("div", { class: "sheet-head" }, h("strong", {}, "Uploading…")),
    h("div", { class: "up-bar", role: "progressbar", "aria-label": "Upload" }, bar), line,
    h("p", { class: "sub up-tip" }, "Keep this page open until it is done."),
    list, h("div", { class: "up-actions" }, stopBtn));
  $("up").hidden = false;
  document.body.classList.add("sheet-open");
  const paint = (extra = 0) => {
    const done = up.sent + extra;
    bar.style.width = `${up.total ? Math.min(100, (done / up.total) * 100) : 0}%`;
    line.textContent = tr(`${up.saved + up.known + up.failed.length + up.unsupported} of ${files.length} · ${fmtBytes(done)} of ${fmtBytes(up.total)}`);
  };
  paint();
  for (let i = 0; i < files.length; i++) {
    const f = files[i], row = rows[i], st = row.querySelector(".st");
    if (up.stop) { st.textContent = tr("Not sent"); up.failed.push(f); row.className = "bad"; continue; }
    st.textContent = "…";
    row.scrollIntoView({ block: "nearest" });
    try {
      const r = await sendOne(f, (n) => { st.textContent = `${Math.round((n / (f.size || 1)) * 100)}%`; paint(n); });
      if (r.status === "known") { up.known++; st.textContent = tr("Already there"); }
      else { up.saved++; st.textContent = "✓"; row.className = "ok"; }
    } catch (e) {
      if (e.status === 415) up.unsupported++; else up.failed.push(f);
      row.className = "bad"; st.textContent = tr(e.status === 415 ? "Not a photo or video" : e.message.length > 40 ? "Failed" : e.message);
      if (!up.stop && /too big|full|not connected|off\b|Cannot write/i.test(e.message)) toast(e.message, 8000);
    }
    up.sent += f.size;
    paint();
  }
  up.busy = false; up.xhr = null;
  try { await up.lock?.release(); } catch { /* already gone */ }
  const failed = up.failed;
  const retry = failed.length > 0;
  const parts = [];
  if (up.saved) parts.push(`${plural(up.saved, "photo and video", "photos and videos")} added.`);
  if (up.known) parts.push(`${plural(up.known, "photo and video", "photos and videos")} the library already had.`);
  if (failed.length) parts.push(`${plural(failed.length, "file")} not sent.`);
  if (up.unsupported) parts.push(`${plural(up.unsupported, "file")} skipped: not a photo or video.`);
  sheet.querySelector(".sheet-head strong").textContent = tr(failed.length ? "Upload not complete" : "Upload done");
  bar.style.width = failed.length ? bar.style.width : "100%";
  line.textContent = parts.map(tr).join(" ");
  sheet.querySelector(".up-tip").textContent = tr(up.saved ? "They appear in the library in a moment, once the PC has looked at them." : "");
  stopBtn.replaceWith(
    ...(retry ? [h("button", { type: "button", class: "btn primary", onclick: () => startUpload(failed) }, "Try again")] : []),
    h("button", { type: "button", class: "btn", onclick: closeUpload }, "Close"));
  if (up.saved) setTimeout(() => { if (state.view === "library" && viewing < 0) reload(); }, 15000);
}

// -- start -----------------------------------------------------------------------------------------
async function start() {
  $("pair").hidden = true;
  $("app").hidden = false;
  try {
    state.me = await api("/api/phone/me");
  } catch (e) {
    if (state.key) toast(e.message);
    return;
  }
  $("q").placeholder = tr(PLACEHOLDER[state.view] || libraryPlaceholder());
  $("ask-btn").hidden = state.view !== "library" || !state.me.ask;
  $("up-btn").hidden = !state.me.upload && !APP;
  reload();
  moveToHttps();
}

// Once the PC has a Tailscale certificate, the page moves to https://<pc>.<tailnet>.ts.net:<port>/ (where
// phones can install it as an app). The phone's key goes along in the address's # part, which never
// leaves the phone except to that page, inside Tailscale. Only if that address answers from this phone.
async function moveToHttps() {
  const url = state.me && state.me.https_url;
  if (!url || location.protocol !== "http:" || !state.key || ON_NAS || APP) return;   // the app keeps its own address
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), 5000);
  try {
    await fetch(`${url}ui/icon.svg`, { mode: "no-cors", cache: "no-store", signal: ctl.signal });
  } catch { return; } finally { clearTimeout(timer); }
  location.replace(`${url}#key=${encodeURIComponent(state.key)}`);
}

function keyFromLink() {
  const m = /#key=([A-Za-z0-9_-]+)/.exec(location.hash);
  if (!m) return;
  state.key = decodeURIComponent(m[1]);
  localStorage.setItem(KEY, state.key);
  history.replaceState(null, "", "/");
}

function libraryPlaceholder() {
  return state.me && state.me.smart ? "Search: “birthday cake”, a name, a place…" : "Search file names, dates, places…";
}

function pairFromLink() {
  const m = /#pair=([A-Za-z0-9-]+)/.exec(location.hash);
  if (m) pairWith(m[1]);
  return !!m;
}
addEventListener("hashchange", pairFromLink);     // a QR code scanned while the page was open
keyFromLink();
if (ON_NAS) start();
else if (!pairFromLink()) {
  if (state.key) start(); else showPair();
}
