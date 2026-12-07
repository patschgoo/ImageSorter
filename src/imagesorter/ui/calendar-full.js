"use strict";
// The calendar in fullscreen: a whole month on the screen with up to 12 pictures on each day, a day
// with all its pictures by the hour, and a year of months with a picture on each day. Opened from the
// calendar (the button at its top right, or F). Uses calendar.js and app.js.

const PER_KEY = "imagesorter.calendar.per";
const PER_SHAPES = { 1: [1, 1], 6: [3, 2], 12: [4, 3] };   // pictures per day: columns × rows
const FULL = { open: false, tab: "month", month: null, year: null, day: null, per: 6, gen: 0, cache: null };
try { FULL.per = PER_SHAPES[+localStorage.getItem(PER_KEY)] ? +localStorage.getItem(PER_KEY) : 6; } catch { /* private mode */ }

function openFullCalendar() {
  const f = S.filters;
  const picked = f.from && f.from === f.to && f.from.length === 10 ? f.from : null;
  FULL.month = CAL.month || (picked ? picked.slice(0, 7) : isoDay(new Date()).slice(0, 7));
  FULL.year = CAL.year || +FULL.month.slice(0, 4);
  FULL.tab = CAL.tab === "year" || CAL.tab === "years" ? "year" : "month";
  FULL.day = null;
  FULL.fresh = true;
  if (CAL.open) closeCalendar();
  let box = $("#cal-full");
  if (!box) {
    box = h("div", { class: "cal-full", id: "cal-full", role: "dialog", "aria-modal": "true", "aria-label": "Calendar" });
    document.body.append(box);
  }
  box.hidden = false;
  FULL.open = true;
  document.addEventListener("keydown", fullKey, true);
  renderFull();
}

function closeFullCalendar() {
  FULL.open = false;
  FULL.gen++;
  $("#cal-full")?.remove();
  document.removeEventListener("keydown", fullKey, true);
  $("#date-btn")?.focus();
}

function fullKey(e) {
  if (!$("#dialog").hidden || S.viewer >= 0 || e.target.closest?.("input, textarea, select")) return;
  const k = e.key;
  if (k === "Escape") {
    if (FULL.tab === "day") showFullMonth(FULL.day.slice(0, 7)); else closeFullCalendar();
  } else if (k === "ArrowLeft" || k === "ArrowRight") {
    const b = $(`#cal-full [data-go="${k === "ArrowLeft" ? "prev" : "next"}"]`);
    if (!b || b.disabled) return;
    b.click();
  } else if (k === "f" || k === "F") {
    closeFullCalendar();
  } else return;
  e.preventDefault();
  e.stopPropagation();
}

function showFullMonth(ym) { FULL.tab = "month"; FULL.month = ym; renderFull(); }
function showFullDay(day) { FULL.tab = "day"; FULL.day = day; FULL.month = day.slice(0, 7); renderFull(); }

// The month's days, kept while moving between a month and its days.
async function fullMonthDays(ym) {
  const key = `${ym}|${FULL.per}|${datesQueryKey()}`;
  if (FULL.cache?.key === key) return FULL.cache.r;
  const r = await datesQuery({ month: ym, per: String(FULL.per) });
  FULL.cache = { key, r };
  CAL.rail = CAL.rail || { months: r.months, undated: r.undated };
  return r;
}

function datesQueryKey() {
  return ["kind", "source", "person", "place", "area", "country", "bbox", "tag"].map((k) => S.filters[k] || "").join("|");
}

async function renderFull() {
  const box = $("#cal-full");
  if (!box) return;
  const gen = ++FULL.gen;
  box.setAttribute("aria-busy", "true");
  try {
    if (FULL.tab === "day") await fullDay(box, gen);
    else if (FULL.tab === "year") await fullYear(box, gen);
    else await fullMonth(box, gen);
  } catch (e) {
    if (gen === FULL.gen) box.replaceChildren(fullHead(h("strong", {}, "Calendar"), null, []), h("p", { class: "warn cal-full-note" }, e.message));
  }
  box.removeAttribute("aria-busy");
}

// The bar at the top: arrows or a way back, the title, then the tools; the last one leaves fullscreen.
function fullHead(lead, title, tools) {
  const exit = h("button", { type: "button", class: "btn icon-only", title: "Exit fullscreen", "aria-label": "Exit fullscreen", onclick: closeFullCalendar }, icon("shrink"));
  return h("header", { class: "cal-full-head" }, lead, title, h("span", { class: "grow" }), ...tools, exit);
}

