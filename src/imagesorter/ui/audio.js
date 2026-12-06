"use strict";
// Speech and sounds: the Settings card, the offer and download banner, and
// what the viewer shows about what is said in a video.
// Uses the helpers in app.js (h, api, icon, S, ...).

const LANGS = (() => { try { return new Intl.DisplayNames(["en"], { type: "language" }); } catch { return null; } })();
const langName = (code) => { try { return (code && LANGS?.of(code)) || code || ""; } catch { return code || ""; } };

async function enableAudio(on = true) {
  try {
    const r = await api("POST", "/audio/enable", { on });
    toast(r.status === "downloading" ? "Downloading the speech and sound models… you can keep using ImageSorter."
      : on ? "Listening to your videos…" : "Searching what is said and heard is off.");
    pollSoon();
    setTimeout(() => { if (S.view === "settings") renderSettings(); }, 400);
  } catch (e) { toast(e.message, 6000); }
}

async function cancelAudioDownload() {
  try { await api("POST", "/audio/cancel"); } catch (e) { toast(e.message); }
  pollSoon();
  setTimeout(() => { if (S.view === "settings") renderSettings(); }, 300);
}

async function chooseSpeechModel(m) {
  const a = S.state?.audio;
  if (a?.lines) {
    const ok = await dialog({
      title: `Use “${m.title}”?`,
      message: "Every video is listened to again with this model. Until then, what was written down before stays searchable.",
      okLabel: m.ready ? "Use" : `Download ${fmtSize(m.bytes)}`,
    });
    if (!ok) return;
  }
  try {
    const r = await api("POST", "/audio/model", { model: m.id });
    toast(r.status === "downloading" ? "Downloading the speech model…" : "Saved.");
    pollSoon();
    setTimeout(renderSettings, 300);
  } catch (e) { toast(e.message); }
}

function downloadBar(dl) {
  const pct = dl.total ? Math.round((100 * dl.done) / dl.total) : 0;
  return [
    h("div", { class: "bar", role: "progressbar", "aria-label": "Download", "aria-valuenow": pct, "aria-valuemin": 0, "aria-valuemax": 100 }, h("span", { style: `width:${pct}%` })),
    h("span", { class: "sub" }, `${pct}% · ${fmtSize(dl.done)} of ${fmtSize(dl.total)}`),
  ];
}

function renderAudioSettings(st) {
  const a = st.audio;
  const card = h("div", { class: "card" }, h("h2", {}, "Speech and sounds"));
  if (!a) return card;
  card.append(h("p", {}, "Search what is said in your videos, in German, English and many other languages, and what can be heard, like “dog barking” or “applause”. ",
    "The models are downloaded once from Hugging Face; after that everything runs on this PC and nothing is uploaded."));
  const dl = a.download;
  const input = h("input", { type: "checkbox", role: "switch", "aria-label": "Search what is said and heard", ...(a.enabled ? { checked: true } : {}) });
  input.addEventListener("change", () => enableAudio(input.checked));
  const status = a.enabled && a.ready
    ? `${fmtNum(a.speech_done)} of ${fmtNum(a.speech_total)} videos listened to · ${plural(a.videos_with_speech, "video")} with speech`
    : dl.running ? "Downloading the models…" : a.bytes ? `Downloads the models once (${fmtSize(a.bytes)}).` : "The models are downloaded.";
  card.append(h("div", { class: "setting" },
    h("div", { class: "txt" }, h("strong", {}, "Search what is said and heard"), h("span", {}, status),
      dl.running ? downloadBar(dl) : null),
    dl.running ? h("button", { type: "button", class: "btn small", onclick: cancelAudioDownload }, "Cancel") : null,
    h("label", { class: "switch" }, input, h("span", { class: "track" }))));
  if (dl.error && !dl.running) card.append(h("p", { class: "warn" }, dl.error));

  if (a.models.length > 1) {
    card.append(h("h3", {}, "Speech model"));
    for (const m of a.models) {
      const active = a.model === m.id;
      card.append(h("div", { class: `choice ${active ? "on" : ""}` },
        h("div", { class: "txt" }, h("strong", {}, m.title), h("span", {}, m.blurb),
          h("span", { class: "sub" }, m.ready ? "Downloaded" : `${fmtSize(m.bytes)} download`)),
        h("div", { class: "actions" }, active ? h("span", { class: "pill" }, "In use")
          : h("button", { type: "button", class: "btn small", disabled: dl.running ? true : null, onclick: () => chooseSpeechModel(m) }, "Use"))));
    }
  }

  card.append(h("div", { class: "setting" },
    h("div", { class: "txt" }, h("strong", {}, "Forget what was heard"),
      h("span", {}, "Deletes everything written down and every sound from the index, and turns this off. Your videos are not touched.")),
    h("button", { type: "button", class: "btn small danger", disabled: (a.lines || a.sounds_done) ? null : true, onclick: async () => {
      const ok = await dialog({ title: "Forget what was heard?", message: "Every transcript and sound in the index is deleted. Turning this on again listens to all videos again.", okLabel: "Forget", danger: true });
      if (!ok) return;
      try { await api("POST", "/audio/forget"); toast("Deleted."); pollSoon(); setTimeout(renderSettings, 300); } catch (e) { toast(e.message); }
    } }, "Forget")));
  const anyModel = a.models.some((m) => m.ready) || (a.ready && a.enabled);
  card.append(h("div", { class: "setting" },
    h("div", { class: "txt" }, h("strong", {}, "Remove the models"), h("span", {}, "Frees the disk space of the speech and sound models, and turns this off. What was written down stays searchable.")),
    h("button", { type: "button", class: "btn small danger", disabled: anyModel && !dl.running ? null : true, onclick: async () => {
      const ok = await dialog({ title: "Remove the speech and sound models?", message: "They can be downloaded again any time.", okLabel: "Remove", danger: true });
      if (!ok) return;
      try { await api("POST", "/audio/remove"); toast("Models removed."); pollSoon(); setTimeout(renderSettings, 300); } catch (e) { toast(e.message); }
    } }, "Remove")));
  card.append(h("p", { class: "sub" }, "Sounds are searched in English only (“dog barking”, “waves”). ",
    "Models: Whisper large-v3-turbo and small (OpenAI, MIT), Silero VAD (MIT), CLAP (LAION, Apache 2.0)."));
  return card;
}

