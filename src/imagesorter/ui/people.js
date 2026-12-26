"use strict";
// People and Places: the two screens, the person / place header above the
// library, and what the viewer shows about who is in a photo and where it was.
// Uses the helpers in app.js (h, api, icon, S, loadMore, ...).

const faceUrl = (id) => withToken(`/face/${id}`);

// ---------------------------------------------------------------------------
// Showing one person or place in the library
// ---------------------------------------------------------------------------
function openScope(scope, filters) {
  closeViewer();
  S.filters = { ...S.filters, q: "", person: "", place: "", area: "", country: "", bbox: "", fav: "", album: "", made: "",
    ...(S.scope?.kind === "trip" ? { from: "", to: "" } : {}), ...filters };
  S.similar = null;
  S.scope = scope;
  $("#q").value = "";
  showView("library");
  renderScope();
  renderDateButton();
  $("#main").scrollTop = 0;
  loadMore(true);
}

function openPerson(p) {
  openScope({ kind: "person", ...p }, { person: String(p.id) });
}

function openPlace(kind, id, label, sub) {
  const scope = { kind, id, name: label, sub };
  if (kind === "country") openScope(scope, { country: id });
  else if (kind === "area") openScope(scope, { bbox: id });
  else if (kind === "island") openScope(scope, { area: id });
  else openScope(scope, { place: String(id) });
}

function leaveScope() {
  const trip = S.scope?.kind === "trip";   // a trip is its dates
  S.scope = null;
  S.filters = { ...S.filters, person: "", place: "", area: "", country: "", bbox: "", fav: "", album: "", made: "", ...(trip ? { from: "", to: "" } : {}) };
  renderScope();
  renderDateButton();
  loadMore(true);
}

async function renderScope() {
  const box = $("#scope");
  const sc = S.scope;
  box.innerHTML = "";
  box.hidden = !sc;
  if (!sc) return;
  const close = h("button", { type: "button", class: "btn small", onclick: leaveScope, "aria-label": "Back to everything" }, icon("close"), "All photos");
  if (sc.kind === "album" || sc.kind === "fav") { renderCollectScope(box, sc, close); return; }   // collect.js
  if (sc.kind !== "person") {
    box.append(h("span", { class: "pin" }, icon(sc.kind === "trip" ? "trip" : "pin")),
      h("div", { class: "who" }, h("strong", {}, sc.name), sc.sub ? h("span", {}, sc.sub) : null),
      h("div", { class: "tools" }, close));
    return;
  }
  let p = sc, everyone = [];
  try {
    [p, everyone] = await Promise.all([api("GET", `/people/${sc.id}`), api("GET", "/people?hidden=1").then((r) => [...r.people, ...r.few])]);
  } catch (e) { toast(e.message); }
  if (S.scope !== sc) return;
  const name = h("input", { class: "name", value: p.name || "", placeholder: "Add a name", "aria-label": "Name", maxlength: 80 });
  const save = async () => {
    if (name.value.trim() === (p.name || "")) return;
    try { p = await api("POST", `/people/${p.id}`, { name: name.value }); toast(p.name ? `Saved: ${nm(p.name)}` : "Name removed."); } catch (e) { toast(e.message); }
  };
  name.addEventListener("change", save);
  name.addEventListener("keydown", (e) => { if (e.key === "Enter") name.blur(); });
  const others = everyone.filter((o) => o.id !== p.id);
  const merge = h("select", { "aria-label": "Same person as" },
    h("option", { value: "" }, "Same person as…"),
    others.map((o) => h("option", { value: o.id }, `${nm(o.name) || "Unnamed person"} (${plural(o.items, "photo")})`)));
  merge.addEventListener("change", async () => {
    const other = others.find((o) => String(o.id) === merge.value);
    if (!other) return;
    const ok = await dialog({
      title: `Merge into ${nm(other.name) || "this person"}?`,
      message: `All ${plural(p.items, "photo")} of ${nm(p.name) || "this person"} are added to ${nm(other.name) || "the other person"}. You can still remove single photos later.`,
      okLabel: "Merge",
    });
    merge.value = "";
    if (!ok) return;
    try {
      const merged = await api("POST", `/people/${p.id}`, { merge_into: other.id });
      openPerson(merged);
      toast("Merged.");
    } catch (e) { toast(e.message); }
  });
  const hide = h("button", { type: "button", class: "btn small", onclick: async () => {
    try {
      await api("POST", `/people/${p.id}`, { hidden: !p.hidden });
      toast(p.hidden ? "Shown in People again." : "Hidden from People. Their photos stay in your library.");
      p.hidden = !p.hidden;
      renderScope();
    } catch (e) { toast(e.message); }
  } }, p.hidden ? "Show in People" : "Hide");
  box.append(
    ...(p.cover ? [h("img", { class: "face", src: faceUrl(p.cover), alt: "" })] : []),
    h("div", { class: "who" }, name, h("span", {}, `${plural(p.items, "photo")} and videos · a wrong photo? Open it and remove this person there.`)),
    h("div", { class: "tools" }, merge, hide, close));
}

// ---------------------------------------------------------------------------
// People screen
// ---------------------------------------------------------------------------
let peopleShowFew = false;

async function enablePeople(on = true) {
  try {
    const r = await api("POST", "/people/enable", { on });
    toast(r.status === "downloading" ? "Downloading the face models… you can keep using ImageSorter." : on ? "Looking for faces…" : "Finding people is off.");
    pollSoon();
    setTimeout(() => { if (S.view === "people") renderPeople(); if (S.view === "settings") renderSettings(); }, 400);
  } catch (e) { toast(e.message, 6000); }
}

