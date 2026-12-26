"use strict";

// Errors are kept so the app's self-check (ImageSorter.exe --check) can report them.
window.__errors = [];
window.addEventListener("error", (e) => window.__errors.push(String(e.message || e)));
window.addEventListener("unhandledrejection", (e) => window.__errors.push(String(e.reason || e)));

// ---------------------------------------------------------------------------
// Basics
// ---------------------------------------------------------------------------
const TOKEN = (() => {
  const fromUrl = new URLSearchParams(location.search).get("t");
  if (fromUrl) {
    sessionStorage.setItem("t", fromUrl);
    history.replaceState(null, "", "/" + location.hash);
  }
  return fromUrl || sessionStorage.getItem("t") || "";
})();

const $ = (sel, el = document) => el.querySelector(sel);

function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "html") el.innerHTML = v;
    else el.setAttribute(k, v === true ? "" : (k === "title" || k === "aria-label" || k === "placeholder") ? tr(String(v)) : String(v));
  }
  for (const c of children.flat()) {
    if (c === null || c === undefined || c === false) continue;
    el.append(c instanceof Node ? c : document.createTextNode(typeof c === "string" ? tr(c) : String(c)));
  }
  return el;
}

function icon(name) {
  const paths = {
    photo: '<rect x="3" y="5" width="18" height="14" rx="2.5"/><circle cx="9" cy="10" r="1.8"/><path d="m4 17 5-5 4 4 2.5-2.5L20 17"/>',
    video: '<rect x="3" y="6" width="13" height="12" rx="2.5"/><path d="m16 10 5-3v10l-5-3z"/>',
    play: '<path d="M8 5v14l11-7z" style="fill:currentColor;stroke:none"/>',
    folder: '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
    drive: '<rect x="3" y="7" width="18" height="10" rx="2.5"/><path d="M7 12h.01M11 12h6"/>',
    close: '<path d="M6 6l12 12M18 6 6 18"/>',
    left: '<path d="m15 5-7 7 7 7"/>',
    right: '<path d="m9 5 7 7-7 7"/>',
    plus: '<path d="M12 5v14M5 12h14"/>',
    map: '<path d="M9 4 3 6v14l6-2 6 2 6-2V4l-6 2z"/><path d="M9 4v14M15 6v14"/>',
    trip: '<rect x="3.5" y="7" width="17" height="12.5" rx="2.5"/><path d="M9 7V5.5A1.5 1.5 0 0 1 10.5 4h3A1.5 1.5 0 0 1 15 5.5V7M8 7v12.5M16 7v12.5"/>',
    pin: '<path d="M12 21s-6.5-6.1-6.5-11.2a6.5 6.5 0 0 1 13 0C18.5 14.9 12 21 12 21z"/><circle cx="12" cy="9.8" r="2.4"/>',
    open: '<path d="M14 4h6v6M20 4l-9 9"/><path d="M19 14v4a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2h4"/>',
    search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
    similar: '<rect x="3" y="3" width="8" height="8" rx="2"/><rect x="13" y="13" width="8" height="8" rx="2"/><path d="M15 3h4a2 2 0 0 1 2 2v4M3 15v4a2 2 0 0 0 2 2h4"/>',
    spark: '<path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z"/><path d="M19 15l.8 2.2L22 18l-2.2.8L19 21l-.8-2.2L16 18l2.2-.8z"/>',
    sound: '<path d="M4 10v4M8 7v10M12 4v16M16 8v8M20 11v2" style="stroke:currentColor;fill:none;stroke-width:2.4"/>',
    calendar: '<rect x="3.5" y="5" width="17" height="15" rx="2.5"/><path d="M3.5 10h17M8 3v4M16 3v4"/>',
    copy: '<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2"/>',
    star: '<path d="m12 3.5 2.6 5.3 5.9.9-4.3 4.1 1 5.8L12 16.9l-5.2 2.7 1-5.8-4.3-4.1 5.9-.9z"/>',
    starOn: '<path d="m12 3.5 2.6 5.3 5.9.9-4.3 4.1 1 5.8L12 16.9l-5.2 2.7 1-5.8-4.3-4.1 5.9-.9z" style="fill:currentColor"/>',
    album: '<rect x="4" y="6" width="16" height="14" rx="2.5"/><path d="M7 3.5h10M4 15l4.5-4 4 3.5 2.5-2 5 3.5"/>',
    check: '<path d="m5 12.5 4.5 4.5L19 7.5"/>',
    help: '<circle cx="12" cy="12" r="9"/><path d="M9.6 9.3a2.5 2.5 0 0 1 4.8 1c0 1.7-2.4 2.2-2.4 3.7M12 17.2h.01"/>',
    tidy: '<path d="M4 20h16M7 20l1-9h8l1 9M10 11V5.5a2 2 0 0 1 4 0V11"/>',
    download: '<path d="M12 4v11M7 10l5 5 5-5M5 20h14"/>',
    bin: '<path d="M4 7h16M9 7V4.5h6V7M6.5 7l1 12.5h9l1-12.5M10 11v5M14 11v5"/>',
    undo: '<path d="M9 14 4 9l5-5"/><path d="M4 9h10.5a5.5 5.5 0 0 1 0 11H11"/>',
    grid: '<rect x="4" y="4" width="7" height="7" rx="1.5"/><rect x="13" y="4" width="7" height="7" rx="1.5"/><rect x="4" y="13" width="7" height="7" rx="1.5"/><rect x="13" y="13" width="7" height="7" rx="1.5"/>',
    layers: '<path d="m12 4 8.5 4.5L12 13 3.5 8.5z"/><path d="m3.5 12.5 8.5 4.5 8.5-4.5"/><path d="m3.5 16.5 8.5 4.5 8.5-4.5"/>',
    expand: '<path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/>',
    shrink: '<path d="M9 4v5H4M15 4v5h5M9 20v-5H4M15 20v-5h5"/>',
    sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2.5v2M12 19.5v2M2.5 12h2M19.5 12h2M5.3 5.3l1.4 1.4M17.3 17.3l1.4 1.4M5.3 18.7l1.4-1.4M17.3 6.7l1.4-1.4"/>',
  };
  const span = document.createElement("span");
  span.innerHTML = `<svg viewBox="0 0 24 24" aria-hidden="true">${paths[name] || ""}</svg>`;
  return span.firstChild;
}

async function api(method, path, body) {
  const res = await fetch("/api" + path, {
    method,
    headers: { "X-Token": TOKEN, ...(body ? { "Content-Type": "application/json" } : {}) },
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (res.status === 401 && !TOKEN) { location.replace("/login"); throw new Error("Please log in."); }   // on a NAS
  if (!res.ok) throw new Error(data.error || `Request failed (${res.status})`);
  return data;
}

const withToken = (url) => `${url}${url.includes("?") ? "&" : "?"}t=${encodeURIComponent(TOKEN)}`;
const thumbUrl = (id) => withToken(`/thumb/${id}`);
const frameUrl = (id, t) => withToken(`/frame/${id}?at=${t}`);  // "t" is the token
const tileImageUrl = (it) => (it.kind === "video" && it.at > 0 ? frameUrl(it.id, it.at) : thumbUrl(it.id));

const nf = new Intl.NumberFormat(UI.locale);
const fmtNum = (n) => nf.format(n || 0);
const plural = (n, word, many) => `${fmtNum(n)} ${nounFor(n, word, many)}`;

function parseLocal(iso) {
  if (!iso) return null;
  const m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})/.exec(iso);
  return m ? new Date(+m[1], +m[2] - 1, +m[3], +m[4], +m[5], +m[6]) : null;
}
function fmtDuration(s) {
  if (!s && s !== 0) return "";
  s = Math.round(s);
  const hh = Math.floor(s / 3600), mm = Math.floor((s % 3600) / 60), ss = s % 60;
  return hh ? `${hh}:${String(mm).padStart(2, "0")}:${String(ss).padStart(2, "0")}` : `${mm}:${String(ss).padStart(2, "0")}`;
}
function fmtSize(b) {
  return b >= 1e9 ? `${fmtDec(b / 1e9, 1)} GB` : `${Math.round(b / 1e6)} MB`;
}
// "about 3 min", for times left and download estimates.
function fmtWait(sec) {
  if (sec == null || !isFinite(sec)) return "";
  if (sec < 45) return "less than a minute";
  if (sec < 90) return "about 1 min";
  if (sec < 3600) return `about ${Math.round(sec / 60)} min`;
  const hrs = sec / 3600;
  return `about ${hrs < 10 ? fmtDec(hrs, 1).replace(/[.,]0$/, "") : Math.round(hrs)} h`;
}
// Progress of a model download: "42% · 210 MB of 504 MB · 6.1 MB/s · about 1 min left".
function dlText(dl) {
  const pct = dl.total ? Math.round((100 * dl.done) / dl.total) : 0;
  const parts = [`${pct}%`, `${fmtSize(dl.done)} of ${fmtSize(dl.total)}`];
  if (dl.rate) parts.push(`${fmtDec(dl.rate / 1e6, dl.rate < 1e7 ? 1 : 0)} MB/s`);
  if (dl.eta_s != null && dl.rate) parts.push(`${fmtWait(dl.eta_s)} left`);
  return parts.join(" · ");
}

