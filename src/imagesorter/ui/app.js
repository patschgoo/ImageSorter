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
    else el.setAttribute(k, v === true ? "" : String(v));
  }
  for (const c of children.flat()) {
    if (c === null || c === undefined || c === false) continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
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
    open: '<path d="M14 4h6v6M20 4l-9 9"/><path d="M19 14v4a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2h4"/>',
    search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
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
  if (!res.ok) throw new Error(data.error || `Request failed (${res.status})`);
  return data;
}

const withToken = (url) => `${url}${url.includes("?") ? "&" : "?"}t=${encodeURIComponent(TOKEN)}`;
const thumbUrl = (id) => withToken(`/thumb/${id}`);

const nf = new Intl.NumberFormat("en-GB");
const fmtNum = (n) => nf.format(n || 0);
const plural = (n, word, many) => `${fmtNum(n)} ${n === 1 ? word : many || word + "s"}`;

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
function fmtBytes(b) {
  if (!b) return "";
  const u = ["B", "KB", "MB", "GB", "TB"];
  let i = 0;
  while (b >= 1000 && i < u.length - 1) { b /= 1000; i++; }
  return `${b.toFixed(b < 10 && i ? 1 : 0)} ${u[i]}`;
}
function timeAgo(ts) {
  if (!ts) return "never";
  const s = Date.now() / 1000 - ts;
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return new Date(ts * 1000).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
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
};

function toast(msg, ms = 3500) {
  const t = $("#toast");
  t.textContent = msg;
  t.hidden = false;
  clearTimeout(toast._t);
  toast._t = setTimeout(() => (t.hidden = true), ms);
}

