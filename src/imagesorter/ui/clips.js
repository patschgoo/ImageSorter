"use strict";
// Save a video moment as its own video, or send it to a video editor (clips.py). In the viewer,
// "Save this moment…" picks the part (start, end) and what it is for: by default a plain MP4 that
// opens in any app (no editor needed); for DaVinci Resolve, Premiere Pro or Final Cut Pro also an edit
// list that points at the original, or a trimmed copy. The clip bin collects moments from several
// videos: one video with all of them joined, or one timeline. On a NAS it is a zip download.

const CLIPS = { bin: 0, editor: null, folder: localStorage.getItem("clipFolder") || "", poll: null };

const CLIP_EDITORS = [
  ["video", "Any app"],
  ["resolve", "DaVinci Resolve"],
  ["premiere", "Premiere Pro"],
  ["fcp", "Final Cut Pro"],
  ["other", "Other (EDL)"],
];
const CLIP_HOWS = [
  ["list", "Edit list", "No copy: your editor opens the original video right at this moment. Takes no space."],
  ["exact", "Trimmed copy, exact", "A new video file of only this part, re-encoded. Takes about a minute."],
  ["fast", "Trimmed copy, fast", "Cut without re-encoding: starts at the nearest keyframe, up to a few seconds earlier."],
];

// The same rule as clips.around(): from 7 s before to 10 s after, all of a short video.
function clipAround(duration, at) {
  duration = duration || 0;
  if (duration && duration <= 20) return [0, duration];
  let start = Math.max(0, (at || 0) - 7), end = start + 17;
  if (duration && end > duration) { end = duration; start = Math.max(0, duration - 17); }
  return [Math.round(start * 10) / 10, Math.round(end * 10) / 10];
}

// 0:29.5: a time in the video, to a tenth of a second when it has one.
function fmtClipTime(s) {
  const tenth = Math.round((s || 0) * 10) % 10;
  return fmtDuration(Math.floor(s || 0)) + (tenth ? `.${tenth}` : "");
}
function parseClipTime(text) {
  const parts = String(text).trim().replace(",", ".").split(":").map(Number);
  if (!parts.length || parts.some((n) => !isFinite(n) || n < 0)) return null;
  return parts.reduce((a, n) => a * 60 + n, 0);
}

function clipsBinLabel() { return CLIPS.bin ? `Clip bin (${fmtNum(CLIPS.bin)})` : "Clip bin"; }

// In the viewer's panel, for a video.
function clipsInPanel(d, it) {
  if (d.kind !== "video" || d.preview.type === "offline") return null;
  const now = () => {
    const v = viewer.querySelector("video");
    return v && v.currentTime > 0.5 ? v.currentTime : it.at || 0;
  };
  const binBtn = h("button", { type: "button", class: "btn", onclick: openClipBin }, icon("layers"), clipsBinLabel());
  return h("div", { class: "row clip-row" },
    h("button", { type: "button", class: "btn primary", onclick: () => {
      const [start, end] = clipAround(d.duration, now());
      const v = viewer.querySelector("video");
      if (v) v.pause();
      sendToEditor({ single: { it, d, start, end } });
    } }, icon("video"), "Save this moment…"),
    h("button", { type: "button", class: "btn", onclick: async () => {
      try {
        const r = await api("POST", "/clips", { id: it.id, at: now() });
        CLIPS.bin = r.bin;
        binBtn.lastChild.textContent = tr(clipsBinLabel());
        toast(`Added ${fmtClipTime(r.start)} – ${fmtClipTime(r.end)} to the clip bin.`);
      } catch (e) { toast(e.message, 6000); }
    } }, icon("plus"), "Add to clip bin"),
    binBtn);
}

