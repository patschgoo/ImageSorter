"use strict";
// What happens in a video or photo: the Settings card, the offer and download
// banner, the viewer's "What happens" section and the tag filter.
// Uses the helpers in app.js and audio.js (h, api, icon, S, downloadBar, ...) only when called,
// so it loads before app.js, which draws the tag filter on start.

async function enableUnderstand(on = true) {
  try {
    const r = await api("POST", "/understand/enable", { on });
    toast(r.status === "downloading" ? "Downloading the model that describes videos… you can keep using ImageSorter."
      : on ? "Describing your videos…" : "Describing videos and photos is off.");
    pollSoon();
    setTimeout(() => { if (S.view === "settings") renderSettings(); }, 400);
  } catch (e) { toast(e.message, 6000); }
}

async function cancelUnderstandDownload() {
  try { await api("POST", "/understand/cancel"); } catch (e) { toast(e.message); }
  pollSoon();
  setTimeout(() => { if (S.view === "settings") renderSettings(); }, 300);
}

async function chooseUnderstandModel(m) {
  const u = S.state?.understand;
  if (u?.described) {
    const ok = await dialog({
      title: `Use “${m.title}”?`,
      message: "Every video is described again with this model. Until then, the descriptions you have stay searchable.",
      okLabel: m.ready ? "Use" : `Download ${fmtSize(m.bytes)}`,
    });
    if (!ok) return;
  }
  try {
    const r = await api("POST", "/understand/model", { model: m.id });
    toast(r.status === "downloading" ? "Downloading the model…" : "Saved.");
    pollSoon();
    setTimeout(renderSettings, 300);
  } catch (e) { toast(e.message); }
}