function dialog({ title, message, okLabel = "OK", cancelLabel = "Cancel", danger = false, input = null }) {
  return new Promise((resolve) => {
    const back = $("#dialog");
    const field = input ? h("input", { type: "text", placeholder: input.placeholder || "", value: input.value || "", "aria-label": title, class: "mono" }) : null;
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
        h("button", { type: "button", class: "btn", onclick: () => done(input ? null : false) }, cancelLabel),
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
  filters: { q: "", kind: "", source: "", year: "" },
  items: [], total: 0, done: false, reqId: 0, inflight: null,
  state: null, facets: null, lastSoft: 0, viewer: -1,
};

// ---------------------------------------------------------------------------
// Navigation
// ---------------------------------------------------------------------------
function showView(view) {
  if (!["library", "folders", "settings"].includes(view)) view = "library";
  S.view = view;
  for (const v of ["library", "folders", "settings"]) $(`#view-${v}`).hidden = v !== view;
  document.querySelectorAll(".nav-item").forEach((b) => { if (b.dataset.view === view) b.setAttribute("aria-current", "page"); else b.removeAttribute("aria-current"); });
  if (location.hash !== "#" + view) history.replaceState(null, "", "#" + view);
  $("#main").scrollTop = 0;
  if (view === "folders") renderFolders();
  if (view === "settings") renderSettings();
  if (view === "library" && !S.items.length) loadMore(true);
}

document.querySelectorAll(".nav-item").forEach((b) => b.addEventListener("click", () => showView(b.dataset.view)));

// ---------------------------------------------------------------------------
// Library
// ---------------------------------------------------------------------------
const grid = $("#grid");
let lastMonth = null, lastGrid = null;

function monthKey(taken) { return taken ? taken.slice(0, 7) : "none"; }
function monthLabel(key) {
  if (key === "none") return "Date unknown";
  const [y, m] = key.split("-");
  return new Date(+y, +m - 1, 1).toLocaleDateString("en-GB", { month: "long", year: "numeric" });
}

function tileLabel(it) {
  const d = parseLocal(it.taken);
  const parts = [it.kind === "video" ? "Video" : "Photo"];
  if (d) parts.push(d.toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric" }));
  if (it.source && it.source !== "camera") parts.push(sourceLabel(it.source));
  if (!it.online) parts.push("drive not connected");
  return parts.join(", ");
}

function placeholder(tile, it) {
  tile.querySelector("img")?.remove();
  if (!tile.querySelector(".ph")) tile.prepend(h("span", { class: "ph" }, icon(it.kind === "video" ? "video" : "photo")));
}

function makeTile(it, index) {
  const tile = h("button", { type: "button", class: "tile", "data-i": index, "aria-label": tileLabel(it) });
  if (it.thumb) {
    const img = h("img", { src: thumbUrl(it.id), alt: "", loading: "lazy", decoding: "async", draggable: "false" });
    img.addEventListener("error", () => placeholder(tile, it), { once: true });
    tile.append(img);
  } else {
    placeholder(tile, it);
  }
  if (it.kind === "video") tile.append(h("span", { class: "vid" }, icon("play"), it.duration ? fmtDuration(it.duration) : ""));
  if (it.source && it.source !== "camera" && SOURCES[it.source]) {
    tile.append(h("span", { class: "src", style: `background:${SOURCES[it.source].color}`, title: sourceLabel(it.source) }));
  }
  if (!it.online) tile.append(h("span", { class: "off", title: "The drive with this file is not connected" }, "offline"));
  return tile;
}

function appendItems(items, start) {
  items.forEach((it, k) => {
    const key = monthKey(it.taken);
    if (key !== lastMonth) {
      lastMonth = key;
      lastGrid = h("div", { class: "grid" });
      grid.append(h("section", { class: "month", "aria-label": monthLabel(key) }, h("h2", {}, monthLabel(key)), lastGrid));
    }
    lastGrid.append(makeTile(it, start + k));
  });
}

function queryParams(extra) {
  const p = new URLSearchParams(extra);
  for (const [k, v] of Object.entries(S.filters)) if (v) p.set(k, v);
  return p;
}

async function loadMore(reset = false, { limit = 240, keepScroll = false } = {}) {
  if (reset) S.reqId++;
  if (!reset && (S.done || S.inflight === S.reqId)) return;
  const id = S.reqId;
  S.inflight = id;
  const offset = reset ? 0 : S.items.length;
  let data;
  try {
    data = await api("GET", "/media?" + queryParams({ offset, limit }));
  } catch (e) {
    if (S.inflight === id) S.inflight = null;
    toast(e.message);
    return;
  }
  if (id !== S.reqId) return;
  S.inflight = null;
  if (reset) {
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
  renderLibraryEmpty();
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
  if (tile) openViewer(+tile.dataset.i);
});

function renderResultLine() {
  const f = S.filters;
  const filtered = f.q || f.kind || f.source || f.year;
  const line = $("#result-line");
  line.innerHTML = "";
  if (!S.total && !filtered) return;
  line.append(filtered ? `${plural(S.total, "result")}` : `${plural(S.total, "item")}`);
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
      h("p", { class: "sub" }, "USB drives work too. They stay in your library when unplugged.")));
  } else if (f.q || f.kind || f.source || f.year) {
    box.append(h("div", { class: "empty" }, h("h2", {}, "Nothing matches"),
      h("p", {}, "Try other words or fewer filters."),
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

function clearFilters() {
  S.filters = { q: "", kind: "", source: "", year: "" };
  $("#q").value = "";
  syncFilterUi();
  loadMore(true);
}

function syncFilterUi() {
  document.querySelectorAll("#kind-filter button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.kind === S.filters.kind)));
  renderFacets();
}

let qTimer;
$("#q").addEventListener("input", (e) => {
  clearTimeout(qTimer);
  qTimer = setTimeout(() => { S.filters.q = e.target.value.trim(); loadMore(true); }, 250);
});
document.querySelectorAll("#kind-filter button").forEach((b) => b.addEventListener("click", () => {
  S.filters.kind = b.dataset.kind;
  syncFilterUi();
  loadMore(true);
}));
$("#year").addEventListener("change", (e) => { S.filters.year = e.target.value; loadMore(true); });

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
    for (const s of fc.sources) chips.append(mk(s.key, sourceLabel(s.key), s.count, (SOURCES[s.key] || {}).color));
  }
  const sel = $("#year");
  sel.innerHTML = "";
  sel.append(h("option", { value: "" }, "All years"));
  for (const y of fc.years) sel.append(h("option", { value: y.key }, `${y.key === "unknown" ? "Date unknown" : y.key} (${fmtNum(y.count)})`));
  sel.value = S.filters.year;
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
  stage.append(it.thumb ? h("img", { src: thumbUrl(it.id), alt: "" }) : h("div", { class: "note" }, "Loading…"));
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
      h("p", {}, `This file is on ${offlineDrive}, which is not connected. Plug the drive in to open the original.`)));
  } else if (d.preview.type === "video") {
    const v = h("video", { src: withToken(d.preview.url), controls: true, preload: "metadata", poster: d.thumb ? thumbUrl(it.id) : null });
    v.addEventListener("error", () => {
      stage.innerHTML = "";
      stage.append(h("div", { class: "note" },
        d.thumb ? h("img", { src: thumbUrl(it.id), alt: "" }) : icon("video"),
        h("p", {}, "This video format can’t play inside ImageSorter."),
        h("button", { type: "button", class: "btn primary", onclick: () => mediaAction(it.id, "open") }, icon("open"), "Open in your video player")));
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
        h("button", { type: "button", class: "btn primary", onclick: () => mediaAction(it.id, "open") }, icon("open"), "Open with Windows")));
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

function renderPanel(panel, it, d) {
  panel.innerHTML = "";
  const date = parseLocal(d.taken_local);
  const dayOnly = d.time_source === "filename_date";
  const when = date
    ? date.toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long", year: "numeric" }) +
      (dayOnly ? "" : ", " + date.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" }))
    : "Date unknown";
  const note = [TIME_NOTES[d.time_source] || (d.time_source ? d.time_source : "Not read yet"), tzText(d.tz_offset_min)].filter(Boolean).join(" · ");

  panel.append(h("div", { class: "panel-top" },
    h("div", {}, h("div", { class: "when" }, when), h("div", { class: "sub" }, note)),
    h("button", { type: "button", class: "close", "aria-label": "Close (Esc)", onclick: closeViewer }, icon("close"))));

  const rows = [];
  const add = (k, v) => { if (v) rows.push(h("dt", {}, k), h("dd", {}, v)); };
  add("Type", (d.kind === "video" ? "Video" : "Photo") + (d.mime ? ` · ${d.mime.split("/")[1].toUpperCase()}` : ""));
  add("Size", [d.width && d.height ? `${d.width} × ${d.height}` : "", fmtBytes(d.size)].filter(Boolean).join(" · "));
  if (d.kind === "video") add("Length", fmtDuration(d.duration));
  add("Camera", [d.make, d.model].filter(Boolean).join(" ").replace(/^(\w+) \1 /i, "$1 "));
  add("From", sourceLabel(d.source));
  if (d.gps) {
    add("Place", h("span", {}, `${d.gps.lat.toFixed(5)}, ${d.gps.lon.toFixed(5)} `,
      h("button", { type: "button", class: "link", onclick: () => mediaAction(it.id, "map") }, "Show on map")));
  } else {
    add("Place", MESSAGING.has(d.source) ? `None saved. ${sourceLabel(d.source)} removes the location from photos.` : "None saved in the file");
  }
  panel.append(h("dl", {}, rows));

  const online = d.files.some((f) => f.online);
  const isWin = S.state?.setup?.windows;
  panel.append(h("div", {},
    h("h3", {}, d.files.length > 1 ? `Saved in ${d.files.length} places` : "File"),
    h("div", { class: "files" },
      d.files.map((f) => h("div", { class: "file" },
        h("span", { class: "mono" }, f.path),
        h("span", { class: "sub" }, f.status === "missing" ? "Deleted or moved" : f.online ? f.drive : `${f.drive} · not connected`)))),
    online ? h("div", { class: "row", style: "display:flex;gap:8px;margin-top:10px;flex-wrap:wrap" },
      h("button", { type: "button", class: "btn", onclick: () => mediaAction(it.id, "open") }, icon("open"), "Open"),
      h("button", { type: "button", class: "btn", onclick: () => mediaAction(it.id, "reveal") }, icon("folder"), isWin ? "Show in Explorer" : "Show in folder")) : null));
}

async function mediaAction(id, action) {
  try { await api("POST", `/media/${id}/${action}`); } catch (e) { toast(e.message); }
}

function closeViewer() {
  viewer.querySelectorAll("video").forEach((v) => v.pause());
  viewer.hidden = true;
  viewer.innerHTML = "";
  const tile = grid.querySelector(`.tile[data-i="${S.viewer}"]`);
  S.viewer = -1;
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
    message: `${root.path} will be removed from ImageSorter. Your files stay exactly where they are.`,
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
        h("span", { class: "path" }, r.path),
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
    toggle("skip_cloud_only", "Skip cloud-only files", "OneDrive and Dropbox files that are not downloaded are skipped, so nothing is downloaded by accident.")));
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
  view.append(h("div", { class: "card" }, h("h2", {}, "Your library index"),
    h("p", {}, "Previews and the index are kept here. Your original files are never changed."),
    h("span", { class: "mono" }, s.data_dir),
    h("p", { class: "sub" }, `ImageSorter ${st.version}`)));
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
      h("h3", {}, h("span", { class: "dot busy" }), ix.label),
      h("div", { class: `bar ${scanning ? "indeterminate" : ""}`, role: "progressbar", "aria-label": ix.label, ...(scanning ? {} : { "aria-valuenow": Math.round(pct), "aria-valuemin": 0, "aria-valuemax": 100 }) },
        h("span", { style: scanning ? "" : `width:${pct}%` })),
      h("p", {}, ix.phase === "scan" ? `${fmtNum(ix.found)} files found` : `${fmtNum(ix.done)} of ${fmtNum(ix.total)}`),
      h("button", { type: "button", class: "btn small", onclick: async () => { await api("POST", "/index/stop"); toast("Pausing… finished work is kept."); } }, "Pause"));
  } else {
    const sum = ix.summary || {};
    const missingTool = (ix.skipped_steps || []).length > 0;
    card.append(
      h("h3", {}, h("span", { class: "dot", style: missingTool ? "background:#F5A524" : "" }), sum.stopped ? "Paused" : "Up to date"),
      h("p", {}, ix.finished_at ? `Checked ${timeAgo(ix.finished_at)}` : `${plural(st.library.media, "item")}`),
      h("button", { type: "button", class: "btn small", onclick: async () => { await api("POST", "/index/start"); pollSoon(); } }, sum.stopped ? "Continue" : "Check for new files"));
  }
}