function peopleOffer(ps) {
  const dl = ps.download;
  const pct = dl.running && dl.total ? Math.round((100 * dl.done) / dl.total) : 0;
  return h("div", { class: "offer-card" },
    h("div", {},
      h("h2", {}, "Find people in your photos"),
      h("p", {}, "ImageSorter finds faces and groups the same person together, in photos and videos. Give people names, and search for “Anna at the beach”."),
      h("p", { class: "sub" }, `Two small open models are downloaded once (${fmtSize(ps.bytes)}). Faces are found and grouped on this PC; nothing is uploaded. You can delete all face data any time in Settings.`),
      dl.running ? h("div", {}, h("div", { class: "bar", role: "progressbar", "aria-label": "Download", "aria-valuenow": pct, "aria-valuemin": 0, "aria-valuemax": 100 }, h("span", { style: `width:${pct}%` })),
        h("p", { class: "sub" }, dlText(dl))) : null,
      dl.error && !dl.running ? h("p", { class: "warn" }, dl.error) : null),
    h("div", { style: "display:flex;flex-direction:column;align-items:flex-end;gap:14px" },
      h("div", { class: "offer-faces", "aria-hidden": "true" }, h("span"), h("span"), h("span")),
      dl.running
        ? h("button", { type: "button", class: "btn", onclick: async () => { try { await api("POST", "/people/cancel"); pollSoon(); setTimeout(renderPeople, 300); } catch (e) { toast(e.message, 6000); } } }, "Cancel")
        : h("button", { type: "button", class: "btn primary big", onclick: () => enablePeople(true) }, dl.error ? "Try again" : "Turn on")));
}

function personCard(p) {
  return h("button", { type: "button", class: "person", onclick: () => openPerson(p) },
    p.cover ? h("img", { class: "face", src: faceUrl(p.cover), alt: "", loading: "lazy" }) : h("span", { class: "face" }),
    h("strong", { class: p.name ? "" : "unnamed" }, nm(p.name) || "Add a name"),
    h("span", {}, plural(p.items, "photo")));
}

async function renderPeople() {
  const view = $("#view-people");
  let r;
  try { r = await api("GET", "/people"); } catch (e) { toast(e.message); return; }
  if (S.view !== "people") return;
  S.people = r;
  view.innerHTML = "";
  const working = r.enabled && r.ready && r.items_done < r.items_total;
  view.append(h("div", { class: "page-head" }, h("div", {}, h("h1", {}, "People"),
    h("p", {}, !r.enabled || !r.ready ? "Everyone in your photos and videos, grouped by face."
      : r.grouping ? "Grouping faces into people…"
      : working ? `Looking for faces: ${fmtNum(r.items_done)} of ${fmtNum(r.items_total)} photos and videos so far. People appear as they are found.`
      : `${plural(r.people.length, "person", "people")} · ${plural(r.faces, "face")} found. Click someone to name them.`))));
  if (!r.enabled || !r.ready) {
    view.append(peopleOffer(r));
    return;
  }
  if (!r.people.length && !r.few.length) {
    view.append(h("div", { class: "empty" }, h("h2", {}, working ? "Looking for faces…" : "No faces found yet"),
      h("p", {}, working ? "This takes a while for a big library. People appear here as soon as the same face is found twice."
        : "Faces that appear in at least two photos or videos show up here.")));
    return;
  }
  view.append(h("div", { class: "people-grid" }, r.people.map(personCard)));
  if (r.few.length) {
    view.append(h("h2", { class: "section-title" }, `Seen once (${fmtNum(r.few.length)})`));
    if (peopleShowFew) view.append(h("div", { class: "people-grid" }, r.few.map(personCard)));
    else view.append(h("div", {}, h("button", { type: "button", class: "btn small", onclick: () => { peopleShowFew = true; renderPeople(); } }, `Show ${plural(r.few.length, "more person", "more people")}`)));
  }
}