function clipDialog(label, cls = "") {
  const back = $("#dialog");
  back.innerHTML = "";
  const box = h("div", { class: `dialog clips ${cls}`, role: "dialog", "aria-modal": "true", "aria-label": label });
  back.append(box);
  back.hidden = false;
  const onKey = (e) => { if (e.key === "Escape") { e.stopPropagation(); close(); } };
  const close = () => {
    back.hidden = true; back.innerHTML = "";
    document.removeEventListener("keydown", onKey, true);
    clearInterval(CLIPS.poll);
  };
  document.addEventListener("keydown", onKey, true);
  return { box, close };
}

// The part of the video: a bar over the whole video with two handles, the times, and frames of the part.
function trimPart(it, d, part, onChange) {
  const dur = d.duration || Math.max(part.end, 1);
  const video = h("video", { src: withToken(d.preview.url), preload: "metadata", playsinline: true, controls: true, class: "clip-video" });
  video.addEventListener("loadedmetadata", () => { video.currentTime = part.start; }, { once: true });
  video.addEventListener("timeupdate", () => {
    if (video._part && video.currentTime >= part.end) { video.pause(); video._part = false; }
    head.style.left = `${(100 * video.currentTime) / dur}%`;
  });
  const sel = h("div", { class: "clip-sel" });
  const hIn = h("button", { type: "button", class: "clip-handle in", "aria-label": "Start" });
  const hOut = h("button", { type: "button", class: "clip-handle out", "aria-label": "End" });
  const head = h("div", { class: "clip-head" });
  const bar = h("div", { class: "clip-bar" }, sel, head, hIn, hOut);
  const strip = h("div", { class: "clip-strip" });
  const startIn = h("input", { type: "text", class: "mono", inputmode: "decimal", "aria-label": "Start" });
  const endIn = h("input", { type: "text", class: "mono", inputmode: "decimal", "aria-label": "End" });
  const length = h("strong", {});
  let stripTimer = null;
  const draw = () => {
    sel.style.left = `${(100 * part.start) / dur}%`;
    sel.style.width = `${(100 * (part.end - part.start)) / dur}%`;
    hIn.style.left = `${(100 * part.start) / dur}%`;
    hOut.style.left = `${(100 * part.end) / dur}%`;
    if (document.activeElement !== startIn) startIn.value = fmtClipTime(part.start);
    if (document.activeElement !== endIn) endIn.value = fmtClipTime(part.end);
    length.textContent = `${fmtDec(part.end - part.start, 1).replace(/[.,]0$/, "")} s`;
    clearTimeout(stripTimer);
    stripTimer = setTimeout(() => {
      const n = 8, step = (part.end - part.start) / (n - 1);
      strip.replaceChildren(...Array.from({ length: n }, (_, i) => {
        const t = Math.round((part.start + i * step) * 10) / 10;
        return h("button", { type: "button", class: "clip-frame", "aria-label": `Play from ${fmtClipTime(t)}`,
          onclick: () => { video.currentTime = t; } }, h("img", { src: frameUrl(it.id, t), alt: "", loading: "lazy" }));
      }));
    }, 350);
    onChange();
  };
  const set = (which, t) => {
    t = Math.max(0, Math.min(dur, Math.round(t * 10) / 10));
    if (which === "start") part.start = Math.min(t, part.end - 0.5);
    else part.end = Math.max(t, part.start + 0.5);
    part.start = Math.max(0, part.start);
    part.end = Math.min(dur, part.end);
    draw();
  };
  for (const [handle, which] of [[hIn, "start"], [hOut, "end"]]) {
    handle.addEventListener("pointerdown", (e) => {
      handle.setPointerCapture(e.pointerId);
      const move = (ev) => {
        const r = bar.getBoundingClientRect();
        set(which, ((ev.clientX - r.left) / r.width) * dur);
        video.currentTime = which === "start" ? part.start : part.end;
      };
      handle.addEventListener("pointermove", move);
      handle.addEventListener("pointerup", () => handle.removeEventListener("pointermove", move), { once: true });
    });
    handle.addEventListener("keydown", (e) => {
      const by = e.shiftKey ? 1 : 0.1;
      if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
        e.preventDefault();
        set(which, (which === "start" ? part.start : part.end) + (e.key === "ArrowLeft" ? -by : by));
        video.currentTime = which === "start" ? part.start : part.end;
      }
    });
  }
  bar.addEventListener("click", (e) => {
    if (e.target !== bar && e.target !== sel) return;
    const r = bar.getBoundingClientRect();
    video.currentTime = ((e.clientX - r.left) / r.width) * dur;
  });
  for (const [input, which] of [[startIn, "start"], [endIn, "end"]]) {
    input.addEventListener("change", () => {
      const t = parseClipTime(input.value);
      if (t !== null) set(which, t);
      input.value = fmtClipTime(which === "start" ? part.start : part.end);
    });
  }
  const playPart = () => { video.currentTime = part.start; video._part = true; video.play().catch(() => {}); };
  const box = h("div", { class: "clip-trim" },
    video,
    bar,
    h("div", { class: "clip-times" },
      h("label", {}, h("span", { class: "sub" }, "Start"), startIn,
        h("button", { type: "button", class: "btn small", onclick: () => set("start", video.currentTime) }, "Set to now")),
      h("label", {}, h("span", { class: "sub" }, "End"), endIn,
        h("button", { type: "button", class: "btn small", onclick: () => set("end", video.currentTime) }, "Set to now")),
      h("div", {}, h("span", { class: "sub" }, "Length"), length),
      h("button", { type: "button", class: "btn small", onclick: playPart }, icon("play"), "Play the part")),
    strip,
    h("p", { class: "sub" }, "Drag the amber handles, or type the times. Tap a frame to look at it; Space plays the part."));
  box.addEventListener("keydown", (e) => {
    if (e.key === " " && !["INPUT", "BUTTON", "VIDEO"].includes(e.target.tagName)) { e.preventDefault(); playPart(); }
  });
  draw();
  return box;
}

