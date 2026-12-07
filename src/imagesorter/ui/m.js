"use strict";
// The phone page: search and browse the library from a phone, over Tailscale (see phone.py).
// It can only look: nothing in the library can be changed from here.

const KEY = "imagesorter.phone.key";
const PAGE = 90;
const $ = (id) => document.getElementById(id);

const state = {
  key: localStorage.getItem(KEY),
  view: "library",
  q: "", kind: "", person: null, place: null, country: null, dates: null,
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
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat()) if (kid !== null && kid !== undefined && kid !== false) el.append(kid);
  return el;
}
// On a NAS this page is /m of ImageSorter itself and the browser's login (a cookie) stands in for pairing.
const ON_NAS = location.pathname.replace(/\/$/, "") === "/m";
function withKey(path) { return state.key ? `${path}${path.includes("?") ? "&" : "?"}t=${encodeURIComponent(state.key)}` : path; }

async function api(path, opts = {}) {
  const r = await fetch(path, {
    method: opts.method || "GET",
    headers: { "Content-Type": "application/json", ...(state.key ? { "X-Token": state.key } : {}) },
    body: opts.body ? JSON.stringify(opts.body) : undefined,
    cache: "no-store",
  });
  const data = await r.json().catch(() => ({}));
  if (r.status === 401 && ON_NAS) { location.replace("/login?next=/m"); throw new Error("Please log in."); }
  if (r.status === 401 && !opts.pairing) { forget(); throw new Error(data.error || "Not paired"); }
  if (!r.ok) throw new Error(data.error || `Error ${r.status}`);
  return data;
}

let toastTimer;
function toast(msg, ms = 3500) {
  const t = $("toast");
  t.textContent = msg; t.hidden = false;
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
  return new Date(+y, +m - 1, 1).toLocaleDateString("en-GB", { month: "long", year: "numeric" });
}
function plural(n, word) { return `${n.toLocaleString("en-GB")} ${word}${n === 1 ? "" : "s"}`; }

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

function forget() {
  state.key = null;
  localStorage.removeItem(KEY);
  showPair("This phone is no longer paired. Pair it again in ImageSorter on your PC: Settings → Phone.");
}