function renderUnderstandSettings(st) {
  const u = st.understand;
  const card = h("div", { class: "card" }, h("h2", {}, "What happens in videos"));
  if (!u) return card;
  card.append(h("p", {}, "Writes a short description of each video, part by part, and gives it tags, so you can search for “kids opening presents” or “boat trip”. ",
    "The model is downloaded once from Hugging Face; after that everything runs on this PC and nothing is uploaded."));
  const dl = u.download;
  const input = h("input", { type: "checkbox", role: "switch", "aria-label": "Describe videos", ...(u.enabled ? { checked: true } : {}) });
  input.addEventListener("change", () => enableUnderstand(input.checked));
  const status = u.enabled && u.ready
    ? `${fmtNum(u.done)} of ${fmtNum(u.total)} described · ${plural(u.tags, "tag")}`
    : dl.running ? "Downloading the model…" : u.bytes ? `Downloads the model once (${fmtSize(u.bytes)}).` : "The model is downloaded.";
  card.append(h("div", { class: "setting" },
    h("div", { class: "txt" }, h("strong", {}, "Describe videos"), h("span", {}, status),
      dl.running ? downloadBar(dl) : null),
    dl.running ? h("button", { type: "button", class: "btn small", onclick: cancelUnderstandDownload }, "Cancel") : null,
    h("label", { class: "switch" }, input, h("span", { class: "track" }))));
  if (dl.error && !dl.running) card.append(h("p", { class: "warn" }, dl.error));

  const photos = h("input", { type: "checkbox", role: "switch", "aria-label": "Describe photos too", ...(u.photos ? { checked: true } : {}) });
  photos.addEventListener("change", async () => {
    try { await api("POST", "/understand/photos", { on: photos.checked }); toast("Saved."); pollSoon(); } catch (e) { toast(e.message); }
  });
  const gpu = st.search?.gpu;
  card.append(h("div", { class: "setting" },
    h("div", { class: "txt" }, h("strong", {}, "Describe photos too"),
      h("span", {}, gpu ? "Uses the graphics card, like the videos."
        : `On the processor alone this takes several seconds per photo${u.photos ? "." : ", so it is off at first."}`)),
    h("label", { class: "switch" }, photos, h("span", { class: "track" }))));

  const lang = h("select", { "aria-label": "Language of descriptions and tags", class: "small" },
    Object.entries(u.languages).map(([k, v]) => h("option", { value: k, ...(k === u.language ? { selected: true } : {}) }, v)));
  lang.addEventListener("change", async () => {
    if (u.described) {
      const ok = await dialog({ title: `Descriptions in ${u.languages[lang.value]}?`,
        message: "Every video (and photo, if on) is described again. Until then, the descriptions you have stay searchable.",
        okLabel: "Describe again" });
      if (!ok) { lang.value = u.language; return; }
    }
    try { await api("POST", "/understand/language", { language: lang.value }); toast("Saved."); pollSoon(); } catch (e) { toast(e.message); }
    setTimeout(renderSettings, 300);
  });
  card.append(h("div", { class: "setting" },
    h("div", { class: "txt" }, h("strong", {}, "Language"),
      h("span", {}, "Of the descriptions and tags. Search them in the same language; smart search finds pictures in any language.")),
    lang));

  if (u.models.length > 1) {
    card.append(h("h3", {}, "Model"));
    for (const m of u.models) {
      const active = u.model === m.id;
      card.append(h("div", { class: `choice ${active ? "on" : ""}` },
        h("div", { class: "txt" }, h("strong", {}, m.title), h("span", {}, m.blurb),
          h("span", { class: "sub" }, m.ready ? "Downloaded" : `${fmtSize(m.bytes)} download`)),
        h("div", { class: "actions" }, active ? h("span", { class: "pill" }, "In use")
          : h("button", { type: "button", class: "btn small", disabled: dl.running ? true : null, onclick: () => chooseUnderstandModel(m) }, "Use"))));
    }
  }

  card.append(h("div", { class: "setting" },
    h("div", { class: "txt" }, h("strong", {}, "Forget the descriptions"),
      h("span", {}, "Deletes every description and tag from the index, and turns this off. Your files are not touched.")),
    h("button", { type: "button", class: "btn small danger", disabled: u.described ? null : true, onclick: async () => {
      const ok = await dialog({ title: "Forget the descriptions?", message: "Every description and tag is deleted. Turning this on again describes everything again.", okLabel: "Forget", danger: true });
      if (!ok) return;
      try { await api("POST", "/understand/forget"); toast("Deleted."); pollSoon(); setTimeout(renderSettings, 300); } catch (e) { toast(e.message); }
    } }, "Forget")));
  const anyModel = u.models.some((m) => m.ready);
  card.append(h("div", { class: "setting" },
    h("div", { class: "txt" }, h("strong", {}, "Remove the model"), h("span", {}, "Frees its disk space and turns this off. The descriptions stay searchable.")),
    h("button", { type: "button", class: "btn small danger", disabled: anyModel && !dl.running ? null : true, onclick: async () => {
      const ok = await dialog({ title: "Remove the model?", message: "It can be downloaded again any time.", okLabel: "Remove", danger: true });
      if (!ok) return;
      try { await api("POST", "/understand/remove"); toast("Model removed."); pollSoon(); setTimeout(renderSettings, 300); } catch (e) { toast(e.message); }
    } }, "Remove")));
  card.append(h("p", { class: "sub" }, "Descriptions and tags can be wrong. They come from the pictures and, once speech is written down, from what is said. ",
    "Models: Qwen3-VL 2B and Qwen3.5 2B (Alibaba Qwen, Apache 2.0)."));
  return card;
}

function understandBanner(st, box) {
  const u = st.understand;
  if (!u) return;
  const dl = u.download;
  if (dl.running) {
    if (S.view === "settings") return;
    box.append(h("div", { class: "banner info" },
      h("span", { class: "grow" }, h("strong", {}, "Downloading the model that describes videos… "), ...downloadBar(dl)),
      h("button", { type: "button", class: "btn small", onclick: cancelUnderstandDownload }, "Cancel")));
  } else if (dl.error && u.enabled) {
    box.append(h("div", { class: "banner" },
      h("span", { class: "grow" }, h("strong", {}, "The download of the description model stopped. "), dl.error),
      h("button", { type: "button", class: "btn primary small", onclick: () => enableUnderstand(true) }, "Try again")));
  } else if (!u.enabled && st.library.videos > 0 && st.search?.ready &&
      // One offer at a time: this one comes after the speech offer was answered.
      (st.audio?.enabled || localStorage.getItem("hideAudioOffer") === "1") &&
      localStorage.getItem("hideUnderstandOffer") !== "1") {
    box.append(h("div", { class: "banner offer" },
      h("span", { class: "ico" }, icon("video")),
      h("span", { class: "grow" }, h("strong", {}, "Know what happens in each video. "),
        "Get a short description of every part, and tags like “beach” or “birthday”, to find the right clip quickly. ",
        u.bytes ? `One-time download of ${fmtSize(u.bytes)}; everything then runs on this PC.` : "Everything runs on this PC."),
      h("button", { type: "button", class: "btn primary small", onclick: () => enableUnderstand(true) }, "Turn on"),
      h("button", { type: "button", class: "btn small", onclick: () => { localStorage.setItem("hideUnderstandOffer", "1"); renderBanner(st); } }, "Not now")));
  }
}