function renderBanner(st) {
  const box = $("#banner");
  box.innerHTML = "";
  const setup = st.setup;
  if (setup.installing) {
    box.append(h("div", { class: "banner info" }, h("span", { class: "grow" }, setup.message || "Installing ExifTool…")));
  } else if (!setup.exiftool && st.library.roots) {
    box.append(h("div", { class: "banner" },
      h("span", { class: "grow" }, h("strong", {}, "Dates and places need ExifTool. "),
        setup.message || "Until it is installed, dates come from file names only."),
      setup.winget ? h("button", { type: "button", class: "btn primary small", onclick: installExiftool }, "Install automatically") : null,
      h("button", { type: "button", class: "btn small", onclick: chooseExiftool }, "Choose exiftool.exe…")));
  }
  const problems = st.indexer.problems || [];
  if (problems.length && !st.indexer.running && sessionStorage.getItem("hideProblems") !== String(st.indexer.finished_at)) {
    const list = h("ul", { hidden: true }, problems.slice(0, 12).map((p) => h("li", {}, p)));
    box.append(h("div", { class: "banner info" },
      h("span", { class: "grow" }, `${plural(problems.length, "note")} from the last check.`, " ",
        h("button", { type: "button", class: "link", onclick: (e) => { list.hidden = !list.hidden; e.target.textContent = list.hidden ? "Show" : "Hide"; } }, "Show"), list),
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
  pollTimer = setTimeout(poll, S.state?.indexer.running ? 1000 : 3000);
}

function onState(st) {
  const prev = S.state;
  S.state = st;
  document.querySelector("#view-library .toolbar").hidden = !st.library.roots;
  $("#sources").hidden = !st.library.roots;
  renderIndexCard(st);
  renderBanner(st);
  $("#nav-count").textContent = st.library.media ? fmtNum(st.library.media) : "";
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
syncFilterUi();
showView((location.hash || "#library").slice(1));
poll();
