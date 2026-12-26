"use strict";
// "Set up everything": one card above the photos that turns the AI features on together, one
// progress banner for their downloads, and the buttons in Settings → Downloads and space.
// Uses the helpers in app.js (h, api, icon, S, ...) and downloads.js (dlEstimate) only when called.

const setupTicks = { search: true, people: true };   // the others are bigger, and left for you to choose
let setupCard = null;                              // { key, node }: kept between polls while nothing changed

// The AI features, from the state each one already reports. bytes: what is still to download.
function setupFeatures(st) {
  const list = [];
  const s = st.search;
  if (s) {
    const m = s.models.find((x) => x.id === s.model) || s.models[0];
    list.push({ key: "search", title: "Smart search", short: "Search", what: "Describe what you’re looking for",
      ready: s.ready, on: s.ready, bytes: s.ready ? 0 : m.bytes, dl: s.download });
  }
  if (st.people) list.push({ key: "people", title: "People", short: "People", what: "Groups the same face together",
    ready: st.people.ready, on: st.people.ready && st.people.enabled, bytes: st.people.ready ? 0 : st.people.bytes, dl: st.people.download });
  if (st.audio) list.push({ key: "speech", title: "What is said and heard", short: "Speech", what: "Search speech and sounds in videos",
    ready: st.audio.ready, on: st.audio.ready && st.audio.enabled, bytes: st.audio.bytes, dl: st.audio.download });
  if (st.understand) list.push({ key: "videos", title: "What happens in videos and Ask", short: "Videos", what: "Short descriptions, and answers to questions",
    ready: st.understand.ready, on: st.understand.ready && st.understand.enabled, bytes: st.understand.bytes, dl: st.understand.download });
  return list;
}

const setupCount = (n) => (n === 1 ? "Set up 1 feature" : `Set up ${n} features`);

async function startSetup(features) {
  try {
    const r = await api("POST", "/setup/start", { features });
    if (Object.values(r.status).includes("downloading")) toast("Downloading… you can keep using ImageSorter.");
    else toast("Turned on.");
    pollSoon();
    setTimeout(() => { if (S.view === "settings") renderSettings(); if (S.view === "people") renderPeople(); }, 400);
  } catch (e) { toast(e.message, 6000); }
}

async function cancelSetup() {
  try { await api("POST", "/setup/cancel"); } catch (e) { toast(e.message, 6000); }
  pollSoon();
  setTimeout(() => { if (S.view === "settings") renderSettings(); if (S.view === "people") renderPeople(); }, 300);
}

// ---------------------------------------------------------------------------
// Above the photos: the card, then the progress
// ---------------------------------------------------------------------------
function setupBanner(st, box) {
  const d = st.downloads;
  if (!d) return;
  const failed = d.parts.filter((p) => p.status === "error");
  if (d.running) box.append(setupProgress(st, d));
  else if (failed.length) {
    box.append(h("div", { class: "banner" },
      h("span", { class: "grow" }, h("strong", {}, "A download stopped. "), failed[0].error, setupChips(st, d)),
      h("button", { type: "button", class: "btn primary small", onclick: () => startSetup(failed.map((p) => p.key)) }, "Try again"),
      h("button", { type: "button", class: "btn small", onclick: cancelSetup }, "Not now")));
  } else if (st.search && !st.search.ready && !st.search.offer_dismissed && st.library.media > 0) {
    box.append(setupOffer(st, d));
    return;
  }
  setupCard = null;
}

