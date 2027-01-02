"use strict";
// Events (events.py) in Albums on the PC: the library sorted into trips, days out, celebrations and
// times at home, each with its best shots (quality.py). Three pages: the events by year, one event
// (best shots, then its photos by moment) and one burst.

const EV = { part: "events", page: "list", event: null, kind: "", bestOnly: false, burst: null, sel: null, gen: 0, list: null };
const EV_KINDS = [["", "All"], ["trip", "Trips"], ["out", "Days out"], ["party", "Celebrations"], ["home", "At home"]];
const EV_KIND_LABEL = { trip: "Trip", out: "Day out", party: "Celebration", home: "At home" };
const EV_OCCASION = { birthday: "Birthday", christmas: "Christmas", wedding: "Wedding", new_year: "New Year's Eve",
  halloween: "Halloween", party: "Party" };
const EV_PART = { sharp: "Sharpness", light: "Exposure", eyes: "Eyes open", frontal: "Facing the camera", framing: "No face cut off" };

function albumsSwitch() {
  const b = (part, label) => h("button", { type: "button", "aria-pressed": String(EV.part === part),
    onclick: () => { if (EV.part !== part) { EV.part = part; EV.page = "list"; renderAlbums(); } } }, label);
  return h("div", { class: "segmented albums-switch", role: "group", "aria-label": "Albums" }, b("events", "Events"), b("albums", "My albums"));
}

const evJoin = (names) => { try { return new Intl.ListFormat(UI.locale, { type: "conjunction" }).format(names); } catch { return names.join(", "); } };

function eventTitle(e) {
  if (e.named) return nm(e.title);
  if (e.kind === "trip" || (e.trip && !e.occasion)) return tripTitle(e);
  const who = e.people && e.people.length ? evJoin(e.people.map(nm)) : "";
  if (e.occasion) {
    const what = EV_OCCASION[e.occasion] || "Celebration";
    return who ? `${what} with ${who}` : what;
  }
  if (e.kind === "out") return e.town ? nm(e.town) : "Day out";
  return who ? `At home with ${who}` : "At home";
}

function eventWhen(e) {
  if (e.days > 1) return `${tripDates({ start: e.start.slice(0, 10), end: e.end.slice(0, 10) })} · ${plural(e.days, "day")}`;
  const d = dayDate(e.start), h0 = +e.start.slice(11, 13), h1 = +e.end.slice(11, 13);
  const part = h1 - h0 >= 8 ? "all day" : h0 < 12 ? "morning" : h0 < 17 ? "afternoon" : "evening";
  return `${d.toLocaleDateString(UI.locale, { weekday: "long", day: "numeric", month: "long", year: "numeric" })} · ${tr(part)}`;
}

function eventWhere(e) {
  if (e.kind === "home" || (e.kind === "party" && (e.km === null || e.km <= 3))) return tr("At home");
  return [e.town, countryName(e.country)].filter(Boolean).map(nm).filter((x, i, a) => a.indexOf(x) === i).join(", ");
}

const evCounts = (photos, videos) => [photos ? plural(photos, "photo") : "", videos ? plural(videos, "video") : ""].filter(Boolean).join(", ");
const starSvg = () => icon("starOn");