function fullArrows(prev, next, labels) {
  return h("div", { class: "cal-full-arrows" },
    h("button", { type: "button", class: "btn icon-only", "data-go": "prev", "aria-label": labels[0], disabled: !prev, onclick: prev }, icon("left")),
    h("button", { type: "button", class: "btn icon-only", "data-go": "next", "aria-label": labels[1], disabled: !next, onclick: next }, icon("right")));
}

function fullTabs() {
  return h("div", { class: "segmented", role: "group", "aria-label": "Show" },
    [["month", "Month"], ["year", "Year"]].map(([key, label]) => h("button", {
      type: "button", "aria-pressed": String(FULL.tab === key),
      onclick: () => { if (FULL.tab !== key) { FULL.tab = key; if (key === "year") FULL.year = +FULL.month.slice(0, 4); renderFull(); } },
    }, label)));
}

function fullTitle(main, sub, onclick, hint) {
  return h("div", { class: "cal-full-title" },
    onclick ? h("button", { type: "button", class: "link strong", title: hint, onclick }, main) : h("strong", {}, main),
    h("span", { class: "sub" }, sub));
}

// Show a day, month or year in the library and leave fullscreen.
function fullToLibrary(d) {
  closeFullCalendar();
  if (S.view !== "library") showView("library");
  setDates(d);
}

// Fewer pictures than places: as few columns as fit them in the rows they need, the last one wider
// so no place is left empty (5 in four columns: three, then two with the last one twice as wide).
function mosaicFit(k, cols) {
  const rows = Math.max(1, Math.ceil(k / cols));
  const c = Math.max(1, Math.ceil(k / rows));
  return { cols: c, span: c * rows - k + 1 };
}