function showPair(error = "") {
  closeViewer(true);
  $("app").hidden = true;
  $("pair").hidden = false;
  $("pair-error").textContent = error;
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
  $("more").textContent = "Loading…";
  let r;
  try {
    r = await api(query(state.offset));
  } catch (e) {
    if (gen === state.gen) { $("more").textContent = e.message; state.loading = false; }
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
  $("more").textContent = state.done ? (state.items.length > 12 ? "That is all." : "") : "";
  if (!state.items.length) renderEmpty();
  else if (!state.done && $("more").getBoundingClientRect().top < innerHeight + 600) loadMore();
}

function renderCount(r) {
  const what = state.kind === "photo" ? "photo" : state.kind === "video" ? "video" : "item";
  const c = $("count");
  c.innerHTML = "";
  if (r.mode === "ranked") c.append(h("strong", {}, plural(r.total, "match")), r.weak ? " · nothing very close, these come nearest" : " · best first");
  else c.append(h("strong", {}, plural(r.total, what)), state.q || state.person || state.place || state.country || state.dates ? "" : " · newest first");
}

function renderEmpty() {
  const g = $("grid");
  if (state.q || state.person || state.place || state.country || state.kind || state.dates) {
    g.append(h("div", { class: "empty" }, h("strong", {}, "Nothing found"), "Try other words, or fewer filters."));
  } else {
    g.append(h("div", { class: "empty" }, h("strong", {}, "The library is empty"), "Add folders in ImageSorter on your PC."));
  }
}

function renderTiles(items, start) {
  const g = $("grid");
  items.forEach((it, i) => {
    if (state.mode === "timeline") {
      const m = monthOf(it);
      if (m !== state.lastMonth) { g.append(h("div", { class: "month" }, monthLabel(m))); state.lastMonth = m; }
    }
    const d = undated(it) ? null : parseLocal(it.taken);
    const label = [it.kind === "video" ? "Video" : "Photo",
      d ? d.toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric" }) : null,
      it.said ? `says “${it.said}”` : null].filter(Boolean).join(", ");
    g.append(h("button", { type: "button", class: `tile${it.online ? "" : " off"}`, "aria-label": label,
      onclick: () => openViewer(start + i) },
      it.thumb ? h("img", { src: withKey(`/thumb/${it.id}`), alt: "", loading: "lazy", decoding: "async" }) : null,
      it.kind === "video" ? h("span", { class: "badge" }, "▶ " + fmtDuration(it.duration)) : null,
      it.kind === "video" && it.at > 1 ? h("span", { class: "badge at" }, "at " + fmtDuration(it.at)) : null));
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
  if (state.album) s.append(chip(state.album.name, () => { state.album = null; }));
  if (state.dates) s.append(chip(datesLabel(state.dates), () => { state.dates = null; }));
  $("date-btn").classList.toggle("on", !!state.dates);
}

// -- the calendar: a month of days with a picture each, the years, and quick picks ---------------
const cal = { month: null, months: [], undated: 0, gen: 0 };
const pad2 = (n) => String(n).padStart(2, "0");
const isoDay = (d) => `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`;
const dayLabel = (iso, opts) => new Date(+iso.slice(0, 4), +iso.slice(5, 7) - 1, +iso.slice(8, 10) || 1).toLocaleDateString("en-GB", opts);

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
  const close = h("button", { type: "button", class: "icon-btn", "aria-label": "Close", onclick: closeCalendar },
    h("span", { "aria-hidden": "true" }, "×"));
  const quick = h("div", { class: "cal-quick" },
    h("button", { type: "button", class: "pill", onclick: () => pickDates(null) }, "All dates"),
    h("button", { type: "button", class: "pill", onclick: () => pickDates({ md: isoDay(new Date()).slice(5) }) }, "This day in other years"),
    cal.undated ? h("button", { type: "button", class: "pill", onclick: () => pickDates({ year: "unknown" }) }, `No date (${cal.undated.toLocaleString("en-GB")})`) : null);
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
      h("strong", {}, y.y), " ", h("span", { class: "sub" }, y.n.toLocaleString("en-GB")))));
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
  const tick = setInterval(() => { wait.textContent = `Thinking on your PC… ${Math.round((Date.now() - started) / 1000)} s`; }, 1000);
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
const lists = { people: null, places: null };
const nameFilter = () => $("q").value.trim().toLocaleLowerCase();
const matches = (...names) => { const f = nameFilter(); return !f || names.some((n) => n && n.toLocaleLowerCase().includes(f)); };
const noneFound = (v) => v.append(h("div", { class: "empty" }, h("strong", {}, `Nothing called “${$("q").value.trim()}”`),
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
    onclick: () => { state.person = { id: p.id, name: p.name || "Someone" }; state.place = state.country = state.album = null; show("library"); reload(); } },
    p.cover ? h("img", { src: withKey(`/face/${p.cover}`), alt: "", loading: "lazy" }) : h("span", { class: "noface" }),
    h("span", {}, p.name || "Not named"), h("small", {}, plural(p.items, "item")))));
  if (named.length) { v.append(h("h2", {}, "People"), grid(named)); }
  const others = nameFilter() ? [] : r.people.filter((p) => !p.name);
  if (others.length) {
    v.append(h("h2", {}, "Not named yet"), grid(others.slice(0, 60)));
    v.append(h("p", { class: "sub", style: "margin: 4px 16px" }, "Names are given in ImageSorter on your PC."));
  }
}