// 1.5 in English, 1,5 in German.
function fmtDec(x, digits) {
  return x.toLocaleString(UI.locale, { minimumFractionDigits: digits, maximumFractionDigits: digits, useGrouping: false });
}
function fmtBytes(b) {
  if (!b) return "";
  const u = ["B", "KB", "MB", "GB", "TB"];
  let i = 0;
  while (b >= 1000 && i < u.length - 1) { b /= 1000; i++; }
  return `${b.toLocaleString(UI.locale, { maximumFractionDigits: b < 10 && i ? 1 : 0, minimumFractionDigits: b < 10 && i ? 1 : 0 })} ${u[i]}`;
}
function timeAgo(ts) {
  if (!ts) return "never";
  const s = Date.now() / 1000 - ts;
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return new Date(ts * 1000).toLocaleDateString(UI.locale, { day: "numeric", month: "short", year: "numeric" });
}

const SOURCES = {
  camera: { label: "Camera", color: "#7FDCA5" },
  whatsapp: { label: "WhatsApp", color: "#25D366" },
  telegram: { label: "Telegram", color: "#2AABEE" },
  signal: { label: "Signal", color: "#3A76F0" },
  messenger: { label: "Messenger", color: "#A259FF" },
  instagram: { label: "Instagram", color: "#E1306C" },
  snapchat: { label: "Snapchat", color: "#FFFC00" },
  viber: { label: "Viber", color: "#7360F2" },
  wechat: { label: "WeChat", color: "#09B83E" },
  discord: { label: "Discord", color: "#5865F2" },
  threema: { label: "Threema", color: "#3FE669" },
  screenshot: { label: "Screenshots", color: "#9AA3B2" },
  screen_recording: { label: "Screen recordings", color: "#9AA3B2" },
  download: { label: "Downloads", color: "#C9A26B" },
  sticker: { label: "Stickers", color: "#F5A524" },
  unknown: { label: "Other", color: "#5A6272" },
};
// What a file is (stages/origin.py), next to where it came from.
const MADE = {
  camera: { label: "Camera photos", one: "Taken with a camera" },
  screenshot: { label: "Screenshots", one: "Screenshot" },
  screen_recording: { label: "Screen recordings", one: "Screen recording" },
  download: { label: "From the internet", one: "From the internet (downloaded, saved or forwarded)" },
};
const sourceLabel = (s) => (SOURCES[s || "unknown"] || { label: s }).label;
const MESSAGING = new Set(["whatsapp", "telegram", "signal", "messenger", "instagram", "snapchat", "viber", "wechat", "discord", "threema"]);

const TIME_NOTES = {
  exif: "Date from the camera",
  quicktime: "Date from the video file",
  xmp: "Date saved by an editing app",
  quicktime_utc: "Date from the video file (time zone guessed)",
  filename: "Date from the file name",
  filename_utc: "Date from the file name (UTC, converted)",
  "filename_date+mtime": "Day from the file name, time from the file date",
  filename_date: "Only the day is known (from the file name)",
  other_tag: "Date from the file",
  mtime: "File date only (may be when it was copied)",
  nearby: "Worked out from the photos taken just before and after it",
};

function toast(msg, ms = 3500) {
  const t = $("#toast");
  t.textContent = tr(msg);
  t.hidden = false;
  clearTimeout(toast._t);
  toast._t = setTimeout(() => (t.hidden = true), ms);
}

function dialog({ title, message, okLabel = "OK", cancelLabel = "Cancel", danger = false, input = null }) {
  return new Promise((resolve) => {
    const back = $("#dialog");
    const field = input ? h("input", { type: input.type || "text", placeholder: input.placeholder || "", value: input.value || "", "aria-label": title, class: "mono" }) : null;
    const done = (value) => { back.hidden = true; back.innerHTML = ""; document.removeEventListener("keydown", onKey, true); resolve(value); };
    const ok = () => done(input ? field.value.trim() || null : true);
    const onKey = (e) => {
      if (e.key === "Escape") { e.stopPropagation(); done(input ? null : false); }
      if (e.key === "Enter" && input) { e.preventDefault(); ok(); }
    };
    back.innerHTML = "";
    back.append(h("div", { class: "dialog", role: "alertdialog", "aria-modal": "true", "aria-label": title },
      h("h2", {}, title),
      message ? h("p", {}, message) : null,
      field ? h("div", { class: "inline-form" }, field) : null,
      h("div", { class: "actions" },
        cancelLabel ? h("button", { type: "button", class: "btn", onclick: () => done(input ? null : false) }, cancelLabel) : null,
        h("button", { type: "button", class: `btn ${danger ? "danger" : "primary"}`, onclick: ok }, okLabel))));
    back.hidden = false;
    document.addEventListener("keydown", onKey, true);
    (field || back.querySelector(".btn.primary, .btn.danger")).focus();
  });
}

const hasNative = () => !!(window.pywebview && window.pywebview.api);

// ---------------------------------------------------------------------------
// State
// ---------------------------------------------------------------------------
const S = {
  view: "library",
  filters: { q: "", kind: "", source: "", year: "", from: "", to: "", md: "", person: "", place: "", area: "", country: "", bbox: "", tag: "", fav: "", album: "", made: "" },
  scope: null,    // { kind: "person" | "place" | "country" | "area", ... } while showing one person or place
  names: [],      // people and places the search text was taken to mean
  similar: null,  // { id, t, thumb, kind } while showing "similar to"
  mode: "timeline", weak: false,
  items: [], total: 0, done: false, reqId: 0, inflight: null,
  state: null, facets: null, lastSoft: 0, viewer: -1,
};

// ---------------------------------------------------------------------------
// Navigation
// ---------------------------------------------------------------------------
function showView(view) {
  const VIEWS = ["library", "people", "places", "travel", "albums", "cleanup", "folders", "settings", "help"];
  if (!VIEWS.includes(view)) view = "library";
  if (view !== "places" && S.view === "places") stopMap();
  if (typeof closeHelpPanel === "function") closeHelpPanel(false);
  S.view = view;
  for (const v of VIEWS) $(`#view-${v}`).hidden = v !== view;
  document.querySelectorAll(".nav-item").forEach((b) => { if (b.dataset.view === view) b.setAttribute("aria-current", "page"); else b.removeAttribute("aria-current"); });
  if (location.hash !== "#" + view) history.replaceState(null, "", "#" + view);
  $("#main").scrollTop = 0;
  if (view === "folders") renderFolders();
  if (view === "settings") renderSettings();
  if (view === "people") renderPeople();
  if (view === "places") renderPlaces();
  if (view === "travel") renderTravel();
  if (view === "albums") renderAlbums();
  if (view === "cleanup") renderCleanup();
  if (view === "help") renderHelp();
  if (view === "library" && !S.items.length) loadMore(true);
}

document.querySelectorAll(".nav-item").forEach((b) => b.addEventListener("click", () => {
  // The sidebar's Library always means everything: leave a person or place opened before.
  if (b.dataset.view === "library" && S.scope) leaveScope();
  showView(b.dataset.view);
}));

// ---------------------------------------------------------------------------
// Library
// ---------------------------------------------------------------------------
const grid = $("#grid");
let lastMonth = null, lastGrid = null;

// Only a file date (often the day it was copied) is no date: such items come last, under "No date".
const undated = (it) => !it.taken || !it.time_source || it.time_source === "mtime";
function monthKey(it) { return undated(it) ? "none" : it.taken.slice(0, 7); }
function monthLabel(key) {
  if (key === "none") return "No date";
  const [y, m] = key.split("-");
  return new Date(+y, +m - 1, 1).toLocaleDateString(UI.locale, { month: "long", year: "numeric" });
}

function tileLabel(it) {
  const d = undated(it) ? null : parseLocal(it.taken);
  const parts = [it.kind === "video" ? "Video" : "Photo"];
  if (d) parts.push(d.toLocaleDateString(UI.locale, { day: "numeric", month: "long", year: "numeric" }));
  if (it.source && it.source !== "camera") parts.push(sourceLabel(it.source));
  if (it.made && it.made !== "camera" && MADE[it.made]) parts.push(MADE[it.made].one);
  if (!it.online) parts.push("drive not connected");
  if (it.said) parts.push(`says “${nm(it.said)}”`);
  else if (it.seen) parts.push(it.seen);
  return parts.map(tr).join(", ");
}

function quoteBox(it, label) {
  if (it.said) return h("span", { class: "said-box" }, label, h("span", { class: "q" }, `“${nm(it.said)}”`));
  if (it.seen) return h("span", { class: "said-box seen" }, label, h("span", { class: "q" }, it.seen));
  return null;
}

function placeholder(tile, it) {
  tile.querySelector("img")?.remove();
  if (!tile.querySelector(".ph")) tile.prepend(h("span", { class: "ph" }, icon(it.kind === "video" ? "video" : "photo")));
}

