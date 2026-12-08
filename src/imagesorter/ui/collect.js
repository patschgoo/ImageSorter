"use strict";
// Favourites and albums (the Albums screen, the star and albums in the viewer), choosing
// several items in the library, and Copy out (copying a selection or a whole view into a
// folder, or a zip on a NAS). Uses the helpers in app.js (h, api, icon, S, loadMore, ...).

// ---------------------------------------------------------------------------
// Albums screen
// ---------------------------------------------------------------------------
async function renderAlbums() {
  const view = $("#view-albums");
  if (typeof renderEvents === "function" && EV.part === "events") { renderEvents(); return; }
  let r;
  try { r = await api("GET", "/albums"); } catch (e) { toast(e.message); return; }
  if (S.view !== "albums") return;
  S.albums = r.albums;
  view.innerHTML = "";
  if (typeof albumsSwitch === "function") view.append(albumsSwitch());
  view.append(h("div", { class: "page-head" },
    h("div", {}, h("h1", {}, "Albums"),
      h("p", {}, "Your favourites and the albums you made. Photos stay where they are; an album only remembers which ones belong to it, also when files move.")),
    h("button", { type: "button", class: "btn primary", onclick: newAlbum }, icon("plus"), "New album")));
  const cards = [h("button", { type: "button", class: "album-card fav", onclick: openFavorites },
    h("span", { class: "cover" }, icon("starOn")),
    h("strong", {}, "Favourites"), h("span", {}, plural(r.favorites, "item")))];
  for (const a of r.albums) {
    cards.push(h("button", { type: "button", class: "album-card", onclick: () => openAlbum(a) },
      a.cover ? h("img", { class: "cover", src: thumbUrl(a.cover), alt: "", loading: "lazy" }) : h("span", { class: "cover" }, icon("album")),
      h("strong", {}, nm(a.name)), h("span", {}, plural(a.count, "item"))));
  }
  view.append(h("div", { class: "album-grid" }, cards));
  if (!r.albums.length) {
    view.append(h("div", { class: "card" }, h("h2", {}, "Making an album"),
      h("p", {}, "In the viewer, click “Add to album”. Or in the library click “Select”, pick photos and videos, and click “Add to album”. ",
        "A star (“Favourite”) in the viewer puts a photo in Favourites.")));
  }
}

async function newAlbum() {
  const name = await dialog({ title: "New album", okLabel: "Create", input: { placeholder: "Summer 2024" } });
  if (!name) return;
  try {
    const r = await api("POST", "/albums", { name });
    toast(`Album “${nm(name)}” made. Add photos from the viewer or with Select in the library.`);
    if (S.view === "albums") renderAlbums();
    return r.id;
  } catch (e) { toast(e.message); }
}

function openFavorites() { openScope({ kind: "fav", name: "Favourites" }, { fav: "1" }); }
function openAlbum(a) { openScope({ kind: "album", id: a.id, name: a.name }, { album: String(a.id) }); }

// The header above the library while it shows Favourites or one album.
function renderCollectScope(box, sc, close) {
  const tools = h("div", { class: "tools" });
  if (sc.kind === "album") {
    tools.append(
      h("button", { type: "button", class: "btn small", onclick: async () => {
        const name = await dialog({ title: "Rename album", okLabel: "Rename", input: { value: sc.name } });
        if (!name) return;
        try { await api("POST", `/albums/${sc.id}`, { name }); sc.name = name; renderScope(); } catch (e) { toast(e.message); }
      } }, "Rename"),
      h("button", { type: "button", class: "btn small danger", onclick: async () => {
        const ok = await dialog({ title: `Delete the album “${nm(sc.name)}”?`, message: "Only the album goes. The photos and videos in it stay in your library and on your drives.", okLabel: "Delete album", danger: true });
        if (!ok) return;
        try { await api("POST", `/albums/${sc.id}`, { delete: true }); toast("Album deleted."); leaveScope(); showView("albums"); } catch (e) { toast(e.message); }
      } }, "Delete album"));
  }
  tools.append(close);
  box.append(h("span", { class: "pin" }, icon(sc.kind === "fav" ? "starOn" : "album")),
    h("div", { class: "who" }, h("strong", {}, sc.kind === "fav" ? sc.name : nm(sc.name)), h("span", {}, sc.kind === "fav" ? "Photos and videos you gave a star" : "Album")),
    tools);
}