// ---------------------------------------------------------------------------
// Viewer: who is in this photo, and where it was taken
// ---------------------------------------------------------------------------
const shortWhen = (iso) => {
  const d = parseLocal(iso);
  return d ? d.toLocaleString(UI.locale, { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "";
};

// Why the viewer shows this place: its own GPS, or how it was worked out.
function placeHow(p) {
  const x = p.detail || {};
  if (p.manual) return "Set by you.";
  if (p.how === "log") return `From your GPS log “${nm(x.name) || "GPS log"}”: you were here ${Math.round(p.gap_min) ? `${Math.round(p.gap_min)} min from when it was taken` : "when it was taken"}.`;
  if (p.how === "nearby") return `Probably: a photo with a place was taken ${Math.round(p.gap_min)} min from this one${x.from && x.from.name ? ` (${nm(x.from.name)})` : ""}.`;
  if (p.how === "stay" || (p.how === "folder" && x.before)) {
    const b = x.before, a = x.after;
    const stay = `the photos with a place before it (${nm(b.name) || "a photo"}, ${shortWhen(b.when)}, ${nm(b.place)}) and after it (${nm(a.name) || "a photo"}, ${shortWhen(a.when)}, ${nm(a.place)})`;
    return p.how === "folder" ? `Probably: ${stay}, and the folder “${nm(x.folder)}”.` : `Probably: ${stay}.`;
  }
  if (p.how === "folder") return `Probably: from the folder's name, “${nm(x.folder)}”.`;
  if (p.how === "mates") return `Probably: ${x.n} photos with a place in its folder “${nm(x.folder)}” were taken there.`;
  return null;
}

function placeText(d, it, panel) {
  const p = d.place;
  const setLink = h("button", { type: "button", class: "link", onclick: () => setPlace(d, it, panel) }, p ? "Change…" : "Set place…");
  if (!p || p.how === "none") {
    const none = p && p.how === "none" ? "None (you took the place away)"
      : MESSAGING.has(d.source) ? `None saved. ${sourceLabel(d.source)} removes the location from photos.` : "None saved in the file";
    return h("span", {}, none, " · ", setLink);
  }
  const sub = [p.region, p.country].filter(Boolean).map(nm).join(", ");
  let main;
  if (p.city) main = h("button", { type: "button", class: "link", onclick: () => openPlace("place", p.id, nm(p.city), sub) }, [p.city, p.country].filter(Boolean).map(nm).join(", "));
  else if (p.area) main = h("button", { type: "button", class: "link", onclick: () => openPlace("island", p.area, nm(p.area), nm(p.country)) }, `${nm(p.area)}, ${nm(p.country)}`);
  else main = h("button", { type: "button", class: "link", onclick: () => openPlace("country", p.cc, nm(p.country)) }, p.region ? `Somewhere in ${nm(p.region)}, ${nm(p.country)}` : `Somewhere in ${nm(p.country)}`);
  const how = p.how === "gps" ? null : placeHow(p);
  return h("span", {},
    main,
    p.city && p.area ? ` · ${nm(p.area)}` : p.city && p.region && p.region !== p.city ? ` · ${nm(p.region)}` : "",
    // Only the file's own GPS goes to the online map; a borrowed place is a guess.
    d.gps && p.how === "gps" ? [" · ", h("button", { type: "button", class: "link", onclick: () => mediaAction(it.id, "map") }, "Show on map")] : "",
    " · ", setLink,
    how ? h("span", { class: "sub", style: "display:block" }, how) : null);
}

// Set the place of a photo by hand (and, if wanted, of the others in its folder or on its day).
async function setPlace(d, it, panel) {
  let scope;
  try { scope = await api("GET", `/media/${it.id}/place`); } catch (e) { toast(e.message); return; }
  const back = $("#dialog");
  let picked = null, timer = null;
  const field = h("input", { type: "text", placeholder: "Town, island, region or country", "aria-label": "Place", autocomplete: "off" });
  const results = h("div", { class: "place-results", role: "listbox", "aria-label": "Places" });
  const save = h("button", { type: "button", class: "btn primary", disabled: true, onclick: () => done(picked) }, "Set place");
  const choice = (value, label, n) => h("label", { class: "radio" },
    h("input", { type: "radio", name: "place-scope", value, checked: value === "one" }), ` ${label}`, n ? h("span", { class: "sub" }, ` (${fmtNum(n)})`) : "");
  const scopes = h("div", { class: "place-scope" },
    choice("one", "Only this one"),
    scope.day > 1 ? choice("day", "Everything in this folder from the same day", scope.day) : null,
    scope.folder > 1 ? choice("folder", `Everything in the folder “${scope.folder_name || "/"}”`, scope.folder) : null);
  const close = () => { back.hidden = true; back.innerHTML = ""; document.removeEventListener("keydown", onKey, true); };
  const done = async (place) => {
    const which = back.querySelector("input[name=place-scope]:checked")?.value || "one";
    close();
    try {
      const r = await api("POST", `/media/${it.id}/place`, { place, scope: which });
      toast(place === null ? "The place will be worked out again." : r.count > 1 ? `Place set for ${fmtNum(r.count)} photos and videos.` : "Place set.");
      const fresh = await api("GET", `/media/${it.id}`);
      if (S.viewer >= 0) renderPanel(panel, it, fresh);
    } catch (e) { toast(e.message); }
  };
  const onKey = (e) => { if (e.key === "Escape") { e.stopPropagation(); close(); } };
  const pick = (p, btn) => {
    picked = p;
    results.querySelectorAll(".picked").forEach((b) => b.classList.remove("picked"));
    btn.classList.add("picked");
    save.disabled = false;
  };
  const find = async () => {
    const q = field.value.trim();
    if (q.length < 2) { results.innerHTML = ""; return; }
    let r;
    try { r = await api("GET", `/places/find?q=${encodeURIComponent(q)}`); } catch { return; }
    if (field.value.trim() !== q) return;
    results.innerHTML = "";
    for (const p of r.places) {
      const btn = h("button", { type: "button", class: "folder-row", role: "option", onclick: () => pick(p, btn), ondblclick: () => done(p) },
        icon("pin"), h("span", {}, nm(p.name), h("span", { class: "sub" }, nm(p.sub))));
      results.append(btn);
    }
    if (!r.places.length) results.append(h("p", { class: "sub" }, "No place of that name."));
    const first = results.querySelector("button");
    if (first) pick(r.places[0], first);
  };
  field.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(find, 150); });
  field.addEventListener("keydown", (e) => { if (e.key === "Enter" && picked) { e.preventDefault(); done(picked); } });
  back.innerHTML = "";
  back.append(h("div", { class: "dialog wide", role: "dialog", "aria-modal": "true", "aria-label": "Set the place" },
    h("h2", {}, "Where was it taken?"),
    h("p", {}, "What you set here wins over everything else, also over GPS, and helps place the photos taken around it."),
    h("div", { class: "inline-form" }, field), results, scopes,
    h("div", { class: "actions" },
      d.place && d.place.manual ? h("button", { type: "button", class: "btn", onclick: () => done(null) }, "Work it out again") : null,
      d.place && d.place.how !== "none" ? h("button", { type: "button", class: "btn", onclick: () => done({ level: "none" }) }, "No place") : null,
      h("span", { class: "grow" }),
      h("button", { type: "button", class: "btn", onclick: close }, "Cancel"), save)));
  back.hidden = false;
  document.addEventListener("keydown", onKey, true);
  field.focus();
}

