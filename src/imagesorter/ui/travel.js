"use strict";
// Travel: the trips worked out from where and when photos were taken (trips.py), newest first and
// by year, and the places pinned to visit (from the globe in Places, when this version has it).

const TRAVEL = { dayTrips: false };
const NEAR_KM = 50;

function kmBetween(lat1, lon1, lat2, lon2) {
  const r = Math.PI / 180, a = Math.sin((lat2 - lat1) * r / 2) ** 2 +
    Math.cos(lat1 * r) * Math.cos(lat2 * r) * Math.sin((lon2 - lon1) * r / 2) ** 2;
  return 12742 * Math.asin(Math.sqrt(a));
}

// "10–14 May 2023" in the language in use.
function tripDates(t) {
  const fmt = new Intl.DateTimeFormat(UI.locale, { day: "numeric", month: "long", year: "numeric" });
  const a = dayDate(t.start), b = dayDate(t.end);
  return t.start === t.end || !fmt.formatRange ? fmt.format(a) : fmt.formatRange(a, b);
}

// "Florence, Siena and Rome", "Florenz, Siena und Rom": the names joined the way the language does.
function tripTitle(t) {
  const names = (t.names && t.names.length ? t.names : [t.title])
    .map((n) => nm((t.countries || []).some((c) => c.name === n) || t.country === n ? countryName(n) : n));
  try { return new Intl.ListFormat(UI.locale, { type: "conjunction" }).format(names); } catch { return names.join(", "); }
}

function openTrip(t) {
  openScope({ kind: "trip", id: t.id, name: tripTitle(t), sub: tripDates(t) }, { from: t.start, to: t.end });
}

// The pins API comes with the globe; without it (an older or newer build) there is simply no list.
async function loadPins() {
  try { return (await api("GET", "/pins")).pins || []; } catch { return null; }
}

async function renderTravel() {
  const view = $("#view-travel");
  let r, pins, pts = [];
  try { [r, pins] = await Promise.all([api("GET", "/travel"), loadPins()]); } catch (e) { toast(e.message); return; }
  if (pins && pins.length) { try { pts = (await api("GET", "/places")).points; } catch { /* counts left out */ } }
  if (S.view !== "travel") return;
  view.innerHTML = "";
  const shown = r.trips.filter((t) => TRAVEL.dayTrips || t.days > 1);
  const dayTrips = r.trips.length - r.trips.filter((t) => t.days > 1).length;
  const home = r.home;
  view.append(h("div", { class: "page-head" },
    h("div", {}, h("h1", {}, "Travel"),
      h("p", {}, home
        ? `${plural(r.trips.filter((t) => t.days > 1).length, "trip")} away from ${nm(home.name) || "home"}, worked out from where and when your photos were taken.`
        : "Trips show up here once photos have places.")),
    home ? h("button", { type: "button", class: "btn", onclick: () => pickHome(home) }, icon("pin"), `Home: ${nm(home.name) || "?"}`) : null));
  if (pins) view.append(renderPins(pins, pts, r.trips));
  if (!home || !r.trips.length) {
    view.append(h("div", { class: "empty" }, h("h2", {}, "No trips yet"),
      h("p", {}, `ImageSorter takes the town with photos on the most days as home. Days with photos more than ${NEAR_KM} km from there make a trip. Phones save where a photo was taken; see Places for camera photos without GPS.`)));
    return;
  }
  if (dayTrips) {
    view.append(h("div", { class: "chips travel-chips" },
      h("button", { type: "button", class: "chip", "aria-pressed": String(TRAVEL.dayTrips),
        onclick: () => { TRAVEL.dayTrips = !TRAVEL.dayTrips; renderTravel(); } },
      TRAVEL.dayTrips ? "Day trips shown" : `Show ${plural(dayTrips, "day trip")} too`)));
  }
  const years = new Map();
  for (const t of shown) {
    const y = t.start.slice(0, 4);
    if (!years.has(y)) years.set(y, []);
    years.get(y).push(t);
  }
  for (const [y, list] of years) {
    const days = list.reduce((a, t) => a + t.days, 0);
    view.append(h("div", { class: "travel-year" }, h("h2", {}, y), h("span", {}, `${plural(list.length, "trip")} · ${plural(days, "day")} away`)));
    view.append(h("div", { class: "trip-grid" }, list.map(tripCard)));
  }
}

function tripCard(t) {
  const covers = t.cover.slice(0, t.cover.length >= 3 ? 3 : 1);
  const towns = t.towns.slice(0, 3).map((x) => x.name);
  const named = new Set(t.names || [t.title]);
  const countries = t.countries.map((c) => c.name).filter((c) => !named.has(c)).map(countryName);
  const where = [...towns.filter((x) => !named.has(x)), ...countries].slice(0, 4).map(nm).join(", ");
  const counts = [t.photos ? plural(t.photos, "photo") : "", t.videos ? plural(t.videos, "video") : ""].filter(Boolean).join(", ");
  return h("button", { type: "button", class: "trip-card", onclick: () => openTrip(t), title: "Show these days in the library" },
    h("span", { class: `trip-cover n${covers.length}` },
      covers.length ? covers.map((id) => h("img", { src: thumbUrl(id), alt: "", loading: "lazy", onerror: (e) => { e.target.style.visibility = "hidden"; } }))
        : icon("map")),
    h("strong", {}, tripTitle(t)),
    h("span", { class: "trip-when" }, `${tripDates(t)} · ${plural(t.days, "day")}`),
    where ? h("span", { class: "trip-where" }, where) : null,
    h("span", { class: "trip-n" }, counts, t.km ? ` · ${fmtNum(t.km)} km` : ""));
}