async function renderEvents() {
  const view = $("#view-albums");
  const gen = ++EV.gen;
  if (EV.page === "event" && EV.event) return renderEvent(view, EV.event, gen);
  if (EV.page === "burst" && EV.burst) return renderBurst(view, gen);
  let r;
  try { r = EV.list = await api("GET", "/events"); } catch (e) { toast(e.message); return; }
  if (S.view !== "albums" || gen !== EV.gen) return;
  view.innerHTML = "";
  view.append(albumsSwitch(), h("div", { class: "page-head" },
    h("div", {}, h("h1", {}, "Events"),
      h("p", {}, "ImageSorter groups your photos into events by when and where they were taken. New photos join by themselves."))));
  if (r.scored < r.photos) {
    view.append(h("p", { class: "sub events-note" }, `Best shots are still being worked out: ${fmtNum(r.scored)} of ${plural(r.photos, "photo")} so far.`));
  }
  if (!r.events.length) {
    view.append(h("div", { class: "empty" }, h("h2", {}, "No events yet"),
      h("p", {}, "Events show up once photos have dates. A trip needs places; an afternoon at home needs about a dozen photos.")));
    return;
  }
  const kinds = EV_KINDS.filter(([k]) => !k || r.counts[k]);
  if (kinds.length > 2) {
    view.append(h("div", { class: "chips travel-chips" }, kinds.map(([k, label]) => h("button", { type: "button", class: "chip",
      "aria-pressed": String(EV.kind === k), onclick: () => { EV.kind = k; renderEvents(); } }, label,
      k ? h("span", { class: "n" }, fmtNum(r.counts[k])) : null))));
  }
  const years = new Map();
  for (const e of r.events.filter((x) => !EV.kind || x.kind === EV.kind)) {
    const y = e.start.slice(0, 4);
    if (!years.has(y)) years.set(y, []);
    years.get(y).push(e);
  }
  for (const [y, list] of years) {
    view.append(h("div", { class: "travel-year" }, h("h2", {}, y), h("span", {}, plural(list.length, "event"))),
      h("div", { class: "trip-grid" }, list.map(eventCard)));
  }
}

function eventCard(e) {
  return h("button", { type: "button", class: "trip-card event-card", onclick: () => { EV.page = "event"; EV.event = { ...e, detail: null }; renderEvents(); $("#main").scrollTop = 0; } },
    h("span", { class: "trip-cover n1 event-cover" },
      h("img", { src: thumbUrl(e.cover), alt: "", loading: "lazy", onerror: (x) => { x.target.style.visibility = "hidden"; } }),
      h("span", { class: "ev-kind" }, e.occasion ? EV_OCCASION[e.occasion] : EV_KIND_LABEL[e.kind]),
      e.best ? h("span", { class: "ev-best" }, starSvg(), plural(e.best, "best shot")) : null),
    h("strong", {}, eventTitle(e)),
    h("span", { class: "trip-when" }, eventWhen(e)),
    h("span", {}, [eventWhere(e), evCounts(e.photos, e.videos)].filter(Boolean).join(" · ")));
}

function evBack(label, to) {
  return h("button", { type: "button", class: "btn small ev-back", onclick: to }, icon("left"), label);
}