async function renderPlaces(cached = false) {
  const v = $("view-places");
  let r = cached && lists.places;
  if (!r) {
    v.innerHTML = "";
    try { r = lists.places = await api("/api/places"); } catch (e) { v.append(h("p", { class: "empty" }, e.message)); return; }
  }
  v.innerHTML = "";
  if (!r.countries.length) {
    v.append(h("div", { class: "empty" }, h("strong", {}, "No places yet"),
      "Places come from the location your phone or camera saved in each photo."));
    return;
  }
  const list = h("div", { class: "list" });
  for (const c of r.countries) {
    const towns = c.towns.filter((t) => matches(t.name, t.region, c.name));
    const hit = matches(c.name);
    if (!hit && !towns.length) continue;
    list.append(h("button", { type: "button", class: "row country",
      onclick: () => { state.country = { cc: c.cc, name: c.name }; state.place = state.person = state.album = null; show("library"); reload(); } },
      h("span", { class: "grow" }, c.name), h("span", { class: "n" }, c.count.toLocaleString("en-GB"))));
    for (const t of (nameFilter() ? towns : c.towns.slice(0, 12))) {
      list.append(h("button", { type: "button", class: "row town",
        onclick: () => { state.place = { id: t.id, name: t.name }; state.country = state.person = state.album = null; show("library"); reload(); } },
        h("span", { class: "grow" }, t.name, t.region ? h("small", {}, " · " + t.region) : null),
        h("span", { class: "n" }, t.count.toLocaleString("en-GB"))));
    }
  }
  if (!list.children.length) { noneFound(v); return; }
  v.append(h("h2", {}, nameFilter() ? `Places for “${$("q").value.trim()}”` : plural(r.with_gps, "item") + " with a place"), list);
}

async function renderAlbums(cached = false) {
  const v = $("view-albums");
  let r = cached && lists.albums;
  if (!r) {
    v.innerHTML = "";
    try { r = lists.albums = await api("/api/albums"); } catch (e) { v.append(h("p", { class: "empty" }, e.message)); return; }
  }
  v.innerHTML = "";
  const pick = (album) => { state.album = album; state.person = state.place = state.country = null; show("library"); reload(); };
  const list = h("div", { class: "list" });
  if (matches("Favourites")) {
    list.append(h("button", { type: "button", class: "row country", onclick: () => pick({ fav: true, name: "Favourites" }) },
      h("span", { class: "grow" }, "★ Favourites"), h("span", { class: "n" }, r.favorites.toLocaleString("en-GB"))));
  }
  for (const a of r.albums.filter((x) => matches(x.name))) {
    list.append(h("button", { type: "button", class: "row town", onclick: () => pick({ id: a.id, name: a.name }) },
      h("span", { class: "grow" }, a.name), h("span", { class: "n" }, a.count.toLocaleString("en-GB"))));
  }
  if (!list.children.length) { noneFound(v); return; }
  v.append(h("h2", {}, "Albums"), list,
    h("p", { class: "sub", style: "margin: 8px 16px" }, "Albums and favourites are made in ImageSorter on your PC."));
}

const PLACEHOLDER = { people: "Find a person", places: "Find a place", albums: "Find an album" };

function show(view, cached = false) {
  const was = state.view;
  state.view = view;
  if (view !== was) {
    // Leaving the library keeps its search; the box starts empty to find a name. Coming back puts the search back.
    $("q").value = view === "library" ? state.q : "";
    $("q").placeholder = PLACEHOLDER[view] || libraryPlaceholder();
    $("ask-btn").hidden = view !== "library" || !(state.me && state.me.ask);
  }
  for (const b of document.querySelectorAll(".tabs button")) {
    if (b.dataset.view === view) b.setAttribute("aria-current", "page"); else b.removeAttribute("aria-current");
  }
  for (const name of ["library", "people", "places", "albums"]) $(`view-${name}`).hidden = name !== view;
  if (view === "people") renderPeople(cached);
  if (view === "albums") renderAlbums(cached);
  if (view === "places") renderPlaces(cached);
  if (!cached) scrollTo(0, 0);
}
for (const b of document.querySelectorAll(".tabs button")) b.addEventListener("click", () => show(b.dataset.view));