// opts.single: { it, d, start, end, clip? } — one moment (clip: a moment of the bin being changed);
// opts.bin: the bin's moments, sent as one timeline.
async function sendToEditor(opts) {
  let info = { editor: null, nas: isServer() };
  try { info = await api("GET", "/clips"); CLIPS.bin = info.bin.length; } catch { /* the defaults do */ }
  const nas = !!info.nas;
  const pick = {
    how: nas ? "exact" : localStorage.getItem("clipHow") || "list",
    editor: info.editor || localStorage.getItem("clipEditor") || "video",
    extra: +(localStorage.getItem("clipExtra") || 2),
  };
  if (nas && pick.how === "list") pick.how = "exact";
  const one = opts.single;
  const part = one ? { start: one.start, end: one.end } : null;
  const title = one ? (one.clip ? "Change the moment" : "Save this moment") : `Save ${plural(opts.bin.length, "moment")} together`;
  const { box, close } = clipDialog(title, one ? "wide" : "");
  const defName = one
    ? (one.d.files.find((f) => f.online)?.path || one.d.files[0]?.path || "Moment").split(/[\\/]/).pop().replace(/\.[^.]+$/, "")
    : `Moments ${(opts.bin[0]?.taken || "").slice(0, 10)}`.trim();
  const nameIn = h("input", { type: "text", value: localStorage.getItem("clipName:" + defName) || defName, "aria-label": "Name", maxlength: "80" });
  const folderText = h("span", { class: "mono" }, CLIPS.folder || tr("No folder chosen yet"));
  const extraRow = h("div", { class: "clip-opt" });
  const howRow = h("div", { class: "clip-opt" });
  const forNote = h("p", { class: "sub" });
  const sumLine = h("p", { class: "sub" });
  const refresh = () => {
    const video = pick.editor === "video";
    howRow.hidden = video;
    extraRow.hidden = video || pick.how === "list";
    forNote.textContent = tr(video
      ? (one ? "One MP4 video of the moment. It opens in any app: Clipchamp, Photos, VLC, or your phone."
        : "One MP4 video with all the moments, one after the other. It opens in any app: Clipchamp, Photos, VLC, or your phone.")
      : "Also writes a file your editor imports, so you can keep cutting there.");
    if (!one) {
      const secs = opts.bin.reduce((a, c) => a + (c.end - c.start), 0);
      sumLine.textContent = tr(`${plural(opts.bin.length, "moment")}, ${fmtDuration(secs)} in all`);
    }
  };
  const seg = (items, key, after) => h("div", { class: "segmented wrap", role: "group" }, items.map(([k, label]) =>
    h("button", { type: "button", "aria-pressed": String(pick[key] === k), onclick: (e) => {
      pick[key] = k;
      e.currentTarget.parentNode.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(b === e.currentTarget)));
      if (after) after();
    } }, label)));
  extraRow.append(h("div", { class: "clip-opt-head" }, h("strong", {}, "Extra seconds for editing"),
    h("span", { class: "sub" }, "Before and after, so you have room for transitions. The timeline still starts at the moment.")),
    seg([[0, "None"], [2, "2 s"], [5, "5 s"]], "extra"));
  if (pick.how === "list" && nas) pick.how = "exact";
  const hows = h("div", { class: "radio-list", role: "radiogroup", "aria-label": "How" }, CLIP_HOWS.map(([k, label, note]) => {
    const input = h("input", { type: "radio", name: "clip-how", value: k, ...(pick.how === k ? { checked: true } : {}), ...(nas && k === "list" ? { disabled: true } : {}) });
    input.addEventListener("change", () => { pick.how = k; refresh(); });
    return h("label", { class: "radio-row" }, input, h("span", {}, h("strong", {}, label),
      h("span", { class: "sub" }, nas && k === "list" ? "Not on a NAS: the list would point at the NAS's own folders." : note)));
  }));

  howRow.append(h("strong", {}, "How"), hows);
  const parts = [h("h2", {}, title)];
  if (one) parts.push(trimPart(one.it, one.d, part, refresh));
  else parts.push(sumLine);
  if (!one?.clip) {
    parts.push(h("div", { class: "clip-opts" },
      h("div", { class: "clip-opt" }, h("strong", {}, "For"), seg(CLIP_EDITORS, "editor", refresh), forNote),
      howRow,
      extraRow,
      h("div", { class: "clip-opt" }, h("strong", {}, "Name"), nameIn),
      nas ? null : h("div", { class: "clip-opt" }, h("strong", {}, "Save to"),
        h("div", { class: "clip-folder" }, folderText, h("button", { type: "button", class: "btn small", onclick: async () => {
          const f = await chooseClipFolder();
          if (f) folderText.textContent = f;
        } }, "Change…")))));
  }
  const send = async () => {
    if (!nas && !CLIPS.folder && !(await chooseClipFolder())) return;
    const body = { how: pick.how, editor: pick.editor, extra: pick.extra, name: nameIn.value.trim() || defName, folder: CLIPS.folder };
    if (one) Object.assign(body, { id: one.it.id, start: part.start, end: part.end });
    else body.bin = true;
    localStorage.setItem("clipHow", pick.how);
    localStorage.setItem("clipEditor", pick.editor);
    localStorage.setItem("clipExtra", String(pick.extra));
    if (body.name !== defName) localStorage.setItem("clipName:" + defName, body.name);
    try {
      await api("POST", "/clips/export", body);
    } catch (e) { toast(e.message, 7000); return; }
    showClipProgress(box, close);
  };
  const actions = h("div", { class: "actions" }, h("button", { type: "button", class: "btn", onclick: close }, "Cancel"));
  if (one?.clip) {
    actions.append(h("button", { type: "button", class: "btn primary", onclick: async () => {
      try { await api("POST", `/clips/${one.clip}`, { start: part.start, end: part.end }); } catch (e) { toast(e.message, 6000); return; }
      close();
      openClipBin();
    } }, "Save"));
  } else {
    if (one) actions.append(h("button", { type: "button", class: "btn", onclick: async () => {
      try {
        const r = await api("POST", "/clips", { id: one.it.id, start: part.start, end: part.end });
        CLIPS.bin = r.bin;
        toast(`Added to the clip bin (${plural(r.bin, "moment")}).`);
        close();
      } catch (e) { toast(e.message, 6000); }
    } }, icon("plus"), "Add to clip bin"));
    actions.append(h("button", { type: "button", class: "btn primary", onclick: send }, nas ? "Make the download" : "Save"));
  }
  parts.push(actions);
  box.append(...parts);
  refresh();
  box.querySelector(".btn.primary").focus();
}