function setupOffer(st, d) {
  const list = setupFeatures(st).filter((f) => !f.on);
  const key = JSON.stringify([list.map((f) => [f.key, f.bytes]), d.speed_bps]);
  if (setupCard?.key === key) return setupCard.node;
  const sum = h("p", { class: "su-sum", "aria-live": "polite" });
  const go = h("button", { type: "button", class: "btn primary small", onclick: () => startSetup(list.filter((f) => setupTicks[f.key]).map((f) => f.key)) });
  const update = () => {
    const picked = list.filter((f) => setupTicks[f.key]);
    const bytes = picked.reduce((n, f) => n + f.bytes, 0);
    const wait = dlEstimate(bytes, d.speed_bps);
    sum.textContent = tr(!picked.length ? "Tick what you want to use."
      : !bytes ? "Everything runs on this PC."
      : d.speed_bps ? `One download of ${fmtSize(bytes)}, ${wait} on your connection. Everything then runs on this PC.`
      : `One download of ${fmtSize(bytes)}, ${wait} at 50 Mbit/s. Everything then runs on this PC.`);
    go.textContent = tr(picked.length === list.length ? "Set up everything" : setupCount(picked.length));
    go.disabled = !picked.length;
  };
  const row = (f) => {
    const input = h("input", { type: "checkbox", ...(setupTicks[f.key] ? { checked: true } : {}) });
    input.addEventListener("change", () => { setupTicks[f.key] = input.checked; update(); });
    return h("label", { class: "su" }, input,
      h("span", { class: "su-t" }, h("strong", {}, f.title), h("span", {}, f.what)),
      h("span", { class: "su-n" }, f.bytes ? fmtSize(f.bytes) : "Downloaded"));
  };
  const node = h("div", { class: "banner offer su-card", role: "group", "aria-label": "Set up everything" },
    h("h2", {}, "Set up everything"), h("div", {}, list.map(row)), sum,
    h("div", { class: "su-b" }, go,
      h("button", { type: "button", class: "btn small", onclick: async () => { try { await api("POST", "/search/dismiss"); pollSoon(); } catch (e) { toast(e.message, 6000); } } }, "Not now")));
  update();
  setupCard = { key, node };
  return node;
}

function setupProgress(st, d) {
  const pct = d.total ? Math.round((100 * d.done) / d.total) : 0;
  const total = fmtSize(d.total), unit = total.slice(-3);
  let done = fmtSize(d.done);
  if (done.endsWith(unit)) done = done.slice(0, -3);        // "1.4 of 4.1 GB"
  return h("div", { class: "banner info" },
    h("span", { class: "grow" }, h("strong", {}, "Setting up"), " ", `${done} of ${total}`,
      ...(d.eta_s != null ? [" · ", `${fmtWait(d.eta_s)} left`] : []),
      h("div", { class: "bar", role: "progressbar", "aria-label": "Download", "aria-valuenow": pct, "aria-valuemin": 0, "aria-valuemax": 100 }, h("span", { style: `width:${pct}%` })),
      setupChips(st, d)),
    h("button", { type: "button", class: "btn small", onclick: cancelSetup }, "Cancel"));
}

// One label per feature: ready, how far it is, waiting or stopped.
function setupChips(st, d) {
  return h("span", { class: "su-chips" }, setupFeatures(st).map((f) => {
    const p = d.parts.find((x) => x.key === f.key);
    const status = p ? p.status : f.on ? "ready" : null;
    if (!status) return null;
    const pct = p?.total ? Math.floor((100 * p.done) / p.total) : 0;
    const [sign, title] = { ready: ["✓", "Downloaded"], waiting: ["…", "Waiting for its turn"], error: ["!", "Stopped"],
      now: [`${pct} %`, "Downloading…"] }[status];
    return h("span", { class: `su-chip ${status}`, title }, f.short, h("b", {}, sign));
  }));
}

// ---------------------------------------------------------------------------
// Settings → Downloads and space
// ---------------------------------------------------------------------------
function setupRest(st, bps) {
  const all = setupFeatures(st);
  const rest = all.filter((f) => !f.ready && !f.dl.running);
  if (!rest.length) return null;
  const bytes = rest.reduce((n, f) => n + f.bytes, 0);
  return h("div", { class: "setting" },
    h("div", { class: "txt" },
      h("strong", {}, rest.length === 1 ? "One feature is not set up" : `${rest.length} features are not set up`),
      h("span", {}, fmtSize(bytes), ", ", dlEstimate(bytes, bps))),
    h("button", { type: "button", class: "btn primary small", onclick: () => startSetup(rest.map((f) => f.key)) },
      rest.length === all.length ? "Set up everything" : "Set up the rest"));
}

function onSetupState(prev, st) {
  if (!prev || S.view !== "settings") return;
  const parts = (s) => (s.downloads?.parts || []).map((p) => p.key + p.status).join();
  if (parts(prev) !== parts(st) || prev.downloads?.running !== st.downloads?.running ||
      (st.downloads?.running && Date.now() - (S.lastSettings || 0) > 1500)) {
    S.lastSettings = Date.now();
    renderSettings();
  }
}