function peopleInPanel(d, it, panel) {
  const refresh = async () => {
    try {
      const fresh = await api("GET", `/media/${it.id}`);
      if (S.viewer >= 0) renderPanel(panel, it, fresh);
    } catch { /* closed */ }
  };
  const chip = (f) => {
    const name = nm(f.name) || (f.person ? "Unnamed person" : "Who is this?");
    const main = h("button", { type: "button", class: `who ${f.name ? "" : "unnamed"}`, title: f.person ? "Show all photos of this person" : "Name this person",
      onclick: async () => {
        if (f.person) { openPerson({ id: f.person, name: f.name }); return; }
        const typed = await dialog({ title: "Who is this?", message: "Type a name. A name you used before puts this face with that person.", okLabel: "Save", input: { placeholder: "Name", value: "" } });
        if (!typed || typeof typed !== "string" || !typed.trim()) return;
        try { await api("POST", `/faces/${f.face}`, { name: typed }); toast(`Saved: ${nm(typed.trim())}`); refresh(); } catch (e) { toast(e.message); }
      } }, name);
    const x = f.person ? h("button", { type: "button", class: "x", "aria-label": `Not ${name}`, title: `Not ${name}`,
      onclick: async () => {
        const ok = await dialog({ title: `Not ${nm(f.name) || "this person"}?`, message: "This face is taken out of this person, and stays out when faces are grouped again.", okLabel: "Remove", danger: true });
        if (!ok) return;
        try { await api("POST", `/faces/${f.face}`, { not: true }); refresh(); } catch (e) { toast(e.message); }
      } }, icon("close")) : null;
    return h("span", { class: "face-chip" }, h("img", { src: faceUrl(f.face), alt: "" }), main, x);
  };
  // A face without a name: a bigger picture, so you can tell who it is before naming them.
  const tile = (f) => {
    const c = chip(f);
    c.className = "face-tile";
    c.querySelector("img").addEventListener("click", () => c.querySelector(".who").click());
    return c;
  };
  const shown = d.faces.filter((f) => !f.hidden);
  const named = shown.filter((f) => f.name);
  const unnamed = shown.filter((f) => !f.name);
  let rest = null;
  if (unnamed.length >= 3) {
    // Many faces without a name would be a row of identical chips: one line, opened to name them.
    rest = h("details", { class: "unnamed-faces" },
      h("summary", {}, h("span", { class: "stack" }, unnamed.slice(0, 4).map((f) => h("img", { src: faceUrl(f.face), alt: "" }))),
        `${unnamed.length} people without a name`),
      h("div", { class: "face-tiles" }, unnamed.map(tile)));
  } else if (unnamed.length) {
    rest = h("div", { class: "face-tiles" }, unnamed.map(tile));
  }
  return h("div", {}, h("h3", {}, d.kind === "video" ? "People in this video" : "People in this photo"),
    named.length ? h("div", { class: "people-row" }, named.map(chip)) : null, rest);
}

// ---------------------------------------------------------------------------
// Settings, banner, state
// ---------------------------------------------------------------------------
function renderPeopleSettings(st) {
  const ps = st.people;
  const card = h("div", { class: "card" }, h("h2", {}, "People"));
  card.append(h("p", {}, "Finds faces in your photos and videos and groups the same person together. Runs on this PC; nothing is uploaded."));
  const on = ps.enabled && ps.ready;
  const input = h("input", { type: "checkbox", role: "switch", "aria-label": "Find people", ...(ps.enabled ? { checked: true } : {}) });
  input.addEventListener("change", () => enablePeople(input.checked));
  card.append(h("div", { class: "setting" },
    h("div", { class: "txt" }, h("strong", {}, "Find people"),
      h("span", {}, on ? `${fmtNum(ps.items_done)} of ${fmtNum(ps.items_total)} photos and videos looked at · ${plural(ps.faces, "face")} found`
        : ps.download.running ? "Downloading the face models…" : `Downloads two small models once (${fmtSize(ps.bytes)}).`)),
    h("label", { class: "switch" }, input, h("span", { class: "track" }))));
  card.append(h("div", { class: "setting" },
    h("div", { class: "txt" }, h("strong", {}, "Forget all people"), h("span", {}, "Deletes every face, person and name from the index, and turns finding people off. Your photos are not touched.")),
    h("button", { type: "button", class: "btn small danger", disabled: ps.faces ? null : true, onclick: async () => {
      const ok = await dialog({ title: "Forget all people?", message: "Every face, group and name is deleted. This cannot be undone.", okLabel: "Forget", danger: true });
      if (!ok) return;
      try { await api("POST", "/people/forget"); toast("All face data deleted."); pollSoon(); setTimeout(renderSettings, 300); } catch (e) { toast(e.message); }
    } }, "Forget")));
  card.append(h("p", { class: "sub" }, "Place names: GeoNames (CC BY 4.0). Map outlines: Natural Earth. Face models: YuNet (MIT) and SFace (Apache 2.0) from the OpenCV model zoo."));
  return card;
}

function peopleBanner(st, box) {
  const ps = st.people;
  if (!ps || !ps.download) return;
  if (ps.download.running && S.view !== "people") {
    const dl = ps.download;
    const pct = dl.total ? Math.round((100 * dl.done) / dl.total) : 0;
    box.append(h("div", { class: "banner info" },
      h("span", { class: "grow" }, h("strong", {}, "Downloading the face models… "), dlText(dl),
        h("div", { class: "bar", role: "progressbar", "aria-label": "Download", "aria-valuenow": pct, "aria-valuemin": 0, "aria-valuemax": 100 }, h("span", { style: `width:${pct}%` }))),
      h("button", { type: "button", class: "btn small", onclick: async () => { await api("POST", "/people/cancel"); pollSoon(); } }, "Cancel")));
  }
}