function makeTile(it, index) {
  const tile = h("button", { type: "button", class: "tile", "data-i": index, "aria-label": tileLabel(it) });
  if (it.thumb) {
    const img = h("img", { src: tileImageUrl(it), alt: "", loading: "lazy", decoding: "async", draggable: "false" });
    img.addEventListener("error", () => {
      if (img.src.includes("/frame/")) img.src = thumbUrl(it.id); else placeholder(tile, it);
    });
    tile.append(img);
  } else {
    placeholder(tile, it);
  }
  if (it.kind === "video") {
    const why = it.why || [];
    const how = why.includes("said") ? "said at" : why.includes("sound") && !why.includes("picture") && !why.includes("seen") ? "heard at" : "at";
    const label = it.at !== undefined && it.at !== null
      ? h("span", { class: "vid at", title: "The matching moment" }, icon(how === "heard at" ? "sound" : "play"), `${how} ${fmtDuration(it.at)}`)
      : h("span", { class: "vid" }, icon("play"), it.duration ? fmtDuration(it.duration) : "");
    // What was said or seen where the video matched, so the right one can be told apart without opening it.
    tile.append(quoteBox(it, label) || label);
  } else if (it.seen) {
    tile.append(quoteBox(it, null));
  }
  if (it.source && it.source !== "camera" && SOURCES[it.source]) {
    tile.append(h("span", { class: "src", style: `background:${SOURCES[it.source].color}`, title: sourceLabel(it.source) }));
  }
  if (it.made && it.made !== "camera" && MADE[it.made]) {
    tile.append(h("span", { class: "made", title: MADE[it.made].one },
      it.made === "download" ? "Web" : it.made === "screen_recording" ? "Screen" : "Screenshot"));
  }
  if (it.stacked) tile.append(h("span", { class: "stack", title: "Edited: the original is behind it (open it to switch)" }, icon("layers"), "Edited"));
  if (!it.online) tile.append(h("span", { class: "off", title: "The drive with this file is not connected" }, "offline"));
  return tile;
}

function appendItems(items, start) {
  if (S.mode === "ranked") {
    if (!lastGrid) {
      lastGrid = h("div", { class: "grid" });
      grid.append(h("section", { class: "month" }, lastGrid));
    }
    items.forEach((it, k) => lastGrid.append(makeTile(it, start + k)));
    return;
  }
  items.forEach((it, k) => {
    const key = monthKey(it);
    if (key !== lastMonth) {
      lastMonth = key;
      lastGrid = h("div", { class: "grid" });
      grid.append(h("section", { class: "month", "data-key": key, "aria-label": monthLabel(key) }, h("h2", {}, monthLabel(key)), lastGrid));
    }
    lastGrid.append(makeTile(it, start + k));
  });
}

function queryParams(extra) {
  const p = new URLSearchParams(extra);
  for (const [k, v] of Object.entries(S.filters)) if (v && !(k === "q" && S.similar)) p.set(k, v);
  if (S.similar) {
    p.set("similar", S.similar.id);
    if (S.similar.t !== null && S.similar.t !== undefined) p.set("at", S.similar.t);
  }
  return p;
}

let busyTimer;
function setBusy(on, label) {
  clearTimeout(busyTimer);
  if (!on) { grid.classList.remove("busy"); return; }
  // Only show it when it takes a moment (the first search loads the model).
  busyTimer = setTimeout(() => {
    grid.classList.add("busy");
    $("#result-line").textContent = tr(label);
  }, 250);
}

async function loadMore(reset = false, { limit = 240, keepScroll = false } = {}) {
  if (reset) S.reqId++;
  if (!reset && (S.done || S.inflight === S.reqId)) return;
  const id = S.reqId;
  S.inflight = id;
  const offset = reset ? 0 : S.items.length;
  if (reset && !keepScroll) setBusy(true, S.filters.q || S.similar ? "Searching…" : "Loading…");
  let data;
  try {
    data = await api("GET", "/media?" + queryParams({ offset, limit }));
  } catch (e) {
    if (S.inflight === id) { S.inflight = null; setBusy(false); }
    toast(e.message);
    return;
  }
  if (id !== S.reqId) return;
  S.inflight = null;
  if (reset) setBusy(false);
  if (reset) {
    S.mode = data.mode || "timeline";
    S.weak = !!data.weak;
    S.names = data.names || [];
    const top = $("#main").scrollTop;
    grid.innerHTML = "";
    lastMonth = null;
    lastGrid = null;
    S.items = [];
    if (keepScroll) requestAnimationFrame(() => ($("#main").scrollTop = top));
  }
  appendItems(data.items, S.items.length);
  S.items.push(...data.items);
  S.total = data.total;
  S.done = S.items.length >= data.total || !data.items.length;
  renderResultLine();
  renderViewActions();                     // collect.js: Select, Copy all
  renderLibraryEmpty();
  if (reset && typeof renderDateHead === "function") { renderDateHead(); refreshRail(); }
  else if (typeof markRail === "function") markRail();
  if (!S.done && sentinelVisible()) loadMore();
}

function softRefresh() {
  if (S.viewer >= 0) return;
  S.lastSoft = Date.now();
  loadMore(true, { limit: Math.min(Math.max(S.items.length, 240), 1000), keepScroll: true });
}

function sentinelVisible() {
  const r = $("#sentinel").getBoundingClientRect();
  return r.top < window.innerHeight + 600;
}
new IntersectionObserver((entries) => {
  if (entries.some((e) => e.isIntersecting) && S.view === "library") loadMore();
}, { root: $("#main"), rootMargin: "600px" }).observe($("#sentinel"));

grid.addEventListener("click", (e) => {
  const tile = e.target.closest(".tile");
  if (!tile) return;
  if (S.selecting) toggleSelected(tile, e.shiftKey);     // collect.js
  else openViewer(+tile.dataset.i);
});

function renderResultLine() {
  const f = S.filters;
  const filtered = f.q || f.kind || f.source || hasDateFilter() || S.similar || f.person || f.place || f.area || f.country || f.bbox || f.tag || f.fav || f.album || f.made;
  const line = $("#result-line");
  line.innerHTML = "";
  if (S.similar) {
    line.append(h("span", { class: "similar-chip" },
      h("img", { src: thumbUrl(S.similar.id), alt: "" }),
      S.similar.t ? `Looks like this moment (${fmtDuration(S.similar.t)})` : `Looks like this ${S.similar.kind === "video" ? "video" : "photo"}`,
      h("button", { type: "button", class: "x", "aria-label": "Back to all", onclick: clearSimilar }, icon("close"))),
      S.weak ? " Nothing looks very close, showing the most alike" : ` ${plural(S.total, "result")}`);
    return;
  }
  const understood = S.names.length ? h("span", { class: "names-line" }, S.names.map((n) => h("span", { class: "name-tag" }, nm(n.name)))) : null;
  if (S.mode === "ranked" && f.q) {
    line.append(S.weak
      ? `No clear matches for “${nm(f.q)}”, showing the closest`
      : `${plural(S.total, "match", "matches")} for “${nm(f.q)}”${f.tag ? ` tagged “${f.tag}”` : ""}, best first`);
    if (understood) line.append(" · ", understood);
    line.append(" · ", h("button", { type: "button", class: "link", onclick: clearFilters }, "Clear"));
    return;
  }
  if (!S.total && !filtered) return;
  line.append(filtered ? `${plural(S.total, "result")}` : `${plural(S.total, "item")}`);
  if (f.tag) line.append(" tagged ", h("span", { class: "name-tag" }, f.tag));
  if (understood) line.append(" · ", understood);
  if (filtered) {
    line.append(" · ");
    line.append(h("button", { type: "button", class: "link", onclick: clearFilters }, "Clear filters"));
  }
}

function renderLibraryEmpty() {
  const box = $("#library-empty");
  box.innerHTML = "";
  if (S.items.length) return;
  const st = S.state;
  const f = S.filters;
  if (st && !st.library.roots) {
    box.append(h("div", { class: "empty" },
      h("img", { src: "/ui/icon.svg", alt: "", class: "hero" }),
      h("h2", {}, "Welcome to ImageSorter"),
      h("p", {}, "Pick the folders or drives where your photos and videos are. ImageSorter only reads them: it never moves, changes or uploads your files."),
      h("button", { type: "button", class: "btn primary big", onclick: addFolder }, icon("plus"), "Add a folder"),
      h("p", { class: "sub" }, "USB drives work too. They stay in your library when unplugged."),
      h("ol", { class: "welcome-next" },
        h("li", {}, h("strong", {}, "Then: wait a moment"), h("span", {}, "ImageSorter reads dates, places and previews in the background. You can use the library while it works.")),
        h("li", {}, h("strong", {}, "Then: turn on smart search"), h("span", {}, "Find photos with words like “dog in the snow”. The model downloads once; after that everything runs on this PC."))),
      h("p", { class: "sub" }, "Help is always in the menu on the left, and the ? on each screen explains that screen.")));
  } else if (S.similar) {
    box.append(h("div", { class: "empty" }, h("h2", {}, "Nothing similar found"),
      h("p", {}, "Smart search may still be looking at your pictures. Try again later."),
      h("button", { type: "button", class: "btn", onclick: clearSimilar }, "Back to all")));
  } else if (f.q || f.kind || f.source || hasDateFilter() || f.person || f.place || f.area || f.country || f.bbox || f.tag) {
    const ss = st?.search;
    const learning = ss && ss.ready && ss.items_done < ss.items_total;
    box.append(h("div", { class: "empty" }, h("h2", {}, "Nothing matches"),
      h("p", {}, learning
        ? `Smart search has looked at ${fmtNum(ss.items_done)} of ${fmtNum(ss.items_total)} photos and videos so far. Try again when it’s done, or use other words.`
        : "Try other words or fewer filters."),
      h("button", { type: "button", class: "btn", onclick: clearFilters }, "Clear filters")));
  } else if (st && st.indexer.running) {
    box.append(h("div", { class: "empty" }, h("h2", {}, "Looking for photos and videos…"),
      h("p", {}, "They appear here as soon as they are found. This first look takes a few minutes for a big library.")));
  } else if (st) {
    box.append(h("div", { class: "empty" }, h("h2", {}, "No photos or videos found yet"),
      h("p", {}, "Check that your folders are connected, or add another folder."),
      h("button", { type: "button", class: "btn", onclick: () => showView("folders") }, "Open Folders")));
  }
}