async function chooseClipFolder() {
  let folder = null;
  if (hasNative()) folder = await window.pywebview.api.pick_folder();
  else folder = await dialogKeep({ title: "Save to which folder?", message: "Type or paste the folder path, for example D:\\Edits.", okLabel: "Use this folder", input: { placeholder: "D:\\Edits", value: CLIPS.folder } });
  if (!folder) return null;
  CLIPS.folder = folder;
  localStorage.setItem("clipFolder", folder);
  return folder;
}

// dialog() takes over #dialog; here the send dialog must stay, so ask in a second layer.
function dialogKeep(o) {
  const back = $("#dialog");
  const kept = [...back.childNodes];
  return dialog(o).then((v) => { back.replaceChildren(...kept); back.hidden = false; return v; });
}

function showClipProgress(box, close) {
  const bar = h("div", { class: "bar", role: "progressbar", "aria-label": "Sending" }, h("span", { style: "width:0%" }));
  const line = h("p", {}, "Getting the moments ready…");
  box.replaceChildren(h("h2", {}, "Saving the moments…"), line, bar,
    h("div", { class: "actions" },
      h("button", { type: "button", class: "btn", onclick: () => api("POST", "/clips/cancel").catch(() => {}) }, "Stop"),
      h("button", { type: "button", class: "btn", onclick: close }, "Keep using ImageSorter")));
  clearInterval(CLIPS.poll);
  CLIPS.poll = setInterval(async () => {
    let r;
    try { r = await api("GET", "/clips"); } catch { return; }
    const x = r.export;
    if (x.phase === "running") {
      const pct = x.total ? Math.round((100 * x.done) / x.total) : 0;
      bar.firstChild.style.width = `${pct}%`;
      line.textContent = tr(x.how === "list" ? "Writing the edit list…" : `Cutting ${fmtNum(Math.min(x.done + 1, x.total))} of ${fmtNum(x.total)}…`);
      return;
    }
    clearInterval(CLIPS.poll);
    if (box.isConnected) showClipDone(box, close, x, r.nas);
  }, 700);
}