function onPeopleState(prev, st) {
  $("#nav-places").textContent = st.places?.items ? fmtNum(st.places.items) : "";
  if (!prev) return;
  const a = prev.people || {}, b = st.people || {};
  const changed = a.enabled !== b.enabled || a.ready !== b.ready || a.download?.running !== b.download?.running ||
    a.grouping !== b.grouping || (b.download?.running && Date.now() - (S.lastPeople || 0) > 1500) ||
    (b.items_done !== a.items_done && Date.now() - (S.lastPeople || 0) > 5000);
  if (S.view === "people" && changed) {
    S.lastPeople = Date.now();
    renderPeople();
  }
  if (S.view === "places" && prev.places?.items !== st.places?.items && Date.now() - (S.lastPlaces || 0) > 8000) {
    S.lastPlaces = Date.now();
    renderPlaces(true);
  }
}

// ---------------------------------------------------------------------------
// Places screen: an offline map (Natural Earth outlines) with your photos on it
// ---------------------------------------------------------------------------
let WORLD = null;          // { land: [Float32Array x,y,...], borders: [...] } in map units (0..256)
let MAP = null;            // the live map, while the Places screen is open

function project(lon, lat) {
  const s = Math.sin(Math.max(-85, Math.min(85, lat)) * Math.PI / 180);
  return [(lon + 180) / 360 * 256, (0.5 - Math.log((1 + s) / (1 - s)) / (4 * Math.PI)) * 256];
}
function unproject(x, y) {
  const lon = x / 256 * 360 - 180;
  const n = Math.PI - 2 * Math.PI * y / 256;
  return [lon, 180 / Math.PI * Math.atan(Math.sinh(n))];
}

async function loadWorld() {
  if (WORLD) return WORLD;
  const res = await fetch("/ui/world.json");
  const raw = await res.json();
  const decode = (lines) => lines.map((enc) => {
    const out = new Float32Array(enc.length);
    let lon = 0, lat = 0;
    for (let i = 0; i < enc.length; i += 2) {
      if (i === 0) { lon = enc[0]; lat = enc[1]; } else { lon += enc[i]; lat += enc[i + 1]; }
      const [x, y] = project(lon / 100, lat / 100);
      out[i] = x; out[i + 1] = y;
    }
    return out;
  });
  WORLD = { land: decode(raw.land), borders: decode(raw.borders) };
  return WORLD;
}

let GLOBE = null;          // the globe (globe.js), while the Places screen shows it
const placesMode = () => (localStorage.getItem("places-view") === "map" ? "map" : "globe");

function stopMap() {
  if (MAP) { MAP.ro.disconnect(); MAP = null; }
  if (GLOBE) { S.globeView = GLOBE.view(); GLOBE.destroy(); GLOBE = null; }
}

// The list beside the map: countries, their islands and towns.
function placeRows(r) {
  const rows = [];
  for (const c of r.countries) {
    rows.push(h("button", { type: "button", class: "country", onclick: () => openPlace("country", c.cc, nm(c.name), plural(c.count, "photo")) },
      nm(c.name), h("span", { class: "n" }, fmtNum(c.count))));
    for (const a of c.areas.slice(0, 6)) {
      rows.push(h("button", { type: "button", class: "town area", onclick: () => openPlace("island", a.name, nm(a.name), nm(c.name)) },
        nm(a.name), h("span", { class: "n" }, fmtNum(a.count))));
    }
    for (const t of c.towns.slice(0, 12)) {
      rows.push(h("button", { type: "button", class: "town", onclick: () => openPlace("place", t.id, nm(t.name), [t.region, c.name].filter(Boolean).map(nm).join(", ")) },
        nm(t.name), h("span", { class: "n" }, fmtNum(t.count))));
    }
    if (c.towns.length > 12) rows.push(h("button", { type: "button", class: "town", onclick: () => openPlace("country", c.cc, nm(c.name)) }, `${c.towns.length - 12} more places…`));
    if (c.vague) rows.push(h("div", { class: "town vague", title: "Worked out from the photos before and after them, or from a folder's name; the town is not known" },
      `Somewhere in ${nm(c.name)}`, h("span", { class: "n" }, fmtNum(c.vague))));
  }
  return rows;
}
const placeTowns = (r) => r.countries.flatMap((c) => c.towns.map((t) => ({ ...t, country: c.name })));