// ---------------------------------------------------------------------------
// In the viewer: the star and the albums of this item
// ---------------------------------------------------------------------------
function collectInPanel(d, it) {
  const box = h("div", { class: "collect" });
  const draw = () => {
    box.innerHTML = "";
    const star = h("button", { type: "button", class: `btn small star ${d.favorite ? "on" : ""}`, "aria-pressed": String(!!d.favorite),
      title: d.favorite ? "Remove from Favourites" : "Add to Favourites", onclick: async () => {
        try {
          await api("POST", "/favorite", { ids: [it.id], on: !d.favorite });
          d.favorite = !d.favorite;
          draw();
          if (S.filters.fav && !d.favorite) toast("Removed from Favourites.");
        } catch (e) { toast(e.message); }
      } }, icon(d.favorite ? "starOn" : "star"), d.favorite ? "Favourite" : "Add to Favourites");
    const add = h("button", { type: "button", class: "btn small", onclick: async () => {
      const a = await pickAlbum([it.id]);
      if (a) { d.albums = [...(d.albums || []).filter((x) => x.id !== a.id), a]; draw(); }
    } }, icon("album"), "Add to album…");
    const chips = (d.albums || []).map((a) => h("span", { class: "name-tag album-tag" },
      h("button", { type: "button", class: "link", onclick: () => openAlbum(a) }, nm(a.name)),
      h("button", { type: "button", class: "x", "aria-label": `Remove from ${nm(a.name)}`, onclick: async () => {
        try { await api("POST", `/albums/${a.id}`, { remove: [it.id] }); d.albums = d.albums.filter((x) => x.id !== a.id); draw(); } catch (e) { toast(e.message); }
      } }, icon("close"))));
    box.append(h("div", { class: "row" }, star, add));
    if (chips.length) box.append(h("div", { class: "row" }, chips));
  };
  draw();
  return box;
}

// A dialog to pick an album (or make one) and add the items to it. Resolves to {id, name} or null.
async function pickAlbum(ids) {
  let list = [];
  try { list = (await api("GET", "/albums")).albums; } catch (e) { toast(e.message); return null; }
  return new Promise((resolve) => {
    const back = $("#dialog");
    const done = (value) => { back.hidden = true; back.innerHTML = ""; document.removeEventListener("keydown", onKey, true); resolve(value); };
    const onKey = (e) => { if (e.key === "Escape") { e.stopPropagation(); done(null); } };
    const addTo = async (body) => {
      try {
        let id = body.id, name = body.name;
        if (id) await api("POST", `/albums/${id}`, { add: ids });
        else id = (await api("POST", "/albums", { name, ids })).id;
        toast(`${plural(ids.length, "item")} added to “${nm(name)}”.`);
        done({ id, name });
      } catch (e) { toast(e.message); }
    };
    const field = h("input", { type: "text", placeholder: "New album name", "aria-label": "New album name", maxlength: 80 });
    const create = () => { const name = field.value.trim(); if (name) addTo({ name }); };
    field.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); create(); } });
    back.innerHTML = "";
    back.append(h("div", { class: "dialog", role: "dialog", "aria-modal": "true", "aria-label": "Add to album" },
      h("h2", {}, ids.length > 1 ? `Add ${fmtNum(ids.length)} items to an album` : "Add to album"),
      list.length ? h("div", { class: "album-pick" }, list.map((a) => h("button", { type: "button", class: "folder-row", onclick: () => addTo(a) },
        a.cover ? h("img", { src: thumbUrl(a.cover), alt: "" }) : icon("album"), h("span", {}, nm(a.name)), h("span", { class: "sub" }, fmtNum(a.count))))) : null,
      h("div", { class: "inline-form" }, field, h("button", { type: "button", class: "btn primary", onclick: create }, "Create")),
      h("div", { class: "actions" }, h("button", { type: "button", class: "btn", onclick: () => done(null) }, "Cancel"))));
    back.hidden = false;
    document.addEventListener("keydown", onKey, true);
    (list.length ? back.querySelector(".folder-row") : field).focus();
  });
}

// ---------------------------------------------------------------------------
// Choosing several items in the library
// ---------------------------------------------------------------------------
S.selecting = false;
S.selected = new Set();
let lastPicked = -1;

function renderViewActions() {
  const box = $("#view-actions");
  if (!box) return;
  box.innerHTML = "";
  if (!S.total || S.view !== "library") return;
  if (!S.selecting) {
    box.append(
      h("button", { type: "button", class: "btn small", onclick: startSelecting, title: "Pick photos and videos to add to an album, give a star or copy" }, icon("check"), "Select"),
      h("button", { type: "button", class: "btn small", onclick: () => copyOut(null), title: "Copy everything shown here into a folder" },
        icon(isServer() ? "download" : "copy"), isServer() ? `Download all ${fmtNum(S.total)}` : `Copy all ${fmtNum(S.total)}…`));
  }
  markSelected();
}