async function renderEvent(view, e, gen) {
  const toList = () => { EV.page = "list"; EV.event = null; renderEvents(); };
  const who = e.people && e.people.length ? tr(`with ${evJoin(e.people.map(nm))}`) : "";
  const head = h("div", { class: "page-head" },
    h("div", {}, h("h1", {}, eventTitle(e)), h("p", {}, eventWhen(e)),
      h("p", {}, [eventWhere(e), evCounts(e.photos, e.videos), who].filter(Boolean).join(" · "))),
    h("div", { class: "ev-actions" },
      h("button", { type: "button", class: "btn", onclick: () => renameEvent(e) }, "Rename"),
      h("button", { type: "button", class: "btn", onclick: () => hideEvent(e) }, "Hide"),
      h("button", { type: "button", class: "btn", "aria-pressed": String(EV.bestOnly), onclick: () => { EV.bestOnly = !EV.bestOnly; renderEvents(); } },
        EV.bestOnly ? `Show all ${fmtNum(e.photos + e.videos)}` : "Best shots only"),
      h("button", { type: "button", class: "btn primary", onclick: () => keepEvent(e) }, icon("album"), e.album ? "Update the album" : "Keep as album")));
  const body = h("div", { class: "ev-body" });
  view.innerHTML = "";
  view.append(albumsSwitch(), evBack("Events", toList), head, body);
  let d = e.detail;
  if (!d) {
    body.append(h("p", { class: "sub" }, "Loading…"));
    try { d = e.detail = await api("GET", `/events/${e.id}`); } catch (err) { body.replaceChildren(h("p", {}, err.message)); return; }
    if (gen !== EV.gen || S.view !== "albums") return;
  }
  body.innerHTML = "";
  const all = d.moments.flatMap((m) => m.items);
  if (d.best_items.length) {
    body.append(h("div", { class: "travel-year" }, h("h2", {}, "Best shots"),
      h("span", {}, `${fmtNum(d.best_items.length)} of ${fmtNum(e.photos + e.videos)}, one per moment`)),
    h("div", { class: "ev-best-grid" }, d.best_items.map((it, i) => h("button", { type: "button", class: "tile" + (i === 0 ? " wide" : ""),
      "aria-label": "Photo", onclick: () => viewEventItems(d.best_items, it.id) },
    h("img", { src: i === 0 ? withToken(`/preview/${it.id}`) : thumbUrl(it.id), alt: "", loading: "lazy" }),
    it.score !== null ? h("span", { class: "ev-score" }, starSvg(), String(it.score)) : null))));
  }
  if (EV.bestOnly) return;
  for (const m of d.moments) {
    const t0 = parseLocal(m.start);
    const bursts = m.items.filter((it) => it.burst).length;
    const videos = m.items.filter((it) => it.kind === "video").length;
    const label = e.kind === "trip" ? t0.toLocaleDateString(UI.locale, { weekday: "long", day: "numeric", month: "long" })
      : t0.toLocaleTimeString(UI.locale, { hour: "2-digit", minute: "2-digit" });
    body.append(h("div", { class: "ev-moment" }, h("strong", {}, label),
      h("span", {}, [m.towns.map(nm).join(", "), evCounts(m.items.length - videos, videos), bursts ? plural(bursts, "burst") : ""].filter(Boolean).join(" · "))),
    h("div", { class: "grid ev-grid" }, m.items.map((it) => h("button", { type: "button", class: "tile",
      "aria-label": it.burst ? `Burst of ${it.burst} photos` : it.kind === "video" ? "Video" : "Photo",
      onclick: () => {
        if (it.burst) { EV.page = "burst"; EV.burst = it; EV.sel = null; renderEvents(); $("#main").scrollTop = 0; } else viewEventItems(all, it.id);
      } },
    it.thumb ? h("img", { src: thumbUrl(it.id), alt: "", loading: "lazy" }) : null,
    it.burst ? h("span", { class: "ev-burst" }, icon("layers"), String(it.burst)) : null,
    it.best ? h("span", { class: "ev-dot", title: "Best shot" }, starSvg()) : null,
    it.kind === "video" ? h("span", { class: "vid" }, icon("play"), fmtDuration(it.duration)) : null))));
  }
}

// The viewer goes through these items; the library's own list comes back when it closes.
function viewEventItems(items, id) {
  if (!S.evSaved) S.evSaved = { items: S.items, total: S.total, done: S.done };
  Object.assign(S, { items: [...items], total: items.length, done: true });
  openViewer(Math.max(0, items.findIndex((x) => x.id === id)));
}

async function renameEvent(e) {
  const name = await dialog({ title: "Rename the event", okLabel: "Save", input: { value: e.named ? e.title : plainText(tr(eventTitle(e))) } });
  if (!name) return;
  try { await api("POST", `/events/${e.id}`, { name }); } catch (err) { toast(err.message); return; }
  e.title = name; e.named = true;
  renderEvents();
}

async function hideEvent(e) {
  const ok = await dialog({ title: "Hide this event?", message: "It is no longer listed in Events. Its photos stay where they are and in the library.", okLabel: "Hide" });
  if (!ok) return;
  try { await api("POST", `/events/${e.id}`, { hidden: true }); } catch (err) { toast(err.message); return; }
  EV.page = "list"; EV.event = null;
  renderEvents();
}

async function keepEvent(e) {
  let r;
  try { r = await api("POST", `/events/${e.id}/album`); } catch (err) { toast(err.message); return; }
  e.album = r.album.id;
  toast(`Kept as the album ${nm(r.album.name)}.`);
  renderEvents();
}