// ---------------------------------------------------------------------------
// A month: every day with up to 1, 6 or 12 of its pictures
// ---------------------------------------------------------------------------
async function fullMonth(box, gen) {
  const ym = FULL.month;
  const r = await fullMonthDays(ym);
  if (gen !== FULL.gen) return;
  const keys = r.months.map((m) => m[0]);
  if (FULL.fresh) {
    // Opened on a month without pictures: the nearest one before it that has some.
    FULL.fresh = false;
    const near = keys.find((k) => k <= ym) || keys[0];
    if (near && near !== ym) { FULL.month = near; return fullMonth(box, gen); }
  }
  const first = dayDate(ym + "-01");
  const len = new Date(first.getFullYear(), first.getMonth() + 1, 0).getDate();
  const days = Object.values(r.days || {});
  const total = days.reduce((a, d) => a + d.n, 0), videos = days.reduce((a, d) => a + d.videos, 0);
  // The arrows go to the month before or after that has pictures.
  const older = keys.find((k) => k < ym), newer = [...keys].reverse().find((k) => k > ym);
  const [cols, rows] = PER_SHAPES[FULL.per];
  const per = h("div", { class: "segmented small", role: "group", "aria-label": "Pictures per day" },
    Object.keys(PER_SHAPES).map((n) => h("button", {
      type: "button", "aria-pressed": String(+n === FULL.per),
      onclick: () => { FULL.per = +n; try { localStorage.setItem(PER_KEY, n); } catch { /* fine */ } renderFull(); },
    }, n)));
  const md = isoDay(new Date()).slice(5);
  const head = fullHead(
    fullArrows(older && (() => showFullMonth(older)), newer && (() => showFullMonth(newer)), ["Older month with pictures", "Newer month with pictures"]),
    fullTitle(first.toLocaleDateString(UI.locale, { month: "long", year: "numeric" }),
      total ? `${countText(total, videos)} · ${plural(days.length, "day")}` : "Nothing this month"),
    [fullTabs(), h("span", { class: "sub cal-full-label" }, "Pictures per day"), per,
      h("button", { type: "button", class: "chip", onclick: () => fullToLibrary({ md }) }, "This day in other years"),
      h("button", { type: "button", class: "btn small", onclick: () => fullToLibrary({ from: ym, to: ym }) }, "Whole month in library")]);
  const weeks = Math.ceil(((first.getDay() + 6) % 7 + len) / 7);
  const grid = h("div", { class: "cal-full-month", style: `grid-template-rows: auto repeat(${weeks}, minmax(0, 1fr))` });
  for (const w of ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"]) grid.append(h("span", { class: "wd" }, w));
  for (let i = 0; i < (first.getDay() + 6) % 7; i++) grid.append(h("span", {}));
  for (let n = 1; n <= len; n++) {
    const day = `${ym}-${pad2(n)}`;
    const d = r.days?.[day];
    if (!d) { grid.append(h("span", { class: "day none" }, String(n))); continue; }
    const pics = (d.covers || [d.cover]).slice(0, cols * rows);
    const more = d.n - pics.length;
    const fit = mosaicFit(pics.length, cols);
    const mosaic = h("span", { class: "mosaic", style: `grid-template-columns: repeat(${fit.cols}, 1fr)` },
      pics.map((id, i) => h("span", { class: "pic", style: i === pics.length - 1 && fit.span > 1 ? `grid-column: span ${fit.span}` : null },
        h("img", { src: thumbUrl(id), alt: "", loading: "lazy", decoding: "async" }),
        more > 0 && i === pics.length - 1 ? h("span", { class: "more" }, `+${fmtNum(more + 1)}`) : null)));
    grid.append(h("button", {
      type: "button", class: `day has${inPicked(day) ? " picked" : ""}`,
      "aria-label": `${calDay(day, { day: "numeric", month: "long", year: "numeric" })}: ${countText(d.n, d.videos)}`,
      onclick: () => showFullDay(day),
    }, mosaic, h("span", { class: "n" }, String(n)), h("span", { class: "c" }, fmtNum(d.n))));
  }
  box.replaceChildren(head, grid,
    h("p", { class: "sub cal-full-foot" }, "Click a day to open it. ← → the month before or after with pictures, Esc closes."));
}

// ---------------------------------------------------------------------------
// A day: all its pictures by the hour, the month's days along the top
// ---------------------------------------------------------------------------
async function fullDay(box, gen) {
  const day = FULL.day;
  const q = queryParams({ offset: 0, limit: 1000 });
  for (const k of DATE_FILTERS) q.delete(k);
  q.delete("q");
  q.set("from", day); q.set("to", day);
  const [r, list, around] = await Promise.all([fullMonthDays(day.slice(0, 7)), api("GET", "/media?" + q), datesQuery({ around: day })]);
  if (gen !== FULL.gen) return;
  const items = [...list.items].sort((a, b) => (a.taken || "").localeCompare(b.taken || ""));
  const videos = items.filter((it) => it.kind === "video").length;
  const short = (x) => calDay(x, { day: "numeric", month: "short", year: x.slice(0, 4) === day.slice(0, 4) ? undefined : "numeric" });
  const prev = around.prev, next = around.next;
  const head = fullHead(
    h("button", { type: "button", class: "btn small", onclick: () => showFullMonth(day.slice(0, 7)) }, icon("left"),
      dayDate(day).toLocaleDateString(UI.locale, { month: "long", year: "numeric" })),
    fullTitle(calDay(day, { weekday: "long", day: "numeric", month: "long", year: "numeric" }),
      list.total > items.length ? `${countText(list.total, videos)} · the first ${fmtNum(items.length)}` : countText(items.length, videos)),
    [h("button", { type: "button", class: "btn small", "data-go": "prev", disabled: !prev, title: "The day before with pictures", onclick: () => showFullDay(prev) }, icon("left"), prev ? short(prev) : "Earlier"),
      h("button", { type: "button", class: "btn small", "data-go": "next", disabled: !next, title: "The day after with pictures", onclick: () => showFullDay(next) }, next ? short(next) : "Later", icon("right")),
      h("button", { type: "button", class: "btn small primary", onclick: () => fullToLibrary({ from: day, to: day }) }, "Show in library")]);
  const strip = h("nav", { class: "cal-full-strip", "aria-label": "Days with pictures" },
    Object.entries(r.days || {}).sort(([a], [b]) => a.localeCompare(b)).map(([d, e]) => h("button", {
      type: "button", class: d === day ? "on" : "", "aria-current": d === day ? "date" : null,
      "aria-label": `${calDay(d, { day: "numeric", month: "long" })}: ${countText(e.n, e.videos)}`, onclick: () => showFullDay(d),
    }, h("img", { src: thumbUrl(e.cover), alt: "", loading: "lazy" }), h("span", { class: "n" }, String(+d.slice(8))))));
  const main = h("div", { class: "cal-full-day" });
  let hour = null, tiles = null;
  for (const it of items) {
    const hh = (it.taken || "").slice(11, 13) || "00";
    if (hh !== hour) {
      hour = hh;
      tiles = h("div", { class: "tiles" });
      const n = items.filter((x) => ((x.taken || "").slice(11, 13) || "00") === hh).length;
      main.append(h("section", {}, h("h2", {}, `${hh}:00 `, h("span", { class: "sub" }, `· ${plural(n, "item")}`)), tiles));
    }
    tiles.append(h("button", {
      type: "button", class: "pic", "aria-label": `${tr(it.kind === "video" ? "Video" : "Photo")} ${(it.taken || "").slice(11, 16)}`,
      onclick: () => fullOpenPicture(day, it.id),
    }, it.thumb ? h("img", { src: thumbUrl(it.id), alt: "", loading: "lazy", decoding: "async" }) : icon(it.kind === "video" ? "video" : "photo"),
      it.kind === "video" ? h("span", { class: "dur" }, icon("play"), it.duration ? fmtDuration(it.duration) : "") : null));
  }
  if (!items.length) main.append(h("p", { class: "sub" }, "Nothing on this day."));
  box.replaceChildren(head, strip, main,
    h("p", { class: "sub cal-full-foot" }, "Click a picture to open it. ← → the day before or after with pictures."));
  strip.querySelector(".on")?.scrollIntoView({ inline: "center", block: "nearest" });
}

// The viewer opens over the fullscreen calendar, with the library behind showing that day.
async function fullOpenPicture(day, id) {
  if (S.view !== "library") showView("library");
  for (const k of DATE_FILTERS) S.filters[k] = "";
  S.filters.from = S.filters.to = day;
  renderDateButton();
  $("#main").scrollTop = 0;
  await loadMore(true, { limit: 1000 });
  const i = S.items.findIndex((x) => x.id === id);
  if (i >= 0) openViewer(i);
}

// ---------------------------------------------------------------------------
// A year: twelve months, a picture on each day
// ---------------------------------------------------------------------------
async function fullYear(box, gen) {
  const year = FULL.year;
  const r = await datesQuery({ year: String(year), covers: "1" });
  if (gen !== FULL.gen) return;
  const counts = r.year_days || {}, covers = r.year_covers || {};
  const byMonth = Array(12).fill(0);
  for (const [d, n] of Object.entries(counts)) byMonth[+d.slice(5, 7) - 1] += n;
  const total = byMonth.reduce((a, b) => a + b, 0);
  const busiest = total ? MONTH_NAMES[byMonth.indexOf(Math.max(...byMonth))] : null;
  const years = [...new Set(r.months.map((m) => +m[0].slice(0, 4)))].sort((a, b) => a - b);
  const prev = years.filter((y) => y < year).pop(), next = years.find((y) => y > year);
  const go = (y) => y && (() => { FULL.year = y; renderFull(); });
  const head = fullHead(
    fullArrows(go(prev), go(next), ["Year before", "Year after"]),
    fullTitle(String(year), total ? `${plural(total, "photo and video", "photos and videos")} · busiest: ${busiest}` : "Nothing this year",
      () => fullToLibrary({ from: String(year), to: String(year) }), "The whole year"),
    [fullTabs()]);
  const months = h("div", { class: "cal-full-year" });
  for (let mi = 0; mi < 12; mi++) {
    const ym = `${year}-${pad2(mi + 1)}`;
    const cells = h("div", { class: "days" });
    for (let i = 0; i < (new Date(year, mi, 1).getDay() + 6) % 7; i++) cells.append(h("span", {}));
    for (let n = 1, len = new Date(year, mi + 1, 0).getDate(); n <= len; n++) {
      const day = `${ym}-${pad2(n)}`;
      cells.append(covers[day]
        ? h("button", { type: "button", class: "d", "aria-label": `${calDay(day, { day: "numeric", month: "long" })}: ${plural(counts[day], "item")}`, onclick: () => showFullDay(day) },
          h("img", { src: thumbUrl(covers[day]), alt: "", loading: "lazy", decoding: "async" }))
        : h("span", { class: "d none" }));
    }
    months.append(h("section", { class: "m" },
      h("button", { type: "button", class: "link", onclick: () => showFullMonth(ym) },
        dayDate(ym + "-01").toLocaleDateString(UI.locale, { month: "long" }), byMonth[mi] ? h("span", { class: "count" }, fmtNum(byMonth[mi])) : ""),
      cells));
  }
  box.replaceChildren(head, months,
    h("p", { class: "sub cal-full-foot" }, "Click a month or a day to open it. ← → change the year, Esc closes."));
}

// The way in: a button at the top right of the calendar, and F while it is open.
document.addEventListener("keydown", (e) => {
  if ((e.key === "f" || e.key === "F") && CAL.open && !FULL.open && !e.target.closest?.("input, textarea") && $("#dialog").hidden) {
    e.preventDefault();
    openFullCalendar();
  }
});