function startSelecting() {
  S.selecting = true;
  S.selected.clear();
  lastPicked = -1;
  document.body.classList.add("selecting");
  renderViewActions();
  renderSelectBar();
}

function stopSelecting() {
  S.selecting = false;
  S.selected.clear();
  document.body.classList.remove("selecting");
  $("#select-bar")?.remove();
  renderViewActions();
}

function toggleSelected(tile, range) {
  const i = +tile.dataset.i;
  const it = S.items[i];
  if (!it) return;
  const on = !S.selected.has(it.id);
  if (range && lastPicked >= 0) {
    const [a, b] = [Math.min(lastPicked, i), Math.max(lastPicked, i)];
    for (let k = a; k <= b; k++) if (S.items[k]) S.selected.add(S.items[k].id);
  } else if (on) S.selected.add(it.id);
  else S.selected.delete(it.id);
  lastPicked = i;
  markSelected();
  renderSelectBar();
}

function markSelected() {
  grid.querySelectorAll(".tile").forEach((t) => {
    const it = S.items[+t.dataset.i];
    const on = !!(S.selecting && it && S.selected.has(it.id));
    t.classList.toggle("selected", on);
    if (S.selecting) t.setAttribute("aria-pressed", String(on)); else t.removeAttribute("aria-pressed");
  });
}

function renderSelectBar() {
  let bar = $("#select-bar");
  if (!S.selecting) { bar?.remove(); return; }
  if (!bar) { bar = h("div", { class: "select-bar", id: "select-bar", role: "toolbar", "aria-label": "Selected items" }); document.body.append(bar); }
  const ids = [...S.selected];
  const none = !ids.length;
  const inAlbum = S.scope && S.scope.kind === "album";
  bar.innerHTML = "";
  bar.append(...[
    h("strong", {}, none ? "Click photos and videos to pick them (Shift-click for a row)" : `${plural(ids.length, "item")} picked`),
    h("button", { type: "button", class: "btn small", onclick: () => { S.items.forEach((it) => S.selected.add(it.id)); markSelected(); renderSelectBar(); } }, `All ${fmtNum(S.items.length)} shown`),
    h("span", { class: "grow" }),
    h("button", { type: "button", class: "btn small", disabled: none || null, onclick: () => favorite(ids, true) }, icon("star"), "Favourite"),
    h("button", { type: "button", class: "btn small", disabled: none || null, onclick: async () => { if (await pickAlbum(ids)) stopSelecting(); } }, icon("album"), "Add to album…"),
    inAlbum ? h("button", { type: "button", class: "btn small", disabled: none || null, onclick: () => removeFromAlbum(ids) }, "Remove from album") : null,
    h("button", { type: "button", class: "btn small", disabled: none || null, onclick: () => copyOut(ids) }, icon(isServer() ? "download" : "copy"), isServer() ? "Download" : "Copy to folder…"),
    h("button", { type: "button", class: "btn small", disabled: none || null, onclick: async () => {
      if (await pickKind(ids, true)) { stopSelecting(); loadMore(true); }
    } }, "Kind…"),
    S.state?.can_trash ? h("button", { type: "button", class: "btn small", disabled: none || null, onclick: async () => {
      if (await moveToBin({ ids, what: plural(ids.length, "item") })) { stopSelecting(); loadMore(true); }
    } }, icon("bin"), "Recycle Bin…") : null,
    h("button", { type: "button", class: "btn small primary", onclick: stopSelecting }, "Done")].filter(Boolean));
}