async function renderBurst(view, gen) {
  const toEvent = () => { EV.page = "event"; EV.burst = null; renderEvents(); };
  let b;
  try { b = await api("GET", `/burst/${EV.burst.id}`); } catch (err) { toast(err.message); toEvent(); return; }
  if (gen !== EV.gen || S.view !== "albums") return;
  const sel = b.items.find((x) => x.id === EV.sel) || b.items.find((x) => x.id === b.best) || b.items[0];
  const isBest = sel.id === b.best;
  const t0 = parseLocal(b.items[0].taken);
  const secs = b.seconds !== null ? Math.max(1, Math.round(b.seconds)) : null;
  view.innerHTML = "";
  view.append(albumsSwitch(), evBack(EV.event ? eventTitle(EV.event) : "Events", toEvent),
    h("div", { class: "page-head" }, h("div", {}, h("h1", {}, "Burst"),
      h("p", {}, [secs !== null ? `${plural(b.items.length, "photo")} within ${plural(secs, "second")}` : plural(b.items.length, "photo"),
        t0 ? t0.toLocaleTimeString(UI.locale, { hour: "2-digit", minute: "2-digit" }) : ""].filter(Boolean).join(" · ")))),
    h("div", { class: "ev-burst-view" },
      h("div", { class: "ev-burst-pick" + (isBest ? " best" : "") }, h("img", { src: withToken(`/preview/${sel.id}`), alt: "" }),
        h("span", { class: "ev-best" }, isBest ? "Best shot" : sel.score !== null ? `Score ${sel.score}` : "Not scored yet",
          isBest && sel.score !== null ? ` · ${sel.score}` : "")),
      h("div", { class: "ev-burst-side" },
        h("p", {}, isBest ? (sel.pick === 1 ? "You picked this one." : "The sharpest and best lit of the burst, with eyes open where there are faces.")
          : sel.why || "Good, but the best one scores higher."),
        h("div", { class: "ev-burst-grid" }, b.items.map((it) => h("button", { type: "button", class: "tile",
          "aria-pressed": String(it.id === sel.id), "aria-label": it.score !== null ? `Photo, score ${it.score}` : "Photo",
          onclick: () => { EV.sel = it.id; renderEvents(); } },
        h("img", { src: thumbUrl(it.id), alt: "", loading: "lazy" }),
        it.score !== null ? h("span", { class: "ev-score" + (it.id === b.best ? "" : " plain") }, String(it.score)) : null))),
        h("div", { class: "ev-actions" },
          !isBest ? h("button", { type: "button", class: "btn primary", onclick: async () => {
            try { await api("POST", `/best/${sel.id}`, { pick: 1 }); } catch (err) { toast(err.message); return; }
            toast("This is now the best shot of the burst.");
            if (EV.event) EV.event.detail = null;
            renderEvents();
          } }, "Use this one as the best") : null,
          h("button", { type: "button", class: "btn", onclick: () => viewEventItems(b.items, sel.id) }, "Open in the viewer"),
          h("button", { type: "button", class: "btn", onclick: () => showView("cleanup") }, "Clean up")),
        h("p", { class: "sub" }, "Nothing is deleted here. In the event, the burst shows as one photo with its count. Clean up → Series lists every burst."))));
}

// In the viewer's panel: why a photo is (or is not) a best shot.
function qualityInPanel(d, it) {
  const q = d.quality;
  if (!q) return null;
  const box = h("div", { class: "q-box" });
  const draw = () => {
    box.replaceChildren(
      h("div", { class: "q-head" }, h("strong", {}, "Best-shot score"), h("span", { class: "q-score" }, String(d.quality.score))),
      ...Object.entries(d.quality.parts).filter(([, v]) => v !== null).map(([k, v]) => h("div", { class: "q-row" }, h("span", {}, EV_PART[k]),
        h("span", { class: "q-bar", role: "img", "aria-label": `${Math.round(v * 100)} %` }, h("span", { style: `width:${Math.round(v * 100)}%` })))),
      h("p", { class: "sub" }, d.quality.faces ? "Worked out from the photo itself." :
        "Worked out from the photo itself. Eyes and faces count when People is on."),
      h("button", { type: "button", class: "btn small", onclick: async () => {
        const pick = d.quality.hand === -1 ? 0 : -1;
        try { d.quality = (await api("POST", `/best/${it.id}`, { pick })).quality; } catch (err) { toast(err.message); return; }
        toast(pick === -1 ? "This photo is no longer picked as a best shot." : "This photo can be a best shot again.");
        draw();
      } }, d.quality.hand === -1 ? "Can be a best shot again" : "Not a best shot"));
  };
  draw();
  return box;
}

// Albums in the sidebar again, while on an event or a burst: back to the events.
document.querySelector('.nav-item[data-view="albums"]')?.addEventListener("click", () => {
  if (S.view === "albums") { EV.page = "list"; EV.event = EV.burst = null; }
}, true);
