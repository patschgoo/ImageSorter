"use strict";
// Dates: the date button and its calendar (a month with a picture on each day, a whole year at a
// glance, all years), the header above a picked day, month or year, and the date rail along the
// right edge of the library for jumping through the timeline. Uses the helpers in app.js.

const MONTH_NAMES = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const CAL = { open: false, tab: "days", month: null, year: null, pending: null, drag: null, rail: null };
const pad2 = (n) => String(n).padStart(2, "0");
const isoDay = (d) => `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`;
const dayDate = (s) => new Date(+s.slice(0, 4), +(s.slice(5, 7) || 1) - 1, +(s.slice(8, 10) || 1));
const calDay = (s, opts = { day: "numeric", month: "short", year: "numeric" }) => dayDate(s).toLocaleDateString(UI.locale, opts);
const DATE_FILTERS = ["from", "to", "md", "year"];

function hasDateFilter() {
  return DATE_FILTERS.some((k) => S.filters[k]);
}

// The filters other than dates, for counting by date.
function datesQuery(extra = {}) {
  const p = new URLSearchParams();
  for (const k of ["kind", "source", "person", "place", "area", "country", "bbox", "tag"]) if (S.filters[k]) p.set(k, S.filters[k]);
  for (const [k, v] of Object.entries(extra)) p.set(k, v);
  return api("GET", "/dates?" + p);
}

function countText(n, videos) {
  const photos = n - (videos || 0);
  return [photos ? plural(photos, "photo") : "", videos ? plural(videos, "video") : ""].filter(Boolean).join(", ") || "Nothing";
}

function dateLabel() {
  const f = S.filters;
  if (f.year === "unknown") return "No date";
  if (f.md) return `${calDay("2000-" + f.md, { day: "numeric", month: "short" })}, every year`;
  if (!f.from && !f.to) return "All dates";
  const a = f.from || f.to, b = f.to || f.from;
  if (a === b) {
    if (a.length === 4) return a;
    if (a.length === 7) return dayDate(a).toLocaleDateString(UI.locale, { month: "long", year: "numeric" });
    return calDay(a);
  }
  if (a.length === 10 && b.length === 10 && a.slice(0, 7) === b.slice(0, 7)) return `${+a.slice(8)}–${calDay(b)}`;
  return `${calDay(a)} – ${calDay(b)}`;
}

// Pick dates: {from, to} (a day, month or year each), {md: "12-24"}, {year: "unknown"} or nothing.
function setDates(d = {}) {
  for (const k of DATE_FILTERS) S.filters[k] = d[k] || "";
  renderDateButton();
  $("#main").scrollTop = 0;
  loadMore(true);
  if (CAL.open) renderCalendar();
}

function renderDateButton() {
  const btn = $("#date-btn");
  if (!btn) return;
  btn.replaceChildren(icon("calendar"), h("span", {}, dateLabel()), h("span", { class: "caret", "aria-hidden": "true" }, "▾"));
  btn.classList.toggle("on", hasDateFilter());
  btn.setAttribute("aria-expanded", String(CAL.open));
}

// ---------------------------------------------------------------------------
// The calendar
// ---------------------------------------------------------------------------
function toggleCalendar() {
  if (CAL.open) closeCalendar(); else openCalendar();
}

function openCalendar() {
  const f = S.filters;
  const picked = f.from || f.to;
  const newest = CAL.rail?.months[0]?.[0];
  CAL.month = picked && picked.length >= 7 ? picked.slice(0, 7) : newest || isoDay(new Date()).slice(0, 7);
  CAL.year = +(picked ? picked.slice(0, 4) : CAL.month.slice(0, 4));
  if (picked && picked.length === 4) CAL.tab = "year";
  CAL.pending = null;
  CAL.open = true;
  renderCalendar();
  renderDateButton();
  setTimeout(() => document.addEventListener("pointerdown", outsideCalendar, true));
  document.addEventListener("keydown", calendarKey, true);
}

function closeCalendar() {
  CAL.open = false;
  $("#cal-pop")?.remove();
  document.removeEventListener("pointerdown", outsideCalendar, true);
  document.removeEventListener("keydown", calendarKey, true);
  renderDateButton();
}