const CLIP_STEPS = {
  video: () => "Double-click it to watch it, or open it in Clipchamp, Photos or any video app to cut it further.",
  resolve: (f) => `In DaVinci Resolve: File → Import → Timeline… and pick ${f}.`,
  premiere: (f) => `In Premiere Pro: File → Import… and pick ${f}. The sequence appears in the project.`,
  fcp: (f) => `In Final Cut Pro: File → Import → XML… and pick ${f}.`,
  other: (f) => `Import ${f} in your editor, then link it to the videos.`,
};
const CLIP_FILE_NOTES = {
  xml: "Timeline for Resolve and Premiere (Final Cut 7 XML)",
  fcpxml: "Project for Final Cut Pro (FCPXML)",
  edl: "The same list as an EDL, for other programs",
  copy: "Trimmed copy of the moment",
  video: "MP4 video, opens in any app",
};

function showClipDone(box, close, x, nas) {
  if (x.phase !== "done") {
    box.replaceChildren(h("h2", {}, x.phase === "stopped" ? "Stopped" : "That did not work"), h("p", {}, x.error || ""),
      h("div", { class: "actions" }, h("button", { type: "button", class: "btn primary", onclick: close }, "Close")));
    return;
  }
  const list = x.files.find((f) => f.kind === (x.editor === "fcp" ? "fcpxml" : x.editor === "other" ? "edl" : "xml")) || x.files[x.files.length - 1];
  const editor = (CLIP_EDITORS.find(([k]) => k === x.editor) || [, "your editor"])[1];
  const video = x.editor === "video";
  box.replaceChildren(...[
    h("h2", {}, video ? "Your video is ready" : x.editor === "other" ? "Ready for your editor" : `Ready for ${editor}`),
    h("div", { class: "clip-files" }, x.files.map((f) => h("div", { class: "file" },
      h("span", { class: "mono" }, nm(f.name)), h("span", { class: "sub" }, CLIP_FILE_NOTES[f.kind] || "")))),
    h("p", {}, nas ? "Unzip the download into one folder, then: " : "", CLIP_STEPS[x.editor](nm(list.name))),
    x.skipped ? h("p", { class: "sub" }, `${plural(x.skipped, "moment")} left out: the drive is not connected.`) : null,
    x.broken ? h("p", { class: "sub" }, `${plural(x.broken, "moment")} left out: the video cannot be read.`) : null,
    h("p", { class: "sub" }, x.how === "list" && !video
      ? "The videos stay where they are. If you move them later (also with Sort folders), send the moments again."
      : "The originals are not changed."),
    h("div", { class: "actions" },
      nas ? h("a", { class: "btn primary", href: withToken("/api/clips/zip"), download: "" }, icon("download"), "Download")
        : video ? h("button", { type: "button", class: "btn primary", onclick: () => api("POST", "/clips/open", { file: true }).catch((e) => toast(e.message)) }, icon("play"), "Watch it") : null,
      nas ? null : h("button", { type: "button", class: `btn ${video ? "" : "primary"}`, onclick: () => api("POST", "/clips/open").catch((e) => toast(e.message)) }, icon("folder"), "Open the folder"),
      h("button", { type: "button", class: "btn", onclick: close }, "Close")),
  ].filter(Boolean));
  sessionStorage.setItem("clipSeen", String(x.at));
}

