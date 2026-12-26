"use strict";
// Settings → Downloads and space: what comes with ImageSorter, what each AI feature downloads
// (size, an estimate of how long, and progress), programs you can add (Tailscale, Syncthing,
// Claude Desktop) and how much room the index takes. Uses the helpers in app.js.

const ASSUMED_BPS = 50e6 / 8;   // 50 Mbit/s, when no download was measured yet
let spaceInfo = null;
let spaceAt = 0;

async function loadSpace(force = false) {
  if (!force && spaceInfo && Date.now() - spaceAt < 10000) return spaceInfo;
  spaceInfo = await api("GET", "/space");
  spaceAt = Date.now();
  return spaceInfo;
}

function dlEstimate(bytes, bps) {
  return fmtWait(bytes / (bps || ASSUMED_BPS));
}

// The AI models, from the state each feature already reports.
function modelRows(st) {
  const rows = [];
  const s = st.search;
  if (s) {
    for (const m of s.models) {
      if (m.gpu_only && !s.gpu && !m.ready) continue;
      rows.push({ feature: "Smart search", key: m.id === s.model && !s.ready ? "search" : null, title: m.title, bytes: m.bytes, ready: m.ready,
        dl: s.download.running && s.download.model === m.id ? s.download : null });
    }
  }
  if (st.people) rows.push({ feature: "People", key: "people", title: "Face models", bytes: st.people.bytes, ready: st.people.ready,
    dl: st.people.download.running ? st.people.download : null });
  if (st.audio) {
    const a = st.audio;
    const cur = (a.models || []).find((m) => m.id === a.model);
    rows.push({ feature: "What is said and heard", key: "speech", title: cur ? cur.title : "Speech and sound models",
      bytes: a.ready ? (cur?.bytes || 0) : a.bytes, ready: a.ready, dl: a.download.running ? a.download : null });
  }
  if (st.understand) {
    const u = st.understand;
    const cur = (u.models || []).find((m) => m.id === u.model);
    rows.push({ feature: "What happens in videos and Ask", key: "videos", title: cur ? cur.title : "Description model",
      bytes: cur?.bytes || u.bytes, ready: u.ready, dl: u.download.running ? u.download : null });
  }
  return rows;
}

function renderDownloadsCard(st) {
  const card = h("div", { class: "card", id: "downloads-card" }, h("h2", {}, "Downloads and space"));
  fillDownloadsCard(card, st);
  return card;
}