function clearSimilar() {
  S.similar = null;
  loadMore(true);
}

function findSimilar(it, t) {
  closeViewer();
  S.similar = { id: it.id, t: t ? Math.round(t * 10) / 10 : null, kind: it.kind };
  S.filters.q = "";
  $("#q").value = "";
  showView("library");
  $("#main").scrollTop = 0;
  loadMore(true);
}

function clearFilters() {
  S.filters = { q: "", kind: "", source: "", year: "", from: "", to: "", md: "", person: "", place: "", area: "", country: "", bbox: "", tag: "", fav: "", album: "", made: "" };
  S.similar = null;
  S.scope = null;
  renderScope();
  $("#q").value = "";
  syncFilterUi();
  loadMore(true);
}

function syncFilterUi() {
  document.querySelectorAll("#kind-filter button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.kind === S.filters.kind)));
  renderFacets();
  if (typeof renderDateButton === "function") renderDateButton();
}

let qTimer;
$("#q").addEventListener("input", (e) => {
  clearTimeout(qTimer);
  qTimer = setTimeout(() => { S.filters.q = e.target.value.trim(); S.similar = null; $("#main").scrollTop = 0; loadMore(true); }, 300);
});
document.querySelectorAll("#kind-filter button").forEach((b) => b.addEventListener("click", () => {
  S.filters.kind = b.dataset.kind;
  syncFilterUi();
  loadMore(true);
}));

async function refreshFacets() {
  try {
    S.facets = await api("GET", "/facets");
    renderFacets();
  } catch { /* shown elsewhere */ }
}

function renderFacets() {
  const fc = S.facets || { sources: [], years: [] };
  const chips = $("#sources");
  chips.innerHTML = "";
  if (fc.sources.length > 1 || S.filters.source) {
    const mk = (key, label, count, color) => h("button", {
      type: "button", class: "chip", "aria-pressed": String(S.filters.source === key),
      onclick: () => { S.filters.source = S.filters.source === key ? "" : key; renderFacets(); loadMore(true); },
    }, color ? h("span", { class: "sw", style: `background:${color}` }) : null, label, count !== null ? h("span", { class: "n" }, fmtNum(count)) : null);
    chips.append(mk("", "All sources", null));
    // Screenshots, screen recordings and downloads are told by what they are (below), also when a messenger sent them.
    const made = fc.made || {};
    const byKind = Object.keys(made).some((k) => k !== "camera");
    for (const s of fc.sources) {
      if (byKind && ["screenshot", "screen_recording", "download"].includes(s.key) && S.filters.source !== s.key) continue;
      chips.append(mk(s.key, sourceLabel(s.key), s.count, (SOURCES[s.key] || {}).color));
    }
  }
  const made = fc.made || {};
  if (Object.keys(made).some((k) => k !== "camera") || S.filters.made) {
    const mk = (key, label, count) => h("button", {
      type: "button", class: "chip made", "aria-pressed": String(S.filters.made === key),
      title: MADE[key]?.one, onclick: () => { S.filters.made = S.filters.made === key ? "" : key; renderFacets(); loadMore(true); },
    }, label, h("span", { class: "n" }, fmtNum(count)));
    chips.append(h("span", { class: "chip-gap", "aria-hidden": "true" }));
    for (const key of Object.keys(MADE)) if (made[key]) chips.append(mk(key, key === "camera" ? "Only camera photos" : MADE[key].label, made[key]));
  }
  renderTagFacets(fc);
}

// ---------------------------------------------------------------------------
// Viewer
// ---------------------------------------------------------------------------
const viewer = $("#viewer");

async function openViewer(index) {
  if (index < 0) return;
  if (index >= S.items.length) {
    if (S.done) return;
    await loadMore();
    if (index >= S.items.length) return;
  }
  S.viewer = index;
  const it = S.items[index];
  viewer.hidden = false;
  viewer.innerHTML = "";
  const stage = h("div", { class: "stage" });
  const panel = h("aside", { class: "panel", "aria-label": "Details" });
  viewer.append(stage, panel);
  stage.append(it.thumb ? h("img", { src: tileImageUrl(it), alt: "" }) : h("div", { class: "note" }, "Loading…"));
  addNavButtons(stage, index);
  let d;
  try {
    d = await api("GET", `/media/${it.id}`);
  } catch (e) {
    panel.append(h("p", {}, e.message));
    return;
  }
  if (S.viewer !== index) return;
  renderStage(stage, it, d);
  addNavButtons(stage, index);
  renderPanel(panel, it, d);
  panel.querySelector(".close").focus();
}

// An edited photo or video and its original (edits.py): switch between them in the viewer.
async function showVersion(index, id) {
  const base = S.items[index];
  if (!base || S.viewer !== index) return;
  const it = id === base.id ? base : { ...base, id, at: null, thumb: true, said: null, seen: null };
  let d;
  try { d = await api("GET", `/media/${id}`); } catch (e) { toast(e.message); return; }
  if (S.viewer !== index) return;
  const stage = viewer.querySelector(".stage"), panel = viewer.querySelector(".panel");
  renderStage(stage, it, d);
  addNavButtons(stage, index);
  renderPanel(panel, it, d);
}

function versionSwitch(it, d) {
  if (!d.versions || d.versions.length < 2) return null;
  const index = S.viewer;
  const now = d.versions.find((v) => v.id === it.id);
  return h("div", { class: "versions" },
    h("div", { class: "segmented", role: "group", "aria-label": "Versions" }, d.versions.map((v) =>
      h("button", { type: "button", "aria-pressed": String(v.id === it.id), onclick: () => { if (v.id !== it.id) showVersion(index, v.id); } },
        tr(v.label)))),
    now?.role === "edited" && now.why ? h("span", { class: "sub why" }, tr(now.why))
      : now?.role === "original" ? h("span", { class: "sub why" }, "The original, before it was edited. The library shows the edit.") : null);
}

function addNavButtons(stage, index) {
  stage.querySelectorAll(".nav-btn").forEach((b) => b.remove());
  if (index > 0) stage.append(h("button", { type: "button", class: "nav-btn prev", "aria-label": "Previous", onclick: () => openViewer(index - 1) }, icon("left")));
  if (index < S.items.length - 1 || !S.done) stage.append(h("button", { type: "button", class: "nav-btn next", "aria-label": "Next", onclick: () => openViewer(index + 1) }, icon("right")));
}

function renderStage(stage, it, d) {
  stage.innerHTML = "";
  const offlineDrive = d.files.find((f) => f.status === "present")?.drive || "its drive";
  if (d.preview.type === "offline") {
    stage.append(h("div", { class: "note" },
      d.thumb ? h("img", { src: thumbUrl(it.id), alt: "" }) : icon(it.kind),
      h("p", {}, `This file is on ${nm(offlineDrive)}, which is not connected. Plug the drive in to open the original.`)));
  } else if (d.preview.type === "video") {
    const v = h("video", { src: withToken(d.preview.url), controls: true, preload: "metadata", poster: d.thumb ? tileImageUrl(it) : null });
    if (it.at > 0) {
      // Start a moment before the match, so it is not cut off.
      v.addEventListener("loadedmetadata", () => { v.currentTime = Math.max(0, it.at - 1); }, { once: true });
    }
    v.addEventListener("error", () => {
      stage.innerHTML = "";
      stage.append(h("div", { class: "note" },
        d.thumb ? h("img", { src: thumbUrl(it.id), alt: "" }) : icon("video"),
        h("p", {}, "This video format can’t play inside ImageSorter."),
        h("button", { type: "button", class: "btn primary", onclick: () => mediaAction(it.id, "open") }, icon("open"), isServer() ? "Download it" : "Open in your video player")));
      addNavButtons(stage, S.viewer);
    });
    stage.append(v);
  } else {
    const img = h("img", { src: withToken(d.preview.url), alt: tileLabel(it) });
    img.addEventListener("error", () => {
      stage.innerHTML = "";
      stage.append(h("div", { class: "note" },
        d.thumb ? h("img", { src: thumbUrl(it.id), alt: "" }) : icon("photo"),
        h("p", {}, "This photo can’t be shown here."),
        h("button", { type: "button", class: "btn primary", onclick: () => mediaAction(it.id, "open") }, icon("open"), isServer() ? "Download it" : "Open with Windows")));
      addNavButtons(stage, S.viewer);
    });
    stage.append(img);
  }
}

function tzText(min) {
  if (min === null || min === undefined) return "";
  const sign = min < 0 ? "−" : "+";
  const a = Math.abs(min);
  return `UTC${sign}${String(Math.floor(a / 60)).padStart(2, "0")}:${String(a % 60).padStart(2, "0")}`;
}

function shiftText(min) {
  const a = Math.abs(min), hrs = Math.floor(a / 60), m = a % 60;
  return (min < 0 ? "−" : "+") + [hrs ? `${hrs} h` : "", m ? `${m} min` : ""].filter(Boolean).join(" ");
}

function renderPanel(panel, it, d) {
  panel.innerHTML = "";
  const date = parseLocal(d.taken_local);
  const dayOnly = d.time_source === "filename_date";
  const fileOnly = d.time_source === "mtime";
  const longDate = (x) => x.toLocaleDateString(UI.locale, { weekday: "long", day: "numeric", month: "long", year: "numeric" });
  const when = date && !fileOnly
    ? (d.time_source === "nearby" ? "About " : "") + longDate(date) +
      (dayOnly ? "" : ", " + date.toLocaleTimeString(UI.locale, { hour: "2-digit", minute: "2-digit" }))
    : "No date";
  const how = fileOnly && date ? `File date only: ${longDate(date)} (may be when it was copied)`
    : d.time_source === "nearby" && d.date_guess ? `Worked out from ${d.date_guess.before} and ${d.date_guess.after}, taken just before and after it`
    : d.time_fix && d.time_fix.kind === "clock" ? `Corrected by ${shiftText(d.time_fix.shift_min)}: the camera's clock was off (${plural(d.time_fix.pairs, "photo")} of the same moments from the phone)`
    : d.time_fix && d.time_fix.kind === "zone" ? "Date from the video file (in UTC), local time of the place where it was taken"
    : TIME_NOTES[d.time_source] || (d.time_source ? d.time_source : "Not read yet");
  const note = [how, tzText(d.tz_offset_min)].filter(Boolean).join(" · ");

  panel.append(h("div", { class: "panel-top" },
    h("div", {}, h("div", { class: "when" }, when), h("div", { class: "sub" }, note)),
    h("button", { type: "button", class: "close", "aria-label": "Close (Esc)", onclick: closeViewer }, icon("close"))));
  const versions = versionSwitch(it, d);
  if (versions) panel.append(versions);

  const rows = [];
  const add = (k, v) => { if (v) rows.push(h("dt", {}, k), h("dd", {}, v)); };
  add("Type", tr(d.kind === "video" ? "Video" : "Photo") + (d.mime ? ` · ${d.mime.split("/")[1].toUpperCase()}` : ""));
  add("Size", [d.width && d.height ? `${d.width} × ${d.height}` : "", fmtBytes(d.size)].filter(Boolean).join(" · "));
  if (d.kind === "video") add("Length", fmtDuration(d.duration));
  add("Sound", audioRow(d));
  add("Camera", nm([d.make, d.model].filter(Boolean).join(" ").replace(/^(\w+) \1 /i, "$1 ")));
  add("From", sourceLabel(d.source));
  {
    const m = d.made && MADE[d.made.origin] ? d.made : null;
    const guessed = m && (m.how === "twin" || m.how === "look");
    const change = h("button", { type: "button", class: "link", onclick: async () => {
      if (await pickKind([it.id], d.made?.how === "hand")) openViewer(S.viewer);
    } }, m ? "Change…" : "Set…");
    add("Kind", h("span", {}, m ? (guessed ? `Probably: ${MADE[m.origin].one.toLowerCase()}` : MADE[m.origin].one) : d.made?.how === "hand" ? "None of these (set by you)" : "Not known",
      m?.how === "hand" ? h("span", { class: "sub why" }, " · Set by you") : m?.why ? h("span", { class: "sub why" }, ` · ${tr(m.why)}`) : null,
      " ", change));
  }
  if (d.place && d.place.cc) {
    add("Place", placeText(d, it, panel));
  } else if (d.gps) {
    add("Place", h("span", {}, `${d.gps.lat.toFixed(5)}, ${d.gps.lon.toFixed(5)} `,
      h("button", { type: "button", class: "link", onclick: () => mediaAction(it.id, "map") }, "Show on map"),
      d.made?.origin === "download" ? h("span", { class: "sub" }, " · From the picture’s maker: not used for your places.") : null));
  } else {
    add("Place", placeText(d, it, panel));
  }
  panel.append(h("dl", {}, rows));
  if (d.faces && d.faces.length) panel.append(peopleInPanel(d, it, panel));
  panel.append(collectInPanel(d, it));       // collect.js: favourite and albums
  const best = typeof qualityInPanel === "function" ? qualityInPanel(d, it) : null;   // events.js: best-shot score
  if (best) panel.append(best);
  const clipRow = typeof clipsInPanel === "function" ? clipsInPanel(d, it) : null;   // clips.js: save a moment
  if (clipRow) panel.append(clipRow);

  if (S.state?.search?.ready) {
    panel.append(h("div", { class: "row", style: "display:flex;gap:8px;flex-wrap:wrap" },
      h("button", {
        type: "button", class: "btn", onclick: () => {
          const v = viewer.querySelector("video");
          findSimilar(it, v && v.currentTime > 0.5 ? v.currentTime : it.at);
        },
      }, icon("similar"), d.kind === "video" ? "Find similar (this moment)" : "Find similar")));
  }
  if (d.understood) panel.append(understoodInPanel(d, it));
  if (d.speech && d.speech.length) panel.append(speechInPanel(d, it));
  if (d.text) {
    const pre = h("div", { class: "ocr-text" }, d.text);
    panel.append(h("div", {},
      h("h3", {}, "Text in the picture ",
        h("button", { type: "button", class: "link small", onclick: async () => {
          try { await navigator.clipboard.writeText(d.text); toast("Text copied."); } catch { toast("Could not copy."); }
        } }, "Copy")),
      pre));
  }

  const online = d.files.some((f) => f.online);
  const isWin = S.state?.setup?.windows;
  panel.append(h("div", {},
    h("h3", {}, d.files.length > 1 ? `Saved in ${d.files.length} places` : "File"),
    h("div", { class: "files" },
      d.files.map((f) => h("div", { class: "file" },
        h("span", { class: "mono" }, nm(f.path)),
        h("span", { class: "sub" }, f.status === "missing" ? "Deleted or moved" : f.online ? nm(f.drive) : `${nm(f.drive)} · not connected`)))),
    online && isServer() ? h("div", { class: "row", style: "display:flex;gap:8px;margin-top:10px;flex-wrap:wrap" },
      h("button", { type: "button", class: "btn", onclick: () => download(it.id) }, icon("open"), "Download")) :
    online ? h("div", { class: "row", style: "display:flex;gap:8px;margin-top:10px;flex-wrap:wrap" },
      h("button", { type: "button", class: "btn", onclick: () => mediaAction(it.id, "open") }, icon("open"), "Open"),
      h("button", { type: "button", class: "btn", onclick: () => mediaAction(it.id, "reveal") }, icon("folder"), isWin ? "Show in Explorer" : "Show in folder"),
      S.state?.can_trash ? h("button", { type: "button", class: "btn", onclick: async () => {
        if (await moveToBin({ ids: [it.id], what: d.files.filter((f) => f.online).length > 1 ? "this photo (all its copies)" : `this ${it.kind === "video" ? "video" : "photo"}` })) {
          closeViewer();
          loadMore(true);
        }
      } }, icon("bin"), "Recycle Bin…") : null) : null));
}

async function mediaAction(id, action) {
  if (isServer() && action !== "map") { download(id); return; }   // on a NAS: to this computer
  try {
    const r = await api("POST", `/media/${id}/${action}`);
    if (isServer() && r.url) window.open(r.url, "_blank", "noopener");
  } catch (e) { toast(e.message); }
}

function download(id) {
  const a = h("a", { href: withToken(`/file/${id}?download=1`), download: "" });
  document.body.append(a);
  a.click();
  a.remove();
}

function closeViewer() {
  viewer.querySelectorAll("video").forEach((v) => v.pause());
  viewer.hidden = true;
  viewer.innerHTML = "";
  const tile = grid.querySelector(`.tile[data-i="${S.viewer}"]`);
  S.viewer = -1;
  if (S.evSaved) { Object.assign(S, S.evSaved); S.evSaved = null; }   // the viewer went through an event's photos (events.js)
  tile?.focus();
}

document.addEventListener("keydown", (e) => {
  if (!$("#dialog").hidden) return;
  if (S.viewer >= 0) {
    if (e.key === "Escape") closeViewer();
    else if (e.key === "ArrowLeft") openViewer(S.viewer - 1);
    else if (e.key === "ArrowRight") openViewer(S.viewer + 1);
    else return;
    e.preventDefault();
  } else if (e.key === "/" && S.view === "library" && document.activeElement !== $("#q")) {
    e.preventDefault();
    $("#q").focus();
  }
});

// ---------------------------------------------------------------------------
// Folders
// ---------------------------------------------------------------------------
async function addFolder() {
  let path = null;
  if (hasNative()) {
    path = await window.pywebview.api.pick_folder();
  } else if (isServer()) {
    path = await pickServerFolder();
  } else {
    path = await dialog({ title: "Add a folder", message: "Type or paste the folder path, for example D:\\Photos.", okLabel: "Add", input: { placeholder: "D:\\Photos" } });
  }
  if (!path) return;
  try {
    const r = await api("POST", "/roots", { path });
    toast(r.created ? "Folder added. Looking for photos and videos…" : "This folder is already in your library.");
    if (S.view === "folders") renderFolders();
    pollSoon();
  } catch (e) {
    toast(e.message, 6000);
  }
}

async function removeFolder(root) {
  const ok = await dialog({
    title: "Remove this folder?",
    message: `${nm(root.path)} will be removed from ImageSorter. Your files stay exactly where they are.`,
    okLabel: "Remove", danger: true,
  });
  if (!ok) return;
  try {
    await api("DELETE", `/roots/${root.id}`);
    toast("Folder removed.");
    renderFolders();
    refreshFacets();
    loadMore(true);
  } catch (e) {
    toast(e.message);
  }
}

async function renderFolders() {
  const view = $("#view-folders");
  let roots = [];
  try { roots = (await api("GET", "/roots")).roots; } catch (e) { toast(e.message); }
  view.innerHTML = "";
  view.append(h("div", { class: "page-head" },
    h("div", {}, h("h1", {}, "Folders"),
      h("p", {}, "ImageSorter reads these folders and everything inside them. It never moves, changes or uploads your files.")),
    h("button", { type: "button", class: "btn primary", onclick: addFolder }, icon("plus"), "Add folder")));
  if (!roots.length) {
    view.append(h("div", { class: "card" }, h("h2", {}, "No folders yet"),
      h("p", {}, "Add the folders where your photos and videos are, such as your phone backup, Pictures, or a USB drive.")));
  }
  for (const r of roots) {
    view.append(h("div", { class: "card folder" },
      h("span", { class: `ico ${r.online ? "" : "off"}` }, icon(r.online ? "folder" : "drive")),
      h("div", { class: "info" },
        h("span", { class: "path" }, nm(r.path)),
        h("span", { class: "meta" },
          h("span", { class: `pill ${r.online ? "" : "off"}` }, r.online ? "Connected" : "Not connected – still in your library"),
          ` ${r.drive} · ${plural(r.files, "file")} · checked ${timeAgo(r.last_scan)}`)),
      h("button", { type: "button", class: "btn small danger", onclick: () => removeFolder(r) }, "Remove")));
  }
  view.append(h("div", { class: "card" }, h("h2", {}, "Good to know"),
    h("p", {}, "USB drives can be unplugged at any time. Their photos stay in your library and open again when the drive is back, even with a different drive letter."),
    h("p", {}, "Moving or renaming files is fine: ImageSorter recognises them by their content and doesn’t index them twice.")));
}

// ---------------------------------------------------------------------------
// Settings
// ---------------------------------------------------------------------------
async function chooseExiftool() {
  let path;
  if (hasNative()) path = await window.pywebview.api.pick_exiftool();
  else path = await dialog({ title: "Where is exiftool.exe?", okLabel: "Use this file", input: { placeholder: "C:\\Tools\\exiftool.exe" } });
  if (!path) return;
  try {
    await api("POST", "/settings", { key: "exiftool", value: path });
    toast("ExifTool set. Reading dates and places…");
    await api("POST", "/index/start");
    pollSoon();
    if (S.view === "settings") renderSettings();
  } catch (e) { toast(e.message); }
}

async function installExiftool() {
  try { await api("POST", "/setup/exiftool"); pollSoon(); } catch (e) { toast(e.message, 6000); }
}

// Theme and language: on this PC (or this NAS), and on the phones paired with it.
function renderAppearanceCard(s) {
  const choice = (key, label, text, options, after) => {
    const sel = h("select", { "aria-label": label },
      ...options.map(([v, t]) => h("option", { value: v, ...((s[key] || options[0][0]) === v ? { selected: true } : {}) }, t)));
    sel.addEventListener("change", async () => {
      try { await api("POST", "/settings", { key, value: sel.value }); s[key] = sel.value; after(sel.value); } catch (e) { toast(e.message); }
    });
    return h("div", { class: "setting" }, h("div", { class: "txt" }, h("strong", {}, label), h("span", {}, text)), sel);
  };
  return h("div", { class: "card" }, h("h2", {}, "Appearance"),
    choice("theme", "Theme", "Light or dark, or like Windows. The phone page follows this too.",
      [["system", "Like Windows"], ["light", "Light"], ["dark", "Dark"]], (v) => applyTheme(v)),
    choice("language", "Language", "Of ImageSorter’s texts, here and on the phone page. Automatic follows Windows and the phone.",
      [["auto", "Automatic"], ["en", "English"], ["de", "Deutsch"], ["fr", "Français"], ["es", "Español"],
        ["it", "Italiano"], ["nl", "Nederlands"]], () => {
        toast("Saved. Reloading…");
        setTimeout(() => location.reload(), 600);
      }));
}

async function renderSettings() {
  const view = $("#view-settings");
  let s;
  try { s = await api("GET", "/settings"); } catch (e) { toast(e.message); return; }
  const st = S.state || (await api("GET", "/state"));
  const toggle = (key, title, text) => {
    const input = h("input", { type: "checkbox", role: "switch", "aria-label": title, ...(s[key] ? { checked: true } : {}) });
    input.addEventListener("change", async () => {
      try { await api("POST", "/settings", { key, value: input.checked }); toast("Saved. Applies from the next check."); } catch (e) { toast(e.message); }
    });
    return h("div", { class: "setting" }, h("div", { class: "txt" }, h("strong", {}, title), h("span", {}, text)),
      h("label", { class: "switch" }, input, h("span", { class: "track" })));
  };
  view.innerHTML = "";
  view.append(h("div", { class: "page-head" }, h("div", {}, h("h1", {}, "Settings"))));
  view.append(h("div", { class: "card" }, h("h2", {}, "Scanning"),
    toggle("honor_nomedia", "Skip hidden Android folders", "Folders with a .nomedia file (app caches, WhatsApp “Private”) are skipped, like the phone gallery does."),
    toggle("skip_cloud_only", "Skip cloud-only files", "OneDrive and Dropbox files that are not downloaded are skipped, so nothing is downloaded by accident."),
    st.server ? null : toggle("check_hourly", "Look for new files every hour", "While ImageSorter is open (or in the tray), your folders are checked for new and changed files once an hour. They are also checked at every start.")));
  view.append(h("div", { class: "card" }, h("h2", {}, "Edited photos"),
    settingSwitch(s, "show_originals", "Show originals next to their edits",
      "Off: an edited photo or video shows only the edit, with Edited / Original in the viewer. On: the original is in the library too, as a photo of its own (also on the phone page).",
      () => { toast("Saved."); S.items = []; pollSoon(); })));
  view.append(h("div", { class: "card" }, h("h2", {}, "Globe"),
    settingSwitch(s, "online_map", "Online map close up",
      "On: zoomed in to towns and streets, the globe in Places loads map pieces from the internet, so you see streets and terrain. The map service sees which area you look at, never your photos. Off, or without internet: the globe uses only the map that comes with ImageSorter."),
    h("div", { class: "setting" }, h("div", { class: "txt" }, h("strong", {}, "Map service"),
      h("span", {}, s.map_tiles ? document.createTextNode(s.map_tiles) : "OpenTopoMap: OpenStreetMap streets on shaded terrain.")),
      s.map_tiles ? h("button", { type: "button", class: "btn small", onclick: () => setMapService("") }, "Use OpenTopoMap") : null,
      h("button", { type: "button", class: "btn small", onclick: chooseMapService }, "Change…"))));
  view.append(renderXmpCard());
  if (!st.server) view.append(renderStartCard(s));
  if (!st.server && st.setup.windows) view.append(renderPowerCard(s));
  view.append(renderAppearanceCard(s));
  view.append(renderSearchSettings(st, toggle));
  view.append(renderPeopleSettings(st));
  view.append(renderAudioSettings(st));
  view.append(renderUnderstandSettings(st));
  if (st.server) {
    view.append(renderServerCard(st));      // on a NAS: the phone page is /m, and Claude Desktop runs on a PC
    view.append(renderUploadCard());
  } else {
    view.append(renderClaudeSettings());
    view.append(renderPhoneSettings());
  }
  view.append(h("div", { class: "card" }, h("h2", {}, "Helper programs"),
    h("div", { class: "setting" }, h("div", { class: "txt" }, h("strong", {}, "ExifTool"),
      h("span", {}, "Reads dates, places and cameras from your files."),
      st.setup.exiftool ? h("span", { class: "mono" }, st.setup.exiftool) : h("span", {}, "Not found.")),
      h("div", { style: "display:flex;gap:8px;flex-wrap:wrap;justify-content:flex-end" },
        !st.setup.exiftool && st.setup.winget ? h("button", { type: "button", class: "btn primary small", onclick: installExiftool }, "Install") : null,
        h("button", { type: "button", class: "btn small", onclick: chooseExiftool }, "Choose…"))),
    h("div", { class: "setting" }, h("div", { class: "txt" }, h("strong", {}, "FFmpeg"),
      h("span", {}, "Makes video previews."),
      h("span", { class: "mono" }, st.setup.ffmpeg || "Not found")))));
  view.append(renderDownloadsCard(st));
  view.append(renderIndexLocationCard(s, st));
  view.append(renderBackupCard(st));
  view.append(renderAboutCard(st, s));
  addSettingsJumps(view);
}

// A row of links at the top of Settings that scrolls to each card, so the long page is easy to find your way in.
function addSettingsJumps(view) {
  const cards = [...view.querySelectorAll(":scope > .card")];
  const links = cards.map((card, i) => {
    const title = card.querySelector("h2")?.textContent || "";
    card.id ||= `settings-${i}`;
    card.style.scrollMarginTop = "64px";
    return h("button", { type: "button", class: "chip", onclick: () => card.scrollIntoView({ behavior: "smooth", block: "start" }) }, title);
  });
  view.querySelector(".page-head").after(h("nav", { class: "chips settings-jumps", "aria-label": "Settings sections" }, links));
}

function renderAboutCard(st, s) {
  const result = h("div", { class: "update-result" });
  const btn = h("button", { type: "button", class: "btn small" }, "Check for updates");
  btn.addEventListener("click", async () => {
    btn.disabled = true;
    btn.textContent = tr("Checking…");
    result.innerHTML = "";
    try {
      const u = await api("GET", "/update");
      const open = () => api("POST", "/update/open", { url: u.url }).catch((e) => toast(e.message));
      if (u.newer && st.server) {
        result.append(h("div", { class: "setting" },
          h("div", { class: "txt" }, h("strong", {}, `ImageSorter ${u.latest} is available`),
            h("span", {}, "On the NAS, update the container: run “docker compose pull” and “docker compose up -d” in the folder with docker-compose.yml (or use “Update” in your NAS’s container app). Your index is kept.")),
          h("button", { type: "button", class: "btn small", onclick: open }, "What is new")));
      } else if (u.newer && u.can_install) {
        result.append(updateNowRow(u.latest, u.install));
      } else if (u.newer) {
        result.append(h("div", { class: "setting" },
          h("div", { class: "txt" }, h("strong", {}, `ImageSorter ${u.latest} is available`),
            h("span", {}, "Download the installer from the release page and open it. Your index, people and models are kept.")),
          h("button", { type: "button", class: "btn primary small", onclick: open }, "Open the download page")));
        if (u.notes) result.append(h("details", {}, h("summary", {}, "What is new"), h("pre", { class: "notes" }, u.notes)));
      } else {
        result.append(h("p", { class: "sub" }, u.latest ? `You have the newest version (${u.latest}).` : "No release has been published yet."));
      }
    } catch (e) {
      result.append(h("p", { class: "warn" }, e.message));
    } finally {
      btn.disabled = false;
      btn.textContent = tr("Check for updates");
    }
  });
  return h("div", { class: "card" }, h("h2", {}, "About"),
    h("div", { class: "setting" },
      h("div", { class: "txt" }, h("strong", {}, `ImageSorter ${st.version}`),
        h("span", { class: "sub made-by" }, nm("Made by patschgo")),
        h("span", {}, s.update_weekly ? "Checking asks GitHub for the newest version; it also happens once a week (below)." : "Checking asks GitHub for the newest version. ImageSorter only checks when you click, unless you turn on the weekly check below."),
        h("span", { class: "sub" }, "Free software under the GNU General Public License, version 3 or later, without any warranty. Source code: github.com/patschgoo/ImageSorter.")),
      btn),
    result,
    st.server ? null : settingSwitch(s, "update_weekly", "Check once a week",
      "Asks GitHub once a week whether there is a newer version and shows a note if there is. Nothing is installed without your click."));
}

// One switch in Settings (renderSettings has its own copy with the same look).
// Another map service for the globe's online map: its address with {z}, {x} and {y} in it. Empty: the usual one.
async function chooseMapService() {
  const value = await dialog({ title: "Map service", message: "The address of a map service, with {z}, {x} and {y} in it.",
    okLabel: "Save", input: { placeholder: "https://…/{z}/{x}/{y}.png" } });
  if (value) setMapService(value);
}
async function setMapService(value) {
  try { await api("POST", "/settings", { key: "map_tiles", value }); toast("Saved."); renderSettings(); } catch (e) { toast(e.message, 6000); }
}

function settingSwitch(s, key, title, text, onChange) {
  const input = h("input", { type: "checkbox", role: "switch", "aria-label": title, ...(s[key] ? { checked: true } : {}) });
  input.addEventListener("change", async () => {
    try {
      await api("POST", "/settings", { key, value: input.checked });
      if (onChange) onChange(input.checked); else toast("Saved.");
    } catch (e) { input.checked = !input.checked; toast(e.message, 6000); }
  });
  return h("div", { class: "setting" }, h("div", { class: "txt" }, h("strong", {}, title), h("span", {}, text)),
    h("label", { class: "switch" }, input, h("span", { class: "track" })));
}

async function useModel(id) {
  try {
    const r = await api("POST", "/search/model", { model: id });
    toast(r.status === "downloading" ? "Downloading… you can keep using ImageSorter." : "Smart search uses this model now. Looking at your pictures…");
    pollSoon();
    setTimeout(() => S.view === "settings" && renderSettings(), 400);
  } catch (e) { toast(e.message, 6000); }
}

async function cancelDownload() {
  try { await api("POST", "/search/cancel"); pollSoon(); } catch (e) { toast(e.message); }
}

async function removeModel(m) {
  const ok = await dialog({ title: `Remove the ${m.title} model?`, message: `This frees ${fmtSize(m.bytes)}. You can download it again later.`, okLabel: "Remove", danger: true });
  if (!ok) return;
  try { await api("DELETE", `/search/model/${m.id}`); toast("Removed."); pollSoon(); setTimeout(renderSettings, 300); } catch (e) { toast(e.message); }
}

function renderSearchSettings(st, toggle) {
  const ss = st.search;
  const dl = ss.download;
  const card = h("div", { class: "card" }, h("h2", {}, "Smart search"));
  card.append(h("p", {}, "Describe what you’re looking for, like “dog in the snow” or “Rechnung”, in English, German or many other languages. ",
    "The model is downloaded once from Hugging Face; after that, everything runs on this PC and nothing is uploaded."));
  if (ss.ready) {
    card.append(h("p", {}, h("span", { class: "pill" }, "On"),
      ` ${fmtNum(ss.items_done)} of ${fmtNum(ss.items_total)} photos and videos understood`));
  }
  for (const m of ss.models) {
    const active = ss.model === m.id && m.ready;
    const loading = dl.running && dl.model === m.id;
    const noGpu = m.gpu_only && ss.hardware_checked && !ss.gpu;
    const actions = h("div", { class: "actions" });
    if (loading) {
      actions.append(h("button", { type: "button", class: "btn small", onclick: cancelDownload }, "Cancel"));
    } else if (active) {
      actions.append(h("span", { class: "pill" }, "In use"));
    } else {
      actions.append(h("button", { type: "button", class: `btn small ${ss.ready ? "" : "primary"}`, disabled: (dl.running || noGpu) ? true : null, onclick: () => useModel(m.id) },
        m.ready ? "Use" : `Download ${fmtSize(m.bytes)}`));
    }
    if (m.ready && !active && !loading) actions.append(h("button", { type: "button", class: "btn small danger", onclick: () => removeModel(m) }, "Remove"));
    const pct = loading && dl.total ? Math.round((100 * dl.done) / dl.total) : 0;
    card.append(h("div", { class: `choice ${active ? "on" : ""}` },
      h("div", { class: "txt" }, h("strong", {}, m.title), h("span", {}, m.blurb),
        noGpu ? h("span", { class: "warn" }, "No compatible graphics card was found on this PC.") : null,
        loading ? h("div", { class: "bar", role: "progressbar", "aria-valuenow": pct, "aria-valuemin": 0, "aria-valuemax": 100, "aria-label": "Download" }, h("span", { style: `width:${pct}%` })) : null,
        loading ? h("span", { class: "sub" }, dlText(dl)) : null),
      actions));
  }
  if (dl.error && !dl.running) card.append(h("p", { class: "warn" }, dl.error));
  const fallback = st.indexer.compute?.fallback;
  const gpuText = !ss.hardware_checked ? "Checking…"
    : ss.gpu && fallback ? "The graphics card stopped working, so the processor is used for now (slower). It is tried again by itself; switching this off and on tries it at once."
    : ss.gpu ? `Uses ${ss.gpu_name || "the graphics card"} through DirectX, which is much faster than the processor.`
    : "No compatible graphics card found, so the processor is used.";
  card.append(toggle("search_gpu", "Use the graphics card", gpuText));
  card.append(h("div", { class: "setting" }, h("div", { class: "txt" }, h("strong", {}, "Text in pictures"),
    h("span", {}, !ss.ocr_supported ? "Needs Windows 10 or 11."
      : ss.ocr_language ? `Reads text in photos with Windows’ built-in text recognition (${ss.ocr_language}). ${fmtNum(ss.text_done)} photos read so far.`
      : "Uses Windows’ built-in text recognition."))));
  return card;
}

// ---------------------------------------------------------------------------
// Indexing card, banner, polling
// ---------------------------------------------------------------------------
function renderIndexCard(st) {
  const card = $("#index-card");
  const ix = st.indexer;
  card.innerHTML = "";
  if (!st.library.roots && !ix.running) {
    card.append(h("h3", {}, "No folders yet"), h("p", {}, "Add a folder to start."),
      h("button", { type: "button", class: "btn primary small", onclick: addFolder }, icon("plus"), "Add folder"));
    return;
  }
  if (ix.running) {
    const pct = ix.total ? Math.min(100, (100 * ix.done) / ix.total) : 0;
    const scanning = ix.phase === "scan" || !ix.total;
    card.append(
      h("h3", {}, h("span", { class: "dot busy" }), ix.game ? tr("Waiting: a game is running") : ix.label),
      h("div", { class: `bar ${scanning ? "indeterminate" : ""}`, role: "progressbar", "aria-label": ix.label, ...(scanning ? {} : { "aria-valuenow": Math.round(pct), "aria-valuemin": 0, "aria-valuemax": 100 }) },
        h("span", { style: scanning ? "" : `width:${pct}%` })),
      h("p", {}, ix.phase === "scan" ? `${fmtNum(ix.found)} files found` : `${fmtNum(ix.done)} of ${fmtNum(ix.total)}`),
      ...(ix.compute?.fallback ? [h("p", { class: "warn", title: ix.compute.reason || "" }, "Running on the processor, slower: the graphics card stopped working. It is tried again by itself.")] : []),
      h("button", { type: "button", class: "btn small", onclick: async () => { try { await api("POST", "/index/stop"); toast("Pausing… finished work is kept."); } catch (e) { toast(e.message, 6000); } } }, "Pause"));
  } else {
    const sum = ix.summary || {};
    const missingTool = (ix.skipped_steps || []).some((s) => !s.off);
    card.append(
      h("h3", {}, h("span", { class: "dot", style: missingTool ? "background:#F5A524" : "" }), sum.stopped ? "Paused" : "Up to date"),
      h("p", { class: "one-row" }, ix.finished_at ? `Checked ${timeAgo(ix.finished_at)}` : `${plural(st.library.media, "item")}`),
      h("button", { type: "button", class: "btn small", onclick: async () => { try { await api("POST", "/index/start"); pollSoon(); } catch (e) { toast(e.message, 6000); } } }, sum.stopped ? "Continue" : "Check for new files"));
  }
  fitOneRow(card);
}

// With big system text, "Checked 5 minutes ago" would wrap onto two rows in the
// narrow sidebar card. Shrink such lines (class "one-row") until they fit one row,
// but never below 10px.
function fitOneRow(root) {
  for (const el of root.querySelectorAll(".one-row")) {
    el.style.fontSize = "";
    let pct = 100;
    while (el.scrollWidth > el.clientWidth + 1 && pct > 40) {
      pct *= 0.92;
      el.style.fontSize = `${pct}%`;
      if (parseFloat(getComputedStyle(el).fontSize) <= 10) break;
    }
  }
}
window.addEventListener("resize", () => { const c = document.getElementById("index-card"); if (c) fitOneRow(c); });

function renderBanner(st) {
  const box = $("#banner");
  box.innerHTML = "";
  const setup = st.setup;
  if (setup.installing) {
    box.append(h("div", { class: "banner info" }, h("span", { class: "grow" }, setup.message || "Installing ExifTool…")));
  } else if (!setup.exiftool && st.library.roots) {
    box.append(h("div", { class: "banner" },
      h("span", { class: "grow" }, h("strong", {}, "Dates and places need ExifTool. "),
        setup.message || "Until it is installed, dates and GPS are read the basic way; files are read again once ExifTool is there."),
      setup.winget ? h("button", { type: "button", class: "btn primary small", onclick: installExiftool }, "Install automatically") : null,
      h("button", { type: "button", class: "btn small", onclick: chooseExiftool }, "Choose exiftool.exe…")));
  }
  const ss = st.search;
  if (ss && ss.download.running) {
    const dl = ss.download;
    const pct = dl.total ? Math.round((100 * dl.done) / dl.total) : 0;
    box.append(h("div", { class: "banner info" },
      h("span", { class: "grow" }, h("strong", {}, "Downloading smart search… "), dlText(dl),
        h("div", { class: "bar", role: "progressbar", "aria-label": "Download", "aria-valuenow": pct, "aria-valuemin": 0, "aria-valuemax": 100 }, h("span", { style: `width:${pct}%` }))),
      h("button", { type: "button", class: "btn small", onclick: cancelDownload }, "Cancel")));
  } else if (ss && ss.download.error) {
    box.append(h("div", { class: "banner" },
      h("span", { class: "grow" }, h("strong", {}, "The smart search download stopped. "), ss.download.error),
      h("button", { type: "button", class: "btn primary small", onclick: () => useModel(ss.download.model) }, "Try again")));
  } else if (ss && !ss.ready && !ss.offer_dismissed && st.library.media > 0) {
    const m = ss.models.find((x) => x.id === ss.model) || ss.models[0];
    box.append(h("div", { class: "banner offer" },
      h("span", { class: "ico" }, icon("spark")),
      h("span", { class: "grow" }, h("strong", {}, "Turn on smart search. "),
        "Describe what you’re looking for, like “dog in the snow” or “birthday cake”, and ImageSorter finds it, even the right moment in a video. ",
        `One-time download of ${fmtSize(m.bytes)}; everything then runs on this PC.`),
      h("button", { type: "button", class: "btn primary small", onclick: () => useModel(m.id) }, "Turn on"),
      h("button", { type: "button", class: "btn small", onclick: async () => { try { await api("POST", "/search/dismiss"); pollSoon(); } catch (e) { toast(e.message, 6000); } } }, "Not now")));
  }
  updateBanner(st, box);                  // settings2.js
  peopleBanner(st, box);
  audioBanner(st, box);
  understandBanner(st, box);
  if (typeof clipsBanner === "function") clipsBanner(st, box);
  const problems = st.indexer.problems || [];
  if (problems.length && !st.indexer.running && sessionStorage.getItem("hideProblems") !== String(st.indexer.finished_at)) {
    const list = h("ul", { hidden: true }, problems.slice(0, 12).map((p) => h("li", {}, p)));
    box.append(h("div", { class: "banner info" },
      h("span", { class: "grow" }, `${plural(problems.length, "note")} from the last check.`, " ",
        h("button", { type: "button", class: "link", onclick: (e) => { list.hidden = !list.hidden; e.target.textContent = tr(list.hidden ? "Show" : "Hide"); } }, "Show"), list),
      h("button", { type: "button", class: "btn small", onclick: () => { sessionStorage.setItem("hideProblems", String(st.indexer.finished_at)); renderBanner(st); } }, "Dismiss")));
  }
}

let pollTimer;
function pollSoon() { clearTimeout(pollTimer); pollTimer = setTimeout(poll, 150); }

async function poll() {
  clearTimeout(pollTimer);
  try {
    onState(await api("GET", "/state"));
  } catch { /* server restarting or closing */ }
  const busy = S.state?.indexer.running || S.state?.search?.download.running || S.state?.people?.download.running ||
    S.state?.audio?.download.running || S.state?.move?.phase === "copying" || S.state?.copy?.phase === "copying" ||
    S.state?.update?.install?.phase === "downloading";
  pollTimer = setTimeout(poll, busy ? 1000 : 3000);
}

function onState(st) {
  const prev = S.state;
  S.state = st;
  document.querySelector("#view-library .toolbar").hidden = !st.library.roots;
  $("#sources").hidden = !st.library.roots;
  renderIndexCard(st);
  renderBanner(st);
  if (typeof askAvailable === "function") askAvailable();
  const smart = !!st.search?.ready;
  $("#q").placeholder = tr(smart
    ? "Describe what you’re looking for: dog in the snow, receipt, sunset at the beach…"
    : "Search file names, text in pictures, cameras, apps, dates…");
  if (prev && prev.search?.ready !== smart && S.filters.q) loadMore(true);
  if (prev && S.view === "settings" && (prev.search?.download.running !== st.search?.download.running ||
      (st.search?.download.running && Date.now() - (S.lastSettings || 0) > 1500))) {
    S.lastSettings = Date.now();
    renderSettings();
  }
  $("#nav-count").textContent = st.library.media ? fmtNum(st.library.media) : "";
  onPeopleState(prev, st);
  onAudioState(prev, st);
  onUnderstandState(prev, st);
  onExtrasState(prev, st);                 // settings2.js, collect.js
  const changed = !prev || prev.indexer.phase !== st.indexer.phase || prev.indexer.running !== st.indexer.running ||
    prev.library.roots !== st.library.roots;
  if (changed) {
    refreshFacets();
    if (S.view === "library") {
      if (!S.items.length || prev) softRefresh();
      renderLibraryEmpty();
    }
    if (S.view === "folders" && prev) renderFolders();
  } else if (st.indexer.running && S.view === "library" && Date.now() - S.lastSoft > 6000 && $("#main").scrollTop < 400) {
    softRefresh();
  }
}

// ---------------------------------------------------------------------------
// Start
// ---------------------------------------------------------------------------
// After every script of the page has loaded (calendar.js, people.js, collect.js, … add to these screens).
document.addEventListener("DOMContentLoaded", () => {
  syncFilterUi();
  showView((location.hash || "#library").slice(1));
  poll();
});