function outsideCalendar(e) {
  if (!e.target.closest("#cal-pop, #date-btn")) closeCalendar();
}

function calendarKey(e) {
  if (e.key === "Escape" && $("#dialog").hidden) { e.stopPropagation(); closeCalendar(); $("#date-btn").focus(); }
}

async function renderCalendar() {
  let pop = $("#cal-pop");
  if (!pop) {
    pop = h("div", { class: "cal-pop", id: "cal-pop", role: "dialog", "aria-label": "Pick dates" });
    $("#date-pick").append(pop);
  }
  const tabs = h("div", { class: "segmented cal-tabs", role: "tablist" },
    [["days", "Month"], ["year", "Year"], ["years", "All years"]].map(([key, label]) =>
      h("button", { type: "button", role: "tab", "aria-selected": String(CAL.tab === key), "aria-pressed": String(CAL.tab === key), onclick: () => { CAL.tab = key; renderCalendar(); } }, label)));
  const body = h("div", { class: "cal-body" }, h("p", { class: "sub" }, "Loading…"));
  const today = new Date();
  const md = isoDay(today).slice(5);
  const f = S.filters;
  const quick = (label, on, d) => h("button", { type: "button", class: "chip", "aria-pressed": String(on), onclick: () => setDates(d) }, label);
  const last30 = isoDay(new Date(today.getFullYear(), today.getMonth(), today.getDate() - 29));
  const undated = CAL.rail ? CAL.rail.undated : 0;
  const chips = h("div", { class: "cal-quick" },
    quick("All dates", !hasDateFilter(), {}),
    quick("This day in other years", f.md === md, { md }),
    quick("Last 30 days", f.from === last30 && f.to === isoDay(today), { from: last30, to: isoDay(today) }),
    undated ? quick(`No date (${fmtNum(undated)})`, f.year === "unknown", { year: "unknown" }) : null);
  pop.className = `cal-pop ${CAL.tab}`;
  const under = () => window.innerHeight - $("#date-btn").getBoundingClientRect().bottom - 20;
  const short = 520 - under();                           // a card above the photos can push the button far down
  if (short > 0) $("#main").scrollBy(0, Math.min(short, $("#date-btn").getBoundingClientRect().top - 12));
  const room = under();
  pop.style.maxHeight = `${Math.max(room, 300)}px`;      // scrolls inside when the window is low
  const full = h("button", { type: "button", class: "btn small icon cal-full-btn", title: "Fullscreen (F): more pictures per day", "aria-label": "Fullscreen", onclick: openFullCalendar }, icon("expand"));
  pop.replaceChildren(h("div", { class: "cal-top" }, tabs, full), body, chips);
  try {
    if (CAL.tab === "days") await calendarDays(body);
    else if (CAL.tab === "year") await calendarYear(body);
    else await calendarYears(body);
  } catch (e) { body.replaceChildren(h("p", { class: "warn" }, e.message)); }
}

function inPicked(day) {
  const f = S.filters;
  if (!f.from || !f.to) return false;
  return day >= f.from.padEnd(10, "-00") && day <= f.to.padEnd(10, "-99");
}

function pickDay(day) {
  // A second click makes a range from the first day to this one.
  if (CAL.pending && CAL.pending !== day) {
    const [a, b] = [CAL.pending, day].sort();
    CAL.pending = null;
    setDates({ from: a, to: b });
  } else {
    CAL.pending = day;
    setDates({ from: day, to: day });
  }
}