// The globe: your photos as points, and pins for places you want to go (also listed on Travel).
function showGlobe(r, view, total) {
  const box = h("div", { class: "map-box globe-host" });
  const pinRows = h("div", { class: "pin-items" }), rows = h("div", { class: "place-rows" }, placeRows(r));
  const list = h("div", { class: "place-list", role: "list" }, pinRows,
    total ? h("div", { class: "list-head" }, h("span", {}, "Where you have been")) : null, rows);
  const fill = (pins) => {
    pinRows.replaceChildren(
      h("div", { class: "list-head" }, h("span", {}, "Places to visit"),
        h("button", { type: "button", class: "link", onclick: () => GLOBE && GLOBE.startPin() }, "Pin a place")),
      ...(pins.length ? pins.map((p) => h("button", { type: "button", class: "pin-item", onclick: () => GLOBE && GLOBE.showPin(p.id) }, icon("pin"),
        h("span", {}, document.createTextNode(p.name), h("small", {}, document.createTextNode((p.note || "").split("\n")[0] || [p.city, p.country].filter(Boolean).join(", "))))))
        : [h("p", { class: "list-note" }, "No pins yet. Pin a place you want to go.")]),
      ...(pins.length ? [h("p", { class: "list-note" }, "Also listed on ", h("button", { type: "button", class: "link", onclick: () => showView("travel") }, "Travel"), ".")] : []));
  };
  view.append(h("div", { class: "places-layout" }, box, list), gpsLogsBox());
  const globe = GLOBE = Globe.create(box, {
    world: "/ui/world.json", labels: "/ui/labels.json", terrain: "/ui/terrain.jpg", terrainSmall: "/ui/terrain-small.jpg", tiles: r.map, thumb: thumbUrl, canEdit: true,
    api: {
      find: async (q) => (await api("GET", `/places/find?where=1&q=${encodeURIComponent(q)}`)).places.filter((p) => p.lat != null),
      near: (lat, lon) => api("GET", `/places/near?lat=${lat}&lon=${lon}`),
      addPin: (pin) => api("POST", "/pins", pin),
      changePin: (id, change) => api("POST", `/pins/${id}`, change),
      removePin: (id) => api("DELETE", `/pins/${id}`),
    },
    onOpen: (a) => openPlace("area", a.box, a.title, a.sub),
    onPins: fill,
  });
  globe.rows = rows;
  globe.setData({ points: r.points, towns: placeTowns(r) });
  if (S.globeView) globe.setView(S.globeView);
  fill([]);
  api("GET", "/pins").then((p) => {
    if (GLOBE !== globe) return;
    globe.setPins(p.pins); fill(p.pins);
    if (S.globePin) { globe.showPin(S.globePin); S.globePin = null; }      // "Show on the globe" on Travel
  }).catch(() => {});
}

async function renderPlaces(keepView = false) {
  const view = $("#view-places");
  let r;
  try { [r] = await Promise.all([api("GET", "/places"), loadWorld()]); } catch (e) { toast(e.message); return; }
  if (S.view !== "places") return;
  const mode = placesMode();
  if (keepView && GLOBE && mode === "globe" && GLOBE.rows.isConnected) {       // new photos while the globe is open: only they change
    GLOBE.setData({ points: r.points, towns: placeTowns(r) });
    GLOBE.rows.replaceChildren(...placeRows(r));
    return;
  }
  const old = keepView && MAP ? { scale: MAP.scale, ox: MAP.ox, oy: MAP.oy } : null;
  stopMap();
  view.innerHTML = "";
  const total = r.countries.reduce((a, c) => a + c.count, 0);
  const borrowed = r.points.reduce((a, p) => a + (p[3] ? p[5] || 1 : 0), 0);
  view.append(h("div", { class: "page-head" }, h("div", {}, h("h1", {}, "Places"),
    h("p", {}, total
      ? `${plural(total, "photo")} and videos in ${plural(r.countries.length, "country", "countries")}` +
        (borrowed ? `; ${fmtNum(borrowed)} on the map worked out from other photos.` : ".")
      : "Photos with a location show up here.")),
    h("div", { class: "segmented", role: "group", "aria-label": "Globe or map" }, ["globe", "map"].map((m) =>
      h("button", { type: "button", "aria-pressed": String(m === mode), onclick: () => { localStorage.setItem("places-view", m); renderPlaces(); } }, m === "globe" ? "Globe" : "Map")))));
  if (mode === "globe") {
    if (!total) view.append(h("p", { class: "sub globe-empty" }, "No photo has a place yet. Photos with a location show up here as points; you can already pin places you want to go."));
    showGlobe(r, view, total);
    return;
  }
  if (!total) {
    view.append(h("div", { class: "empty" }, h("h2", {}, "No places yet"),
      h("p", {}, "Phones save where a photo was taken. Camera photos without GPS get their place from the phone photos taken around them, from a GPS log, from the name of their folder (“Mallorca 2019”), or from you (Set place… in the viewer). WhatsApp and most messengers remove the location.")),
      gpsLogsBox());
    return;
  }
  const canvas = h("canvas", { "aria-label": "Map of your photos. Click a group of photos to see them." });
  const box = h("div", { class: "map-box" }, canvas,
    h("div", { class: "map-tools" },
      h("button", { type: "button", class: "btn", "aria-label": "Zoom in", onclick: () => zoomMap(2) }, "+"),
      h("button", { type: "button", class: "btn", "aria-label": "Zoom out", onclick: () => zoomMap(0.5) }, "−"),
      h("button", { type: "button", class: "btn", "aria-label": "Show all", title: "Show all", onclick: () => { fitMap(); drawMap(); } }, icon("map"))),
    h("div", { class: "map-note" }, "Map: Natural Earth · places: GeoNames"));
  const list = h("div", { class: "place-list", role: "list" }, placeRows(r));
  view.append(h("div", { class: "places-layout" }, box, list), gpsLogsBox());
  MAP = { canvas, points: r.points, towns: placeTowns(r),
    scale: 1, ox: 0, oy: 0, clusters: [], images: new Map(), ro: null };
  MAP.points.forEach((p) => { const [x, y] = project(p[1], p[0]); p.x = x; p.y = y; });
  if (old) Object.assign(MAP, old); else fitMap();
  MAP.ro = new ResizeObserver(() => { if (!old && !MAP.sized) { fitMap(); MAP.sized = true; } drawMap(); });
  MAP.ro.observe(box);
  bindMap(canvas);
}