async function fillDownloadsCard(card, st) {
  let sp;
  try { sp = await loadSpace(true); } catch (e) { card.append(h("p", { class: "warn" }, e.message)); return; }
  const bps = sp.speed_bps;
  card.innerHTML = "";
  card.append(h("h2", {}, "Downloads and space"));
  card.append(h("p", {}, "Included, nothing to download: ExifTool (dates, places, cameras), FFmpeg (videos), ",
    "162,000 towns and the world map, and the text recognition built into Windows. ",
    "Each AI feature downloads its model once, from Hugging Face, when you turn it on; after that it runs on this PC without the internet."));

  // AI models
  const rest = setupRest(st, bps);        // setup.js
  if (rest) card.append(rest);
  const table = h("div", { class: "dl-table", role: "table", "aria-label": "AI models" });
  table.append(h("div", { class: "dl-row head", role: "row" },
    h("span", { role: "columnheader" }, "Feature"), h("span", { role: "columnheader" }, "Size"),
    h("span", { role: "columnheader" }, "Status")));
  for (const r of modelRows(st)) {
    const status = r.dl ? r.dl.waiting ? h("span", {}, dlText(r.dl)) : h("span", {}, "Downloading: ", dlText(r.dl))
      : r.ready ? h("span", { class: "ok" }, icon("check"), "Downloaded")
      : h("span", { class: "sub" }, `Not downloaded · ${dlEstimate(r.bytes, bps)} to download`);
    const get = r.key && !r.ready && !r.dl ? h("button", { type: "button", class: "btn small", onclick: () => startSetup([r.key]) }, "Download and turn on") : null;
    table.append(h("div", { class: "dl-row", role: "row" },
      h("span", { role: "cell" }, h("strong", {}, r.feature), h("span", { class: "sub" }, r.title)),
      h("span", { role: "cell", class: "num" }, fmtSize(r.bytes)),
      h("span", { role: "cell", class: "dl-status" }, status, get)));
  }
  card.append(table);
  card.append(h("p", { class: "sub" }, bps
    ? `Times are estimated from your last download (${fmtDec(bps / 1e6, 1)} MB/s). `
    : "Times are estimated for a 50 Mbit/s connection; after the first download they use your own speed. ",
    "After a download, ImageSorter still goes through your library once; that takes much longer than the download, ",
    "from minutes for a few thousand photos to a day or more for a very large library without a graphics card. ",
    "You can keep using ImageSorter meanwhile, and Pause stops it."));
  card.append(fallbackPart(sp));

  // Programs you can add (on a PC)
  if (sp.programs) {
    card.append(h("h3", {}, "Programs you can add"));
    card.append(h("p", { class: "sub" }, "Not part of ImageSorter: each runs on its own, updates itself and needs a sign-in or a short set-up. ",
      "ImageSorter can install the official version for you with winget, the installer built into Windows."));
    for (const key of ["tailscale", "syncthing"]) card.append(programRow(key, sp));
    card.append(h("div", { class: "setting" },
      h("div", { class: "txt" }, h("strong", {}, "Claude Desktop"),
        h("span", {}, "Only for Ask Claude. Get it from claude.ai/download; then Settings → Ask Claude adds ImageSorter to it."),
        h("span", { class: sp.claude.installed ? "ok" : "sub" }, sp.claude.installed ? "Installed" : "Not installed"))));
  }

  // Space
  const s = sp.space;
  card.append(h("h3", {}, "Space"));
  card.append(h("p", {}, `The index takes ${fmtBytes(s.total) || "0 B"} in `, h("code", {}, s.folder),
    s.free != null ? `; ${fmtBytes(s.free)} free on that drive.` : "."));
  if (s.parts.length) {
    card.append(h("ul", { class: "space-parts" }, s.parts.map((p) => h("li", {}, h("span", {}, p.label), h("span", { class: "num" }, fmtBytes(p.bytes))))));
  }
  card.append(h("p", { class: "sub" }, "Previews take about 25 KB per photo or video. Your photos and videos themselves are not copied."));
}

// One program: installed or not, Install (winget) or its download page, and the phone app.
function programRow(key, sp) {
  const p = sp.programs[key];
  const inst = sp.installer || {};
  const busy = inst.running === key;
  const row = h("div", { class: "setting program", "data-program": key },
    h("div", { class: "txt" }, h("strong", {}, p.name), h("span", {}, p.what),
      h("span", { class: p.installed ? "ok" : "sub" }, busy ? inst.message : p.installed ? "Installed on this PC" : "Not installed"),
      !busy && inst.message && inst.ok != null && inst.message.startsWith(p.name) && !p.installed ? h("span", { class: "warn" }, inst.message) : null,
      p.installed ? h("span", { class: "sub" }, p.after) : null),
    h("div", { class: "row actions" },
      !p.installed && sp.winget ? h("button", { type: "button", class: "btn primary small", disabled: !!inst.running || null,
        onclick: () => installProgram(key) }, busy ? "Installing…" : "Install") : null,
      !p.installed && !sp.winget ? h("button", { type: "button", class: "btn small", onclick: () => api("POST", `/programs/${key}/open`) }, icon("open"), "Download page") : null,
      p.installed && key === "syncthing" ? h("button", { type: "button", class: "btn small", onclick: () => api("POST", "/programs/syncthing/open") }, icon("open"), "Open Syncthing") : null,
      p.phone.length ? h("button", { type: "button", class: "btn small", onclick: () => showPhoneApps(p) }, "For the phone…") : null));
  return row;
}

async function installProgram(key) {
  try { await api("POST", `/programs/${key}/install`); } catch (e) { toast(e.message, 8000); return; }
  toast("Installing… Windows may ask for permission.", 6000);
  const wait = async () => {
    let sp;
    try { sp = await loadSpace(true); } catch { return; }
    document.querySelectorAll(`[data-program="${key}"]`).forEach((el) => el.replaceWith(programRow(key, sp)));
    if (sp.installer.running) setTimeout(wait, 2000);
    else toast(sp.installer.message, 10000);
  };
  setTimeout(wait, 1500);
}