// Set what something is by hand: camera, screenshot, screen recording, from the internet, none of
// these, or back to ImageSorter's own judgement. Resolves true when something was changed.
function pickKind(ids, byHand) {
  return new Promise((resolve) => {
    const back = $("#dialog");
    const done = (v) => { back.hidden = true; back.innerHTML = ""; document.removeEventListener("keydown", onKey, true); resolve(v); };
    const onKey = (e) => { if (e.key === "Escape") { e.stopPropagation(); done(false); } };
    const set = async (origin) => {
      try {
        await api("POST", "/kind", { ids, origin });
        toast(origin === "auto" ? "ImageSorter decides again." : `${plural(ids.length, "item")} changed.`);
        pollSoon();
        done(true);
      } catch (e) { toast(e.message); }
    };
    const options = [["camera", "Camera photo or video", "Taken with a camera or phone camera"],
      ["screenshot", "Screenshot", "A picture of a screen, taken on the device"],
      ["screen_recording", "Screen recording", "A video of a screen"],
      ["download", "From the internet", "Downloaded, saved or forwarded: memes, graphics, pictures from websites"],
      ["none", "None of these", "For example a scan"]];
    back.innerHTML = "";
    back.append(h("div", { class: "dialog kind-pick", role: "dialog", "aria-modal": "true", "aria-label": "What is it?" },
      h("h2", {}, ids.length > 1 ? `What are these ${fmtNum(ids.length)} items?` : "What is it?"),
      h("p", { class: "sub" }, "What you set here wins over what ImageSorter works out. Screenshots and pictures from the internet give no place to the photos around them."),
      h("div", { class: "album-pick" }, options.map(([key, label, sub]) => h("button", { type: "button", class: "folder-row", onclick: () => set(key) },
        h("span", {}, label), h("span", { class: "sub" }, sub)))),
      h("div", { class: "actions" },
        byHand ? h("button", { type: "button", class: "btn", onclick: () => set("auto") }, "Let ImageSorter decide") : null,
        h("button", { type: "button", class: "btn", onclick: () => done(false) }, "Cancel"))));
    back.hidden = false;
    document.addEventListener("keydown", onKey, true);
    back.querySelector(".folder-row").focus();
  });
}

async function favorite(ids, on) {
  try {
    await api("POST", "/favorite", { ids, on });
    toast(`${plural(ids.length, "item")} added to Favourites.`);
    stopSelecting();
  } catch (e) { toast(e.message); }
}

async function removeFromAlbum(ids) {
  try {
    await api("POST", `/albums/${S.scope.id}`, { remove: ids });
    toast(`${plural(ids.length, "item")} removed from the album. They stay in your library.`);
    stopSelecting();
    loadMore(true);
  } catch (e) { toast(e.message); }
}

// Move to the Recycle Bin: whole items ({ ids }) or single copies ({ files: [{ id, path }] }).
// Never deletes for good; the index takes the files back if they are restored.
async function moveToBin({ ids = null, files = null, what }) {
  const ok = await dialog({
    title: `Move ${what} to the Recycle Bin?`,
    message: "They can be restored from the Windows Recycle Bin, like files deleted in Explorer, and then come back into ImageSorter. "
      + "USB sticks and memory cards have no Recycle Bin: files there go to a folder named “bin” on that drive (Clean up → Bin on drives). "
      + "Files on network drives are kept.",
    okLabel: "Move to Recycle Bin", danger: true,
  });
  if (!ok) return false;
  let r;
  try { r = await api("POST", "/trash", files ? { files } : { ids }); } catch (e) { toast(e.message, 6000); return false; }
  toastPutAway(r);
  pollSoon();
  return r.moved > 0;
}

function toastPutAway(r) {
  const bin = r.to_drive_bin || 0;
  const parts = [];
  if (r.moved - bin) parts.push(`${plural(r.moved - bin, "file")} moved to the Recycle Bin.`);
  if (bin) parts.push(`${plural(bin, "file")} moved to the bin folder on the USB stick or memory card.`);
  if (r.failed.length) parts.push(`${plural(r.failed.length, "file")} kept: ${[...new Set(r.failed.map((f) => f.reason))].join(" ")}`);
  toast(parts.join(" ") || "Nothing to put away.", r.failed.length ? 9000 : 5000);
}

document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && S.selecting && S.viewer < 0 && $("#dialog").hidden) stopSelecting();
});

// ---------------------------------------------------------------------------
// Copy out
// ---------------------------------------------------------------------------
const LAYOUTS = [
  ["date", "By date", "2024 / 2024-08-14 / IMG_1234.jpg"],
  ["place", "By place", "Spain / Palma / IMG_1234.jpg"],
  ["flat", "All in one folder", "IMG_1234.jpg"],
];