// GPS logs (gpslog.py): GPX files and Google location history give camera photos without GPS a place.
function gpsLogsBox() {
  const box = h("section", { class: "gps-logs", "aria-label": "GPS logs" });
  const file = h("input", { type: "file", accept: ".gpx,.json,.zip,application/gpx+xml,application/json,application/zip", hidden: true });
  const fill = (logs) => {
    box.replaceChildren(
      h("div", { class: "gps-head" },
        h("div", {}, h("h2", {}, "GPS logs"),
          h("p", { class: "sub" }, "A camera without GPS saves when, not where. Add where you were from your phone — a GPX file from a tracking app or watch, or your Google location history (Timeline export, Records.json, or a Takeout .zip) — and photos taken within 15 minutes of a point get that place. The log stays on this PC.")),
        h("button", { type: "button", class: "btn", onclick: () => file.click() }, icon("map"), "Add a GPS log…")),
      file,
      ...(logs.length ? [h("div", { class: "gps-list", role: "list" }, logs.map((l) => h("div", { class: "row", role: "listitem" },
        h("div", { class: "txt" }, h("strong", {}, nm(l.name)),
          h("span", { class: "sub" }, `${l.first.slice(0, 10)} to ${l.last.slice(0, 10)} · ${plural(l.points, "point")} · ${l.placed ? `${plural(l.placed, "photo")} placed from it` : "no photo placed from it yet"}`)),
        h("button", { type: "button", class: "btn small", onclick: async () => {
          const ok = await dialog({ title: `Remove ${nm(l.name)}?`, message: "Its points are taken out of the index, and the places that came from them. The file itself stays where it is.", okLabel: "Remove" });
          if (!ok) return;
          try { fill((await api("DELETE", `/gps-logs/${l.id}`)).logs); toast("GPS log removed."); renderPlaces(true); } catch (e) { toast(e.message); }
        } }, "Remove"))))] : []));
  };
  file.addEventListener("change", async () => {
    const f = file.files[0];
    file.value = "";
    if (!f) return;
    toast(`Reading ${nm(f.name)}…`, 60000);
    try {
      const res = await fetch(`/api/gps-logs?name=${encodeURIComponent(f.name)}`, { method: "POST", headers: { "X-Token": TOKEN }, body: f });
      const r = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(r.error || `Request failed (${res.status})`);
      const placed = r.logs.find((l) => l.id === r.id)?.placed || 0;
      toast(`${plural(r.points, "point")} from ${r.first.slice(0, 10)} to ${r.last.slice(0, 10)}. ${placed ? `${plural(placed, "photo")} got a place from it.` : "No photo without a place was taken at those times."}`, 8000);
      fill(r.logs);
      renderPlaces(true);
    } catch (e) { toast(e.message, 8000); }
  });
  api("GET", "/gps-logs").then((r) => fill(r.logs)).catch(() => fill([]));
  return box;
}

function fitMap() {
  const m = MAP;
  const W = m.canvas.clientWidth || 800, H = m.canvas.clientHeight || 500;
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const p of m.points) { x0 = Math.min(x0, p.x); y0 = Math.min(y0, p.y); x1 = Math.max(x1, p.x); y1 = Math.max(y1, p.y); }
  const span = Math.max(x1 - x0, (y1 - y0) * W / H, 0.05);
  m.scale = Math.min(W / span * 0.8, 2 ** 15, Math.max(W / 256, H / 256) * 2 ** 14);
  m.scale = Math.max(m.scale, Math.min(W, H) / 256);
  m.ox = W / 2 - (x0 + x1) / 2 * m.scale;
  m.oy = H / 2 - (y0 + y1) / 2 * m.scale;
}

function zoomMap(f, cx, cy) {
  const m = MAP;
  if (!m) return;
  const W = m.canvas.clientWidth, H = m.canvas.clientHeight;
  cx = cx ?? W / 2; cy = cy ?? H / 2;
  const ns = Math.min(Math.max(m.scale * f, Math.min(W, H) / 256), 2 ** 16);
  m.ox = cx - (cx - m.ox) * ns / m.scale;
  m.oy = cy - (cy - m.oy) * ns / m.scale;
  m.scale = ns;
  drawMap();
}

function bindMap(canvas) {
  let drag = null, moved = false;
  canvas.addEventListener("wheel", (e) => {
    e.preventDefault();
    const r = canvas.getBoundingClientRect();
    zoomMap(e.deltaY < 0 ? 1.25 : 0.8, e.clientX - r.left, e.clientY - r.top);
  }, { passive: false });
  canvas.addEventListener("pointerdown", (e) => {
    drag = { x: e.clientX, y: e.clientY, ox: MAP.ox, oy: MAP.oy };
    moved = false;
    canvas.setPointerCapture(e.pointerId);
  });
  canvas.addEventListener("pointermove", (e) => {
    if (!drag) { hoverMap(e); return; }
    const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
    if (Math.abs(dx) + Math.abs(dy) > 4) { moved = true; canvas.classList.add("dragging"); }
    MAP.ox = drag.ox + dx; MAP.oy = drag.oy + dy;
    drawMap();
  });
  canvas.addEventListener("pointerup", (e) => {
    canvas.classList.remove("dragging");
    const wasDrag = moved;
    drag = null;
    if (!wasDrag) clickMap(e);
  });
  canvas.addEventListener("dblclick", (e) => {
    const r = canvas.getBoundingClientRect();
    zoomMap(2, e.clientX - r.left, e.clientY - r.top);
  });
}

function clusterAt(e) {
  const r = MAP.canvas.getBoundingClientRect();
  const x = e.clientX - r.left, y = e.clientY - r.top;
  return MAP.clusters.find((c) => Math.abs(c.sx - x) <= c.size / 2 + 2 && Math.abs(c.sy - y) <= c.size / 2 + 2);
}

function hoverMap(e) {
  MAP.canvas.style.cursor = clusterAt(e) ? "pointer" : "";
}