// -- viewer ------------------------------------------------------------------------------------------
let viewing = -1;
let viewerGen = 0;

function openViewer(i) {
  if (viewing < 0) history.pushState({ viewer: true }, "");
  viewing = i;
  $("viewer").hidden = false;
  document.body.style.overflow = "hidden";
  fillViewer();
  if (i >= state.items.length - 6) loadMore();
}

function closeViewer(fromCode = false) {
  if (viewing < 0) return;
  viewing = -1;
  const v = $("viewer");
  v.hidden = true;
  $("v-stage").innerHTML = "";
  document.body.style.overflow = "";
  if (!fromCode && history.state && history.state.viewer) history.back();
}
$("v-close").addEventListener("click", () => closeViewer());
addEventListener("popstate", () => { if (viewing >= 0) closeViewer(true); });

async function fillViewer() {
  const it = state.items[viewing];
  const gen = ++viewerGen;
  const stage = $("v-stage"), info = $("v-info");
  stage.innerHTML = "";
  info.innerHTML = "";
  $("v-title").textContent = "";
  $("viewer").scrollTop = 0;
  if (it.thumb) stage.append(h("img", { src: withKey(`/thumb/${it.id}`), alt: "" }));
  let d;
  try { d = await api(`/api/media/${it.id}`); } catch (e) { info.append(h("p", { class: "warn" }, e.message)); return; }
  if (gen !== viewerGen) return;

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
      controls: true, playsinline: true, preload: "metadata" });
    if (it.at > 1) video.addEventListener("loadedmetadata", () => { video.currentTime = it.at; }, { once: true });
    video.addEventListener("error", () => toast("This phone cannot play this video format."));
    stage.append(video);
  } else {
    stage.append(h("img", { src: withKey(`/preview/${it.id}`), alt: d.understood ? d.understood.summary : "" }));
  }

  const dated = date && d.time_source && d.time_source !== "mtime";
  info.append(h("div", { class: "when" }, dated
    ? (d.time_source === "nearby" ? "About " : "") +
      date.toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long", year: "numeric" }) +
      (d.time_source === "filename_date" ? "" : ", " + date.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" }))
    : "No date"));
  if (d.place && d.place.cc) {
    const p = d.place;
    const where = p.city ? [p.city, p.area || p.region, p.country] : p.area ? [p.area, p.country] : [`Somewhere in ${p.region ? p.region + ", " : ""}${p.country}`];
    info.append(h("div", { class: "where" }, [...new Set(where.filter(Boolean))].join(", ") +
      (p.how === "gps" || p.manual ? "" : " (probably)")));
  }
  const people = d.faces.filter((f) => f.person && f.name && !f.hidden);
  if (people.length) {
    info.append(h("div", { class: "faces" }, people.map((f) => h("button", { type: "button", class: "chip",
      onclick: () => { closeViewer(); state.person = { id: f.person, name: f.name }; state.place = state.country = null; show("library"); reload(); } },
      h("img", { src: withKey(`/face/${f.face}`), alt: "" }), f.name))));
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
  if (path) info.append(h("div", { class: "file" }, path));
}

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
  const next = viewing + (dx < 0 ? 1 : -1);
  if (next >= 0 && next < state.items.length) {
    viewing = next;
    fillViewer();
    if (next >= state.items.length - 6) loadMore();
  }
}, { passive: true });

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
  $("q").placeholder = PLACEHOLDER[state.view] || libraryPlaceholder();
  $("ask-btn").hidden = state.view !== "library" || !state.me.ask;
  reload();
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
if (ON_NAS) start();
else if (!pairFromLink()) {
  if (state.key) start(); else showPair();
}