function showPhoneApps(p) {
  const back = $("#dialog");
  const close = () => { back.hidden = true; back.innerHTML = ""; document.removeEventListener("keydown", onKey, true); };
  const onKey = (e) => { if (e.key === "Escape") { e.stopPropagation(); close(); } };
  back.innerHTML = "";
  back.append(h("div", { class: "dialog phone-apps", role: "dialog", "aria-modal": "true", "aria-label": `${p.name} for the phone` },
    h("h2", {}, `${p.name} on the phone`),
    h("p", {}, "Scan the code with the phone’s camera to open the app’s page. ImageSorter cannot install apps on a phone."),
    h("div", { class: "qr-row" }, p.phone.map((l) => {
      const qr = h("div", { class: "qr", role: "img", "aria-label": `QR code: ${l.label}` });
      qr.innerHTML = l.qr;
      return h("figure", {}, qr, h("figcaption", {}, l.label));
    })),
    h("div", { class: "actions" }, h("button", { type: "button", class: "btn primary", onclick: close }, "Done"))));
  back.hidden = false;
  document.addEventListener("keydown", onKey, true);
  back.querySelector(".btn.primary").focus();
}

// Small "Install / For the phone" row under a set-up step (Settings → Phone).
function programActions(key) {
  const box = h("div", { class: "program-actions" });
  loadSpace().then((sp) => { if (sp.programs) box.append(programRow(key, sp)); }).catch(() => {});
  return box;
}

// If a download does not work: a mirror, and model files downloaded by hand. Models that do not load.
function fallbackPart() {
  const box = h("div", { class: "fallbacks" }, h("h3", {}, "If a download does not work"),
    h("p", { class: "sub" }, "Every model is checked with its fingerprint (SHA-256), wherever it comes from, so a copy cannot be changed. When Hugging Face does not answer, ImageSorter tries your mirror (if you set one) and then ImageSorter’s own copy on GitHub."));
  fillFallbacks(box);
  return box;
}

async function fillFallbacks(box) {
  let m, s;
  try { [m, s] = await Promise.all([api("GET", "/models/status"), api("GET", "/settings")]); } catch { return; }
  for (const x of m.models.filter((x) => x.broken)) {
    box.append(h("p", { class: "warn" }, tr("{0} does not load: ").replace("{0}", x.title), document.createTextNode(x.broken)));
  }
  box.append(h("div", { class: "setting" }, h("div", { class: "txt" }, h("strong", {}, "Mirror"),
    h("span", {}, s.model_mirror ? document.createTextNode(s.model_mirror) : "A Hugging Face mirror, tried first. Empty: none.")),
    h("div", { class: "row actions" },
      s.model_mirror ? h("button", { type: "button", class: "btn small", onclick: () => setMirror("") }, "Remove") : null,
      h("button", { type: "button", class: "btn small", onclick: chooseMirror }, "Change…"))));
  box.append(h("div", { class: "setting" }, h("div", { class: "txt" }, h("strong", {}, "Model files you downloaded yourself"),
    h("span", {}, "Download the files with a browser, put them in one folder and choose it. Only files that match exactly are taken.")),
    h("button", { type: "button", class: "btn small", onclick: importModels }, "Add from a folder…")));
}

async function chooseMirror() {
  const value = await dialog({ title: "Mirror", message: "The address of a Hugging Face mirror, like https://hf-mirror.com.",
    okLabel: "Save", input: { placeholder: "https://…" } });
  if (value) setMirror(value);
}

async function setMirror(value) {
  try { await api("POST", "/settings", { key: "model_mirror", value }); toast("Saved."); renderSettings(); } catch (e) { toast(e.message, 6000); }
}

async function importModels() {
  let folder;
  if (hasNative()) folder = await window.pywebview.api.pick_folder();
  else folder = await dialog({ title: "Folder with the model files", okLabel: "Add", input: { placeholder: "C:\\Users\\…\\Downloads" } });
  if (!folder) return;
  let r;
  try { r = await api("POST", "/models/import", { folder }); } catch (e) { toast(e.message, 8000); return; }
  if (!r.results.length) { toast("No model files in that folder match.", 8000); return; }
  const done = r.results.filter((x) => x.ready).map((x) => x.title);
  const part = r.results.filter((x) => !x.ready).map((x) => x.title);
  if (done.length) toast(tr("Added: {0}").replace("{0}", done.join(", ")), 8000);
  if (part.length) toast(tr("Some files are still missing for: {0}").replace("{0}", part.join(", ")), 10000);
  pollSoon();
  renderSettings();
}