function clickMap(e) {
  const c = clusterAt(e);
  if (!c) return;
  const pad = 0.002;
  const box = [c.s - pad, c.w - pad, c.n + pad, c.e + pad].map((v) => v.toFixed(5)).join(",");
  // Name the group after the town nearest to its middle.
  const mid = [(c.s + c.n) / 2, (c.w + c.e) / 2];
  let best = null, bd = Infinity;
  for (const t of MAP.towns) {
    const d = (t.lat - mid[0]) ** 2 + ((t.lon - mid[1]) * Math.cos(mid[0] * Math.PI / 180)) ** 2;
    if (d < bd) { bd = d; best = t; }
  }
  openPlace("area", box, best ? `Around ${nm(best.name)}` : "This area", `${plural(c.count, "photo")} on the map${best ? " · " + nm(best.country) : ""}`);
}

function drawMap() {
  const m = MAP;
  if (!m) return;
  const c = m.canvas;
  const dpr = window.devicePixelRatio || 1;
  const W = c.clientWidth, H = c.clientHeight;
  if (!W || !H) return;
  if (c.width !== Math.round(W * dpr) || c.height !== Math.round(H * dpr)) { c.width = Math.round(W * dpr); c.height = Math.round(H * dpr); }
  const g = c.getContext("2d");
  const css = getComputedStyle(document.documentElement);
  const col = (n) => css.getPropertyValue(n).trim();
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.fillStyle = col("--map-sea");
  g.fillRect(0, 0, W, H);
  const { scale, ox, oy } = m;
  // Land, drawn once per horizontal copy that is on screen.
  const copies = [];
  for (let k = -1; k <= 1; k++) { const off = k * 256 * scale; if (ox + off < W && ox + off + 256 * scale > 0) copies.push(off); }
  const path = (lines, close) => {
    g.beginPath();
    for (const off of copies) {
      for (const L of lines) {
        g.moveTo(L[0] * scale + ox + off, L[1] * scale + oy);
        for (let i = 2; i < L.length; i += 2) g.lineTo(L[i] * scale + ox + off, L[i + 1] * scale + oy);
        if (close) g.closePath();
      }
    }
  };
  path(WORLD.land, true);
  g.fillStyle = col("--map-land");
  g.fill("evenodd");
  g.strokeStyle = col("--map-coast");
  g.lineWidth = 1;
  g.stroke();
  path(WORLD.borders, false);
  g.strokeStyle = col("--map-border");
  g.setLineDash([3, 3]);
  g.stroke();
  g.setLineDash([]);
  // Your photos, grouped into squares that don't overlap.
  const cell = 64;
  const groups = new Map();
  for (const p of m.points) {
    const sx = p.x * scale + ox, sy = p.y * scale + oy;
    if (sx < -cell || sy < -cell || sx > W + cell || sy > H + cell) continue;
    const key = Math.floor(sx / cell) + ":" + Math.floor(sy / cell);
    let gr = groups.get(key);
    if (!gr) { gr = { count: 0, x: 0, y: 0, id: p[2], s: 90, n: -90, w: 180, e: -180 }; groups.set(key, gr); }
    const n = p[5] || 1;                    // one point can be several photos at one spot (places.points)
    gr.count += n; gr.x += sx * n; gr.y += sy * n;
    gr.s = Math.min(gr.s, p[0]); gr.n = Math.max(gr.n, p[0]); gr.w = Math.min(gr.w, p[1]); gr.e = Math.max(gr.e, p[1]);
  }
  m.clusters = [...groups.values()].map((gr) => ({ ...gr, sx: gr.x / gr.count, sy: gr.y / gr.count,
    size: gr.count > 1 ? Math.min(58, 40 + Math.log2(gr.count) * 3) : 40 }));
  m.clusters.sort((a, b) => a.count - b.count);
  for (const cl of m.clusters) {
    const s = cl.size, x = cl.sx - s / 2, y = cl.sy - s / 2;
    g.save();
    g.shadowColor = "rgba(0,0,0,.5)"; g.shadowBlur = 8; g.shadowOffsetY = 2;
    g.fillStyle = col("--map-frame");
    roundRect(g, x - 2, y - 2, s + 4, s + 4, 9);
    g.fill();
    g.restore();
    const img = mapImage(cl.id);
    g.save();
    roundRect(g, x, y, s, s, 7);
    g.clip();
    if (img.complete && img.naturalWidth) {
      const k = Math.max(s / img.naturalWidth, s / img.naturalHeight);
      const iw = img.naturalWidth * k, ih = img.naturalHeight * k;
      g.drawImage(img, cl.sx - iw / 2, cl.sy - ih / 2, iw, ih);
    } else {
      g.fillStyle = col("--map-empty");
      g.fillRect(x, y, s, s);
    }
    g.restore();
    if (cl.count > 1) {
      const label = cl.count > 999 ? `${Math.round(cl.count / 100) / 10}k` : String(cl.count);
      g.font = "600 12px Segoe UI, system-ui, sans-serif";
      const tw = g.measureText(label).width + 12;
      g.fillStyle = col("--accent");
      roundRect(g, x + s - tw + 6, y - 8, tw, 20, 10);
      g.fill();
      g.fillStyle = col("--on-accent");
      g.textBaseline = "middle";
      g.fillText(label, x + s - tw + 12, y + 2);
    }
  }
}

function mapImage(id) {
  let img = MAP.images.get(id);
  if (!img) {
    img = new Image();
    img.onload = () => { if (MAP) requestAnimationFrame(drawMap); };
    img.src = thumbUrl(id);
    MAP.images.set(id, img);
  }
  return img;
}

function roundRect(g, x, y, w, hh, r) {
  g.beginPath();
  g.moveTo(x + r, y);
  g.arcTo(x + w, y, x + w, y + hh, r);
  g.arcTo(x + w, y + hh, x, y + hh, r);
  g.arcTo(x, y + hh, x, y, r);
  g.arcTo(x, y, x + w, y, r);
  g.closePath();
}