async function openClipBin() {
  let r;
  try { r = await api("GET", "/clips"); } catch (e) { toast(e.message, 6000); return; }
  CLIPS.bin = r.bin.length;
  const { box, close } = clipDialog("Clip bin");
  const items = r.bin;
  const secs = items.reduce((a, c) => a + (c.end - c.start), 0);
  const list = h("ol", { class: "clip-list" });
  const move = async (i, by) => {
    const j = i + by;
    if (j < 0 || j >= items.length) return;
    [items[i], items[j]] = [items[j], items[i]];
    try { await api("POST", "/clips/order", { clips: items.map((c) => c.clip) }); } catch (e) { toast(e.message); }
    close(); openClipBin();
  };
  items.forEach((c, i) => list.append(h("li", { class: "clip-item" },
    h("img", { src: frameUrl(c.id, Math.round(((c.start + c.end) / 2) * 10) / 10), alt: "" }),
    h("div", { class: "grow" },
      h("div", {}, c.label ? nm(c.label) : nm(c.name)),
      h("div", { class: "sub" }, `${fmtClipTime(c.start)} – ${fmtClipTime(c.end)} · `, nm(c.name),
        c.source === "phone" ? h("span", { class: "tag" }, " · ", tr("From the phone")) : null,
        c.online ? null : h("span", {}, " · ", tr("Drive not connected")))),
    h("div", { class: "clip-item-btns" },
      h("button", { type: "button", class: "btn small", "aria-label": "Earlier", disabled: i === 0, onclick: () => move(i, -1) }, "↑"),
      h("button", { type: "button", class: "btn small", "aria-label": "Later", disabled: i === items.length - 1, onclick: () => move(i, 1) }, "↓"),
      h("button", { type: "button", class: "btn small", disabled: !c.online, onclick: async () => {
        let d;
        try { d = await api("GET", `/media/${c.id}`); } catch (e) { toast(e.message); return; }
        sendToEditor({ single: { it: { id: c.id, kind: "video" }, d, start: c.start, end: c.end, clip: c.clip } });
      } }, "Change"),
      h("button", { type: "button", class: "btn small", onclick: async () => {
        try { await api("DELETE", `/clips/${c.clip}`); } catch (e) { toast(e.message); return; }
        close(); openClipBin();
      } }, "Remove")))));
  box.append(
    h("h2", {}, items.length ? `Clip bin: ${plural(items.length, "moment")}, ${fmtDuration(secs)}` : "Clip bin"),
    items.length ? h("p", { class: "sub" }, "This is the order in the video or timeline. Moments you mark on the phone show up here too.")
      : h("p", {}, "No moments yet. Open a video and press Add to clip bin, or mark one on the phone."),
    ...(items.length ? [list] : []),
    h("div", { class: "actions" },
      items.length ? h("button", { type: "button", class: "btn", onclick: async () => {
        if (!(await dialogKeep({ title: "Clear the clip bin?", message: "The moments are taken out of the bin. The videos are not changed.", okLabel: "Clear", danger: true }))) return;
        try { await api("POST", "/clips/clear", {}); } catch (e) { toast(e.message); return; }
        CLIPS.bin = 0;
        close();
      } }, "Clear") : null,
      h("button", { type: "button", class: "btn", onclick: close }, "Close"),
      items.length ? h("button", { type: "button", class: "btn primary", onclick: () => sendToEditor({ bin: items }) }, "Save all as one video…") : null));
}