function onUnderstandState(prev, st) {
  if (!prev || S.view !== "settings") return;
  const a = prev.understand || {}, b = st.understand || {};
  if (a.enabled !== b.enabled || a.ready !== b.ready || a.download?.running !== b.download?.running ||
      (b.download?.running && Date.now() - (S.lastUnderstand || 0) > 1500) ||
      (b.done !== a.done && Date.now() - (S.lastUnderstand || 0) > 5000)) {
    S.lastUnderstand = Date.now();
    renderSettings();
  }
}

// ---------------------------------------------------------------------------
// Tags in the library filter
// ---------------------------------------------------------------------------
function filterByTag(tag, alone = false) {
  if (S.viewer >= 0) closeViewer();
  S.filters.tag = S.filters.tag === tag && !alone ? "" : tag;
  if (alone) {     // from the viewer: everything with this tag, not the search that led there
    S.filters.q = "";
    S.similar = null;
    $("#q").value = "";
  }
  showView("library");
  $("#main").scrollTop = 0;
  renderFacets();
  loadMore(true);
}

function renderTagFacets(fc) {
  const box = $("#tags");
  box.innerHTML = "";
  const tags = fc.tags || [];
  if (!tags.length && !S.filters.tag) return;
  const shown = S.showAllTags ? tags : tags.slice(0, 12);
  if (S.filters.tag && !shown.some((t) => t.key === S.filters.tag)) shown.unshift({ key: S.filters.tag, count: null });
  for (const t of shown) {
    box.append(h("button", {
      type: "button", class: "chip tag", "aria-pressed": String(S.filters.tag === t.key), onclick: () => filterByTag(t.key),
    }, t.key, t.count !== null ? h("span", { class: "n" }, fmtNum(t.count)) : null));
  }
  if (tags.length > 12) {
    box.append(h("button", { type: "button", class: "link small", onclick: () => { S.showAllTags = !S.showAllTags; renderTagFacets(fc); } },
      S.showAllTags ? "Fewer tags" : `All ${tags.length} tags`));
  }
}

// ---------------------------------------------------------------------------
// Viewer
// ---------------------------------------------------------------------------
function understoodInPanel(d, it) {
  const u = d.understood;
  const box = h("div", { class: "understood" }, h("h3", {}, d.kind === "video" ? "What happens" : "What is in it"));
  if (u.summary) box.append(h("p", { class: "summary" }, u.summary));
  if (d.kind === "video" && u.parts.length > 1) {
    const playAt = (t) => {
      const v = viewer.querySelector("video");
      if (!v) return;
      v.currentTime = Math.max(0, t);
      v.play().catch(() => {});
    };
    const rows = u.parts.map((p) => h("button", {
      type: "button", class: `line ${it.seen && it.at !== undefined && Math.abs(p.t0 - it.at) < 0.05 ? "hit" : ""}`,
      "data-t0": p.t0, "data-t1": p.t1, title: "Play from here", onclick: () => playAt(p.t0),
    }, h("span", { class: "t" }, fmtDuration(p.t0)), h("span", {}, p.text)));
    const list = h("div", { class: "transcript parts" }, rows);
    setTimeout(() => {
      const v = viewer.querySelector("video");
      if (v) {
        v.addEventListener("timeupdate", () => {
          const t = v.currentTime;
          for (const r of rows) r.classList.toggle("now", t >= +r.dataset.t0 && t < +r.dataset.t1);
        });
      }
    }, 0);
    box.append(list);
  }
  if (u.tags.length) {
    box.append(h("div", { class: "chips tags" }, u.tags.map((t) => h("button", {
      type: "button", class: "chip tag small", "aria-pressed": String(S.filters.tag === t), title: `Show everything tagged “${t}”`,
      onclick: () => filterByTag(t, true),
    }, t))));
  }
  return box;
}