// ids: the picked items, or null for everything the library shows now (its search and filters).
async function copyOut(ids) {
  const query = {};
  for (const [k, v] of Object.entries(S.filters)) if (v) query[k] = v;
  const count = ids ? ids.length : S.total;
  const scopeName = plainText(S.scope?.name) || S.filters.q || "ImageSorter";
  const body = ids ? { ids } : { query };
  const layout = await new Promise((resolve) => {
    const back = $("#dialog");
    let pick = "date";
    const done = (value) => { back.hidden = true; back.innerHTML = ""; document.removeEventListener("keydown", onKey, true); resolve(value); };
    const onKey = (e) => { if (e.key === "Escape") { e.stopPropagation(); done(null); } };
    const options = LAYOUTS.map(([key, title, example]) => {
      const input = h("input", { type: "radio", name: "layout", value: key, ...(key === pick ? { checked: true } : {}) });
      input.addEventListener("change", () => { pick = key; });
      return h("label", { class: "radio-row" }, input, h("span", {}, h("strong", {}, title), h("span", { class: "mono sub" }, example)));
    });
    back.innerHTML = "";
    back.append(h("div", { class: "dialog", role: "dialog", "aria-modal": "true", "aria-label": "Copy" },
      h("h2", {}, isServer() ? `Download ${plural(count, "item")} as a zip` : `Copy ${plural(count, "item")} into a folder`),
      h("p", {}, isServer() ? "The original files, sorted into folders inside the zip. Files on drives that are not connected are left out."
        : "The original files are copied, sorted into folders. Your library does not change. Files already there are skipped, and files on drives that are not connected are left out."),
      h("div", { class: "radio-list", role: "radiogroup", "aria-label": "How to sort" }, options),
      h("div", { class: "actions" },
        h("button", { type: "button", class: "btn", onclick: () => done(null) }, "Cancel"),
        h("button", { type: "button", class: "btn primary", onclick: () => done(pick) }, isServer() ? "Download" : "Choose folder…"))));
    back.hidden = false;
    document.addEventListener("keydown", onKey, true);
    back.querySelector(".btn.primary").focus();
  });
  if (!layout) return;
  if (isServer()) {
    try {
      const r = await api("POST", "/copyout", { ...body, layout, name: scopeName });
      const a = h("a", { href: r.zip, download: "" });
      document.body.append(a);
      a.click();
      a.remove();
      toast(`Downloading ${plural(r.count, "file")}…`);
      if (S.selecting) stopSelecting();
    } catch (e) { toast(e.message, 6000); }
    return;
  }
  let folder = null;
  if (hasNative()) folder = await window.pywebview.api.pick_folder();
  else folder = await dialog({ title: "Copy to which folder?", message: "Type or paste the folder path, for example E:\\Copies\\Summer.", okLabel: "Copy", input: { placeholder: "E:\\Copies" } });
  if (!folder) return;
  try {
    await api("POST", "/copyout", { ...body, layout, folder });
    toast("Copying… you can keep using ImageSorter.");
    if (S.selecting) stopSelecting();
    pollSoon();
  } catch (e) { toast(e.message, 6000); }
}

// The copy's progress, and what it did, above the library.
function copyBanner(st, box) {
  const c = st.copy || {};
  if (c.phase === "copying") {
    const pct = c.total ? Math.round((100 * c.done) / c.total) : 0;
    box.append(h("div", { class: "banner info" },
      h("span", { class: "grow" }, h("strong", {}, "Copying… "), `${fmtNum(c.done)} of ${fmtNum(c.total)} to `, h("span", { class: "mono" }, c.target),
        h("div", { class: "bar", role: "progressbar", "aria-label": "Copying", "aria-valuenow": pct, "aria-valuemin": 0, "aria-valuemax": 100 }, h("span", { style: `width:${pct}%` }))),
      h("button", { type: "button", class: "btn small", onclick: () => api("POST", "/copyout/cancel").then(pollSoon, (e) => toast(e.message, 6000)) }, "Stop")));
  } else if (["done", "stopped", "failed"].includes(c.phase) && sessionStorage.getItem("copySeen") !== `${c.target}|${c.done}|${c.phase}`) {
    const notes = [
      c.copied ? `${plural(c.copied, "file")} copied` : "Nothing new to copy",
      c.already ? `${fmtNum(c.already)} were there already` : "",
      c.skipped_offline ? `${fmtNum(c.skipped_offline)} left out (drive not connected)` : "",
      c.failed ? `${fmtNum(c.failed)} could not be copied` : "",
    ].filter(Boolean).join(" · ");
    box.append(h("div", { class: "banner info" },
      h("span", { class: "grow" }, h("strong", {}, c.phase === "failed" ? "Copying stopped. " : c.phase === "stopped" ? "Copying stopped. " : "Copied. "),
        c.error || notes, " ", h("span", { class: "mono" }, c.target)),
      c.phase !== "failed" ? h("button", { type: "button", class: "btn small", onclick: () => api("POST", "/copyout/open").catch((e) => toast(e.message)) }, icon("folder"), "Open folder") : null,
      h("button", { type: "button", class: "btn small", onclick: () => { sessionStorage.setItem("copySeen", `${c.target}|${c.done}|${c.phase}`); renderBanner(st); } }, "Close")));
  }
}