async function calendarDays(body) {
  const ym = CAL.month;
  const r = await datesQuery({ month: ym });
  if (CAL.month !== ym || !CAL.open) return;
  CAL.rail = CAL.rail || { months: r.months, undated: r.undated };
  const first = dayDate(ym + "-01");
  const len = new Date(first.getFullYear(), first.getMonth() + 1, 0).getDate();
  const lead = (first.getDay() + 6) % 7;
  const days = Object.values(r.days || {});
  const total = days.reduce((a, d) => a + d.n, 0), videos = days.reduce((a, d) => a + d.videos, 0);
  const move = (k) => { const d = new Date(first.getFullYear(), first.getMonth() + k, 1); CAL.month = isoDay(d).slice(0, 7); renderCalendar(); };
  const grid = h("div", { class: "cal-days", role: "grid" });
  for (const w of ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"]) grid.append(h("span", { class: "wd" }, w));
  for (let i = 0; i < lead; i++) grid.append(h("span", {}));
  for (let n = 1; n <= len; n++) {
    const day = `${ym}-${pad2(n)}`;
    const d = r.days?.[day];
    if (!d) { grid.append(h("span", { class: "day none" }, String(n))); continue; }
    grid.append(h("button", {
      type: "button", class: `day has${inPicked(day) ? " picked" : ""}`, "aria-label": `${calDay(day, { day: "numeric", month: "long", year: "numeric" })}: ${countText(d.n, d.videos)}`,
      onclick: () => pickDay(day),
    }, h("img", { src: thumbUrl(d.cover), alt: "", loading: "lazy" }), h("span", { class: "n" }, String(n)), h("span", { class: "c" }, fmtNum(d.n))));
  }
  body.replaceChildren(
    h("div", { class: "cal-head" },
      h("button", { type: "button", class: "btn small icon", "aria-label": "Month before", onclick: () => move(-1) }, icon("left")),
      h("div", { class: "cal-title" },
        h("button", { type: "button", class: "link strong", title: "The whole month", onclick: () => setDates({ from: ym, to: ym }) }, first.toLocaleDateString(UI.locale, { month: "long", year: "numeric" })),
        h("span", { class: "sub" }, total ? `${countText(total, videos)} on ${plural(days.length, "day")}` : "Nothing this month")),
      h("button", { type: "button", class: "btn small icon", "aria-label": "Month after", onclick: () => move(1) }, icon("right"))),
    grid,
    h("p", { class: "sub cal-help" }, "Click a day to see it. Click a second day for everything in between. Click the month for the whole month."));
}

async function calendarYear(body) {
  const year = CAL.year;
  const r = await datesQuery({ year: String(year) });
  if (CAL.year !== year || !CAL.open) return;
  const counts = r.year_days || {};
  const values = Object.values(counts).sort((a, b) => a - b);
  const level = (n) => !n ? 0 : values.length < 4 ? 4 : n <= values[Math.floor(values.length * 0.25)] ? 1
    : n <= values[Math.floor(values.length * 0.5)] ? 2 : n <= values[Math.floor(values.length * 0.8)] ? 3 : 4;
  const byMonth = Array(12).fill(0);
  for (const [d, n] of Object.entries(counts)) byMonth[+d.slice(5, 7) - 1] += n;
  const total = byMonth.reduce((a, b) => a + b, 0);
  const busiest = total ? MONTH_NAMES[byMonth.indexOf(Math.max(...byMonth))] : null;
  const years = [...new Set(r.months.map((m) => +m[0].slice(0, 4)))].sort((a, b) => a - b);
  const prev = years.filter((y) => y < year).pop(), next = years.find((y) => y > year);
  const months = h("div", { class: "cal-year" });
  for (let mi = 0; mi < 12; mi++) {
    const ym = `${year}-${pad2(mi + 1)}`;
    const cells = h("div", { class: "heat" });
    const lead = (new Date(year, mi, 1).getDay() + 6) % 7;
    const len = new Date(year, mi + 1, 0).getDate();
    for (let i = 0; i < lead; i++) cells.append(h("span", {}));
    for (let n = 1; n <= len; n++) {
      const day = `${ym}-${pad2(n)}`;
      const c = counts[day] || 0;
      const cell = h("span", {
        class: `cell l${level(c)}${inPicked(day) ? " picked" : ""}`, "data-day": day,
        title: `${calDay(day, { weekday: "short", day: "numeric", month: "short" })}: ${c ? plural(c, "item") : "nothing"}`,
      });
      cells.append(cell);
    }
    months.append(h("div", { class: "mini" },
      h("button", { type: "button", class: "link", onclick: () => setDates({ from: ym, to: ym }) }, MONTH_NAMES[mi].slice(0, 3),
        byMonth[mi] ? h("span", { class: "count" }, fmtNum(byMonth[mi])) : ""),
      cells));
  }
  // Drag across days for a range; a click without moving picks one day.
  months.addEventListener("pointerdown", (e) => {
    const c = e.target.closest(".cell[data-day]");
    if (!c) return;
    e.preventDefault();
    CAL.drag = { a: c.dataset.day, b: c.dataset.day };
    paintDrag(months);
  });
  months.addEventListener("pointerover", (e) => {
    const c = e.target.closest(".cell[data-day]");
    if (CAL.drag && c) { CAL.drag.b = c.dataset.day; paintDrag(months); }
  });
  const end = () => {
    if (!CAL.drag) return;
    const [a, b] = [CAL.drag.a, CAL.drag.b].sort();
    CAL.drag = null;
    CAL.pending = null;
    setDates({ from: a, to: b });
  };
  months.addEventListener("pointerup", end);
  months.addEventListener("pointerleave", () => { if (CAL.drag) end(); });
  body.replaceChildren(
    h("div", { class: "cal-head" },
      h("button", { type: "button", class: "btn small icon", "aria-label": "Year before", disabled: !prev, onclick: () => { CAL.year = prev; renderCalendar(); } }, icon("left")),
      h("div", { class: "cal-title" },
        h("button", { type: "button", class: "link strong", title: "The whole year", onclick: () => setDates({ from: String(year), to: String(year) }) }, String(year)),
        h("span", { class: "sub" }, total ? `${plural(total, "photo and video", "photos and videos")} · busiest: ${busiest}` : "Nothing this year")),
      h("button", { type: "button", class: "btn small icon", "aria-label": "Year after", disabled: !next, onclick: () => { CAL.year = next; renderCalendar(); } }, icon("right"))),
    months,
    h("div", { class: "cal-legend sub" }, "Drag across days to pick a range. Click a month for the whole month.",
      h("span", { class: "grow" }), "Fewer", [1, 2, 3, 4].map((l) => h("span", { class: `cell l${l}` })), "More"));
}

function paintDrag(root) {
  const [a, b] = [CAL.drag.a, CAL.drag.b].sort();
  root.querySelectorAll(".cell[data-day]").forEach((c) => c.classList.toggle("dragging", c.dataset.day >= a && c.dataset.day <= b));
}

async function calendarYears(body) {
  const r = await datesQuery();
  if (!CAL.open) return;
  const years = new Map();
  for (const [ym, n, v] of r.months) {
    const y = ym.slice(0, 4);
    const e = years.get(y) || { n: 0, v: 0 };
    e.n += n; e.v += v;
    years.set(y, e);
  }
  const max = Math.max(1, ...[...years.values()].map((e) => e.n));
  body.replaceChildren(
    h("div", { class: "cal-years" }, [...years.entries()].map(([y, e]) => h("button", {
      type: "button", class: `year${S.filters.from === y && S.filters.to === y ? " picked" : ""}`,
      onclick: () => setDates({ from: y, to: y }),
    }, h("strong", {}, y), h("span", { class: "sub" }, countText(e.n, e.v)), h("span", { class: "bar", style: `width:${Math.max(4, e.n / max * 100)}%` })))),
    years.size ? h("p", { class: "sub cal-help" }, "Click a year to see it, or open Year for the whole year at a glance.") : h("p", { class: "sub" }, "No dates yet."));
}

// ---------------------------------------------------------------------------
// The header above a picked day, month or year
// ---------------------------------------------------------------------------
async function renderDateHead() {
  const box = $("#date-head");
  const f = S.filters;
  // A trip's days are in its own header (Travel), with the way back.
  if (!hasDateFilter() || S.view !== "library" || S.scope?.kind === "trip") { box.hidden = true; box.innerHTML = ""; return; }
  const close = h("button", { type: "button", class: "btn small", onclick: () => setDates({}), "aria-label": "All dates" }, icon("close"), "All dates");
  const a = f.from || f.to, b = f.to || f.from;
  let title = dateLabel(), nav = null, extra = null;
  const count = h("span", { class: "sub" }, S.total !== undefined ? plural(S.total, "item") : "");
  if (f.year === "unknown") {
    title = "No date";
    extra = h("p", { class: "sub" }, "These files have only a file date, which is often the day they were copied, not when they were taken.");
  } else if (f.md) {
    title = `${calDay("2000-" + f.md, { day: "numeric", month: "long" })} in every year`;
  } else if (a && a === b) {
    let r = null;
    try { r = await datesQuery(a.length === 10 ? { around: a } : {}); } catch { /* the header still shows */ }
    if (S.filters.from !== f.from || S.filters.to !== f.to) return;   // picked again meanwhile
    let prev = null, next = null, label = (x) => x;
    if (a.length === 10) {
      title = calDay(a, { weekday: "long", day: "numeric", month: "long", year: "numeric" });
      prev = r?.prev; next = r?.next;
      label = (x) => calDay(x, { day: "numeric", month: "short", year: x.slice(0, 4) === a.slice(0, 4) ? undefined : "numeric" });
      if (r?.other_years?.length) {
        extra = h("p", { class: "other-years" }, `${calDay(a, { day: "numeric", month: "long" })} in other years: `,
          ...r.other_years.flatMap((o, i) => [i ? " · " : "", h("button", { type: "button", class: "link", onclick: () => setDates({ from: `${o.year}-${a.slice(5)}`, to: `${o.year}-${a.slice(5)}` }) },
            `${o.year} (${countText(o.n, o.videos)})`)]),
          " · ", h("button", { type: "button", class: "link", onclick: () => setDates({ md: a.slice(5) }) }, "All of them"));
      }
    } else if (r) {
      const unit = a.length;   // 7: months, 4: years
      const keys = [...new Set(r.months.map((m) => m[0].slice(0, unit)))].sort();
      prev = keys.filter((k) => k < a).pop() || null;
      next = keys.find((k) => k > a) || null;
      label = (x) => (unit === 7 ? dayDate(x).toLocaleDateString(UI.locale, { month: "short", year: "numeric" }) : x);
    }
    nav = h("div", { class: "tools" },
      h("button", { type: "button", class: "btn small", disabled: !prev, title: "The day before with pictures", onclick: () => setDates({ from: prev, to: prev }) }, icon("left"), prev ? label(prev) : "Earlier"),
      h("button", { type: "button", class: "btn small", disabled: !next, title: "The day after with pictures", onclick: () => setDates({ from: next, to: next }) }, next ? label(next) : "Later", icon("right")));
  }
  box.replaceChildren(
    h("span", { class: "pin" }, icon("calendar")),
    h("div", { class: "who" }, h("strong", {}, title), count, extra),
    h("div", { class: "tools" }, nav, close));
  box.hidden = false;
}

// ---------------------------------------------------------------------------
// The date rail: jump through the timeline without filtering it
// ---------------------------------------------------------------------------
async function refreshRail() {
  const rail = $("#rail");
  const f = S.filters;
  const show = S.view === "library" && S.mode !== "ranked" && !f.q && !S.similar && !hasDateFilter();
  if (!show) { rail.hidden = true; return; }
  try { CAL.rail = await datesQuery(); } catch { rail.hidden = true; return; }
  drawRail();
}

function railStops() {
  const r = CAL.rail;
  const stops = [];
  let at = 0;
  for (const [ym, n] of r.months) { stops.push({ key: ym, at, n }); at += n; }
  if (r.undated) { stops.push({ key: "none", at, n: r.undated }); at += r.undated; }
  return { stops, total: at };
}

function drawRail() {
  const rail = $("#rail");
  const r = CAL.rail;
  if (!r || r.months.length < 2) { rail.hidden = true; return; }
  rail.hidden = false;
  rail.style.top = `${Math.round($(".toolbar").getBoundingClientRect().bottom + 12)}px`;
  const { stops, total } = railStops();
  const H = rail.clientHeight || 400;
  rail.replaceChildren(h("div", { class: "track" }), h("div", { class: "now", id: "rail-now" }), h("div", { class: "bubble", id: "rail-bubble", hidden: true }));
  let lastY = -99;
  for (const s of stops) {
    const y = (s.at / total) * H;
    const year = s.key === "none" ? "No date" : s.key.slice(0, 4);
    const prev = stops[stops.indexOf(s) - 1];
    if (prev && (prev.key === "none" ? "No date" : prev.key.slice(0, 4)) === year) continue;
    if (y - lastY < 16) continue;
    lastY = y;
    rail.append(h("span", { class: "tick", style: `top:${y}px` }, year));
  }
  markRail();
}

function railAt(y) {
  const { stops, total } = railStops();
  const H = $("#rail").clientHeight;
  const want = Math.max(0, Math.min(1, y / H)) * total;
  let s = stops[0];
  for (const x of stops) { if (x.at <= want) s = x; else break; }
  return s;
}

function bindRail() {
  const rail = $("#rail");
  let dragging = false;
  const show = (e) => {
    const r = rail.getBoundingClientRect();
    const s = railAt(e.clientY - r.top);
    const b = $("#rail-bubble");
    if (!s || !b) return null;
    b.hidden = false;
    b.style.top = `${e.clientY - r.top}px`;
    b.textContent = monthLabel(s.key);
    return s;
  };
  rail.addEventListener("pointermove", (e) => { show(e); });
  rail.addEventListener("pointerleave", () => { if (!dragging) { const b = $("#rail-bubble"); if (b) b.hidden = true; } });
  rail.addEventListener("pointerdown", (e) => { dragging = true; rail.setPointerCapture(e.pointerId); show(e); });
  rail.addEventListener("pointerup", (e) => {
    if (!dragging) return;
    dragging = false;
    const s = show(e);
    const b = $("#rail-bubble");
    if (b) b.hidden = true;
    if (s) jumpTo(s.key);
  });
}

async function jumpTo(key) {
  const { stops } = railStops();
  const s = stops.find((x) => x.key === key);
  if (!s) return;
  const want = s.at + 1;
  const id = S.reqId;
  if (S.items.length < want) setBusy(true, `Going to ${monthLabel(key)}…`);
  while (S.items.length < want && !S.done && id === S.reqId) {
    if (S.inflight === S.reqId) { await new Promise((r) => setTimeout(r, 40)); continue; }
    await loadMore(false, { limit: Math.min(1000, want - S.items.length + 120) });
  }
  setBusy(false);
  renderResultLine();
  const sec = grid.querySelector(`section.month[data-key="${key}"]`);
  // Twice: once the page scrolls, the toolbar sticks to the top and the line under it moves up.
  for (let i = 0; sec && i < 2; i++) $("#main").scrollTop += sec.getBoundingClientRect().top - timelineTop() - 8;
}

// The top of the visible timeline: under the toolbar, which stays at the top.
function timelineTop() {
  const bar = $("#view-library .toolbar");
  return bar ? bar.getBoundingClientRect().bottom : $("#main").getBoundingClientRect().top;
}

// Where the timeline is now, as a mark on the rail.
function markRail() {
  const now = $("#rail-now");
  if (!now || $("#rail").hidden || !CAL.rail) return;
  const top = timelineTop() + 40;
  const secs = grid.querySelectorAll("section.month[data-key]");
  let key = null;
  for (const sec of secs) { if (sec.getBoundingClientRect().bottom > top) { key = sec.dataset.key; break; } }
  const { stops, total } = railStops();
  const s = stops.find((x) => x.key === key);
  if (!s) { now.hidden = true; return; }
  now.hidden = false;
  now.style.top = `${(s.at / total) * $("#rail").clientHeight}px`;
  now.title = monthLabel(key);
}

let railFrame = 0;
$("#main").addEventListener("scroll", () => {
  if (railFrame) return;
  railFrame = requestAnimationFrame(() => { railFrame = 0; markRail(); });
}, { passive: true });
window.addEventListener("resize", () => { if (CAL.rail && !$("#rail").hidden) drawRail(); });
$("#date-btn").addEventListener("click", toggleCalendar);
bindRail();
renderDateButton();