// Above the library: moments waiting in the bin (also from the phone), and a send that finished
// while its window was closed.
function clipsBanner(st, box) {
  const c = st.clips;
  if (!c) return;
  CLIPS.bin = c.bin;
  const x = c.export || {};
  if (x.phase === "running" && $("#dialog").hidden) {
    box.append(h("div", { class: "banner info" }, h("span", { class: "grow" }, h("strong", {}, "Saving the moments… "),
      `${fmtNum(x.done)} of ${fmtNum(x.total)}`)));
  } else if (["done", "failed", "stopped"].includes(x.phase) && sessionStorage.getItem("clipSeen") !== String(x.at) && $("#dialog").hidden) {
    box.append(h("div", { class: "banner info" },
      h("span", { class: "grow" }, h("strong", {}, x.phase === "done" ? "The moments are saved. " : "Saving stopped. "), x.error || nm(x.folder || "")),
      h("button", { type: "button", class: "btn small", onclick: () => {
        const { box: b, close } = clipDialog("Save this moment");
        showClipDone(b, close, x, st.setup?.server || isServer());
      } }, "Show"),
      h("button", { type: "button", class: "btn small", onclick: () => { sessionStorage.setItem("clipSeen", String(x.at)); renderBanner(st); } }, "Close")));
  }
  if (c.bin && sessionStorage.getItem("clipBinSeen") !== String(c.bin)) {
    box.append(h("div", { class: "banner info" },
      h("span", { class: "ico" }, icon("video")),
      h("span", { class: "grow" }, h("strong", {}, `Clip bin: ${plural(c.bin, "moment")}. `), "Ready to become one video, or a timeline for your video editor."),
      h("button", { type: "button", class: "btn primary small", onclick: openClipBin }, "Open"),
      h("button", { type: "button", class: "btn small", onclick: () => { sessionStorage.setItem("clipBinSeen", String(c.bin)); renderBanner(st); } }, "Not now")));
  }
}