function renderPins(pins, pts, trips) {
  const box = h("section", { class: "pins card" }, h("h2", {}, "Places to visit"));
  if (!pins.length) {
    box.append(h("p", { class: "sub" }, "Pin places you want to see on the globe in Places. They are listed here with your photos from nearby."));
    return box;
  }
  const list = h("div", { class: "pin-list" });
  for (const p of pins) {
    const near = pts.filter((q) => Math.abs(q[0] - p.lat) < 1 && kmBetween(p.lat, p.lon, q[0], q[1]) <= NEAR_KM).length;
    const been = trips.find((t) => t.towns.some((x) => x.lat != null && kmBetween(p.lat, p.lon, x.lat, x.lon) <= NEAR_KM));
    const where = [p.city, countryName(p.country)].filter(Boolean).map(nm).join(", ");
    const dlat = NEAR_KM / 111, dlon = NEAR_KM / (111 * Math.max(0.2, Math.cos(p.lat * Math.PI / 180)));
    const bbox = [p.lat - dlat, p.lon - dlon, p.lat + dlat, p.lon + dlon].map((v) => v.toFixed(4)).join(",");
    list.append(h("div", { class: "pin-row" },
      h("span", { class: "pin-dot" }, icon("pin")),
      h("div", { class: "pin-text" },
        h("strong", {}, nm(p.name) || where || "Pinned place"),
        p.note ? h("span", {}, nm(p.note)) : null,
        h("span", { class: "sub" }, where && p.name ? [where, " · "] : null,
          been ? `You were near here: ${tripDates(been)}` : "Not been yet")),
      near ? h("button", { type: "button", class: "btn small", onclick: () => openPlace("area", bbox, nm(p.name) || where, `Within ${NEAR_KM} km`) },
        icon("photo"), `${plural(near, "photo")} from nearby`) : null,
      h("button", { type: "button", class: "btn small", onclick: () => { S.globePin = p.id; localStorage.setItem("places-view", "globe"); showView("places"); } },
        icon("map"), "Show on the globe")));
  }
  box.append(list);
  return box;
}

// Home: a town picked by name, or back to the town with photos on the most days.
function pickHome(home) {
  const back = $("#dialog");
  let picked = null, timer = null;
  const field = h("input", { type: "text", placeholder: "Town", "aria-label": "Town", autocomplete: "off" });
  const results = h("div", { class: "place-results", role: "listbox", "aria-label": "Places" });
  const save = h("button", { type: "button", class: "btn primary", disabled: true, onclick: () => done(picked) }, "Set as home");
  const close = () => { back.hidden = true; back.innerHTML = ""; document.removeEventListener("keydown", onKey, true); };
  const onKey = (e) => { if (e.key === "Escape") { e.stopPropagation(); close(); } };
  const done = async (place) => {
    close();
    try {
      await api("POST", "/travel/home", { home: place });
      renderTravel();
    } catch (e) { toast(e.message); }
  };
  const find = async () => {
    const q = field.value.trim();
    if (q.length < 2) { results.innerHTML = ""; return; }
    let r;
    try { r = await api("GET", `/places/find?q=${encodeURIComponent(q)}`); } catch { return; }
    if (field.value.trim() !== q) return;
    results.innerHTML = "";
    for (const p of r.places.filter((x) => x.level === "town")) {
      const btn = h("button", { type: "button", class: "folder-row", role: "option", ondblclick: () => done(p),
        onclick: () => { picked = p; results.querySelectorAll(".picked").forEach((b) => b.classList.remove("picked")); btn.classList.add("picked"); save.disabled = false; } },
        icon("pin"), h("span", {}, nm(p.name), h("span", { class: "sub" }, nm(p.sub))));
      results.append(btn);
    }
    if (!results.children.length) results.append(h("p", { class: "sub" }, "No town of that name."));
    results.querySelector("button")?.click();
  };
  field.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(find, 150); });
  field.addEventListener("keydown", (e) => { if (e.key === "Enter" && picked) { e.preventDefault(); done(picked); } });
  back.innerHTML = "";
  back.append(h("div", { class: "dialog wide", role: "dialog", "aria-modal": "true", "aria-label": "Home" },
    h("h2", {}, "Where is home?"),
    h("p", {}, home.set
      ? `Trips are the days with photos more than ${NEAR_KM} km from here.`
      : `ImageSorter took ${nm(home.name) || "this town"}: it has photos on the most days. Trips are the days with photos more than ${NEAR_KM} km from home.`),
    h("div", { class: "inline-form" }, field), results,
    h("div", { class: "actions" },
      home.set ? h("button", { type: "button", class: "btn", onclick: () => done(null) }, "Work it out again") : null,
      h("span", { class: "grow" }),
      h("button", { type: "button", class: "btn", onclick: close }, "Cancel"), save)));
  back.hidden = false;
  document.addEventListener("keydown", onKey, true);
  field.focus();
}