function audioBanner(st, box) {
  const a = st.audio;
  if (!a) return;
  const dl = a.download;
  if (dl.running) {
    if (S.view === "settings") return;
    box.append(h("div", { class: "banner info" },
      h("span", { class: "grow" }, h("strong", {}, "Downloading the speech and sound models… "), ...downloadBar(dl)),
      h("button", { type: "button", class: "btn small", onclick: cancelAudioDownload }, "Cancel")));
  } else if (dl.error && a.enabled) {
    box.append(h("div", { class: "banner" },
      h("span", { class: "grow" }, h("strong", {}, "The speech and sound download stopped. "), dl.error),
      h("button", { type: "button", class: "btn primary small", onclick: () => enableAudio(true) }, "Try again")));
  } else if (!a.enabled && st.library.videos > 0 && (st.search?.ready || st.search?.offer_dismissed) &&
      localStorage.getItem("hideAudioOffer") !== "1") {
    box.append(h("div", { class: "banner offer" },
      h("span", { class: "ico" }, icon("sound")),
      h("span", { class: "grow" }, h("strong", {}, "Search what is said and heard. "),
        "Find the moment someone says “happy birthday”, or where a dog barks, in all your videos. ",
        a.bytes ? `One-time download of ${fmtSize(a.bytes)}; everything then runs on this PC.` : "Everything runs on this PC."),
      h("button", { type: "button", class: "btn primary small", onclick: () => enableAudio(true) }, "Turn on"),
      h("button", { type: "button", class: "btn small", onclick: () => { localStorage.setItem("hideAudioOffer", "1"); renderBanner(st); } }, "Not now")));
  }
}

function onAudioState(prev, st) {
  if (!prev || S.view !== "settings") return;
  const a = prev.audio || {}, b = st.audio || {};
  if (a.enabled !== b.enabled || a.ready !== b.ready || a.download?.running !== b.download?.running ||
      (b.download?.running && Date.now() - (S.lastAudio || 0) > 1500) ||
      (b.speech_done !== a.speech_done && Date.now() - (S.lastAudio || 0) > 5000)) {
    S.lastAudio = Date.now();
    renderSettings();
  }
}

// ---------------------------------------------------------------------------
// Viewer
// ---------------------------------------------------------------------------
function audioRow(d) {
  if (d.kind !== "video" || !d.audio) return "";
  const au = d.audio;
  if (!au.has_audio) return "No sound";
  if (!au.speech_s) return "Sound, no speech found";
  const mins = au.speech_s >= 90 ? `${Math.round(au.speech_s / 60)} min` : `${Math.round(au.speech_s)} s`;
  return `Speech, ${mins}${au.lang ? ` · ${langName(au.lang)}` : ""}`;
}

function speechInPanel(d, it) {
  const lines = d.speech || [];
  const playAt = (t) => {
    const v = viewer.querySelector("video");
    if (!v) return;
    v.currentTime = Math.max(0, t - 0.3);
    v.play().catch(() => {});
  };
  const rows = lines.map((ln) => h("button", {
    type: "button", class: `line ${it.said && Math.abs(ln.t0 - it.at) < 0.05 ? "hit" : ""}`, "data-t0": ln.t0, "data-t1": ln.t1,
    title: "Play from here", onclick: () => playAt(ln.t0),
  }, h("span", { class: "t" }, fmtDuration(ln.t0)), h("span", {}, ln.text)));
  const list = h("div", { class: "transcript" }, rows);
  // Follow along while the video plays.
  setTimeout(() => {
    const v = viewer.querySelector("video");
    if (v) {
      v.addEventListener("timeupdate", () => {
        const t = v.currentTime;
        for (const r of rows) r.classList.toggle("now", t >= +r.dataset.t0 && t < +r.dataset.t1 + 0.4);
      });
    }
    list.querySelector(".hit")?.scrollIntoView({ block: "nearest" });
  }, 0);
  const all = lines.map((ln) => `[${fmtDuration(ln.t0)}] ${ln.text}`).join("\n");
  return h("div", {},
    h("h3", {}, "Said in this video ",
      h("button", { type: "button", class: "link small", onclick: async () => {
        try { await navigator.clipboard.writeText(all); toast("Transcript copied."); } catch { toast("Could not copy."); }
      } }, "Copy")),
    list);
}
