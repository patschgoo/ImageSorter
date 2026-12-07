"use strict";
// Settings: starting with Windows, updating in one click, moving the index to another
// drive and the backup file of your own work; the notes about these above the library.
// Uses the helpers in app.js (h, api, icon, S, settingSwitch, ...).

// ---------------------------------------------------------------------------
// Starting and running
// ---------------------------------------------------------------------------
function renderStartCard(s) {
  const card = h("div", { class: "card" }, h("h2", {}, "Starting and running"));
  if (s.start_with_windows_available) {
    card.append(settingSwitch(s, "start_with_windows", "Start with Windows",
      "ImageSorter starts when you sign in to Windows, without a window, as an icon in the taskbar’s notification area (the tray). " +
      "Then new files are found every hour, new phone photos arrive and the phone page works without opening ImageSorter. " +
      "Closing the window keeps it in the tray; “Quit ImageSorter” in the tray icon’s menu closes it.",
      (on) => toast(on ? "ImageSorter will start with Windows. It is in the tray now: closing the window keeps it running." : "ImageSorter will no longer start with Windows.", 6000)));
  } else {
    card.append(h("div", { class: "setting" }, h("div", { class: "txt" }, h("strong", {}, "Start with Windows"),
      h("span", {}, "Available in the ImageSorter app for Windows (the setup or the zip), not when it runs from source code."))));
  }
  return card;
}

// ---------------------------------------------------------------------------
// Updating in one click
// ---------------------------------------------------------------------------
function updateNowRow(latest, install) {
  const row = h("div", { class: "setting" });
  const draw = (inst) => {
    row.innerHTML = "";
    const busy = inst && (inst.phase === "downloading" || inst.phase === "starting");
    const pct = inst && inst.total ? Math.round((100 * inst.done) / inst.total) : 0;
    row.append(h("div", { class: "txt" }, h("strong", {}, `ImageSorter ${latest} is available`),
      h("span", {}, busy ? (inst.phase === "starting" ? "Closing ImageSorter and installing… it opens again by itself." : `Downloading the update… ${pct}%`)
        : "Update now downloads the setup from GitHub, checks it, closes ImageSorter, installs the new version and opens it again. Your index, people, albums and models are kept."),
      busy && inst.phase === "downloading" ? h("div", { class: "bar", role: "progressbar", "aria-label": "Download", "aria-valuenow": pct, "aria-valuemin": 0, "aria-valuemax": 100 }, h("span", { style: `width:${pct}%` })) : null,
      inst && inst.phase === "failed" ? h("span", { class: "warn" }, inst.error || "The update did not work.") : null),
    busy ? null : h("button", { type: "button", class: "btn primary small", onclick: updateNow }, inst && inst.phase === "failed" ? "Try again" : "Update now"));
  };
  draw(install);
  row.redraw = draw;
  return row;
}

async function updateNow() {
  try {
    await api("POST", "/update/install");
    toast("Downloading the update…");
    pollSoon();
  } catch (e) { toast(e.message, 6000); }
}

function updateBanner(st, box) {
  copyBanner(st, box);
  moveBanner(st, box);
  const u = st.update;
  if (!u || !u.latest) return;
  const inst = u.install || {};
  if (inst.phase === "downloading" || inst.phase === "starting") {
    const pct = inst.total ? Math.round((100 * inst.done) / inst.total) : 0;
    box.append(h("div", { class: "banner info" },
      h("span", { class: "grow" }, h("strong", {}, `Updating to ${u.latest}… `),
        inst.phase === "starting" ? "ImageSorter closes now and opens again in a moment." : `${pct}%`,
        inst.phase === "downloading" ? h("div", { class: "bar", role: "progressbar", "aria-label": "Download", "aria-valuenow": pct, "aria-valuemin": 0, "aria-valuemax": 100 }, h("span", { style: `width:${pct}%` })) : null)));
    return;
  }
  box.append(h("div", { class: "banner offer" },
    h("span", { class: "ico" }, icon("download")),
    h("span", { class: "grow" }, h("strong", {}, `ImageSorter ${u.latest} is available. `),
      inst.phase === "failed" ? (inst.error || "The update did not work.") + " " : "",
      u.can_install ? "It takes about a minute; your library stays as it is." : st.server ? "Update the container on the NAS (Settings → About)." : "Settings → About has the download."),
    u.can_install ? h("button", { type: "button", class: "btn primary small", onclick: updateNow }, "Update now")
      : h("button", { type: "button", class: "btn small", onclick: () => { showView("settings"); } }, "Details"),
    h("button", { type: "button", class: "btn small", onclick: async () => { try { await api("POST", "/update/dismiss", { version: u.latest }); pollSoon(); } catch (e) { toast(e.message, 6000); } } }, "Later")));
}

// ---------------------------------------------------------------------------
// Where the index is, and moving it
// ---------------------------------------------------------------------------
function renderIndexLocationCard(s, st) {
  const card = h("div", { class: "card", id: "index-location" }, h("h2", {}, "Your library index"),
    h("p", {}, "The index, previews, faces and downloaded AI models are kept here. Your original files are never changed."),
    h("span", { class: "mono" }, s.data_dir));
  if (st.server) {
    card.append(h("p", { class: "sub" }, "On the NAS this is the /data folder of the container (docker-compose.yml decides where it is)."));
    return card;
  }
  const mv = st.move || {};
  if (mv.phase === "copying" || mv.phase === "done" || mv.phase === "failed") {
    card.append(moveProgress(mv));
  } else {
    card.append(h("div", { class: "setting" },
      h("div", { class: "txt" }, h("strong", {}, "Move to another drive"),
        h("span", {}, "Moves the index to another folder or drive, for example a bigger SSD, then starts ImageSorter again from there. ",
          "Use a drive that is always connected: while it is not, ImageSorter cannot start.")),
      h("button", { type: "button", class: "btn small", onclick: moveIndex }, "Move…")));
  }
  return card;
}

function moveProgress(mv) {
  const pct = mv.total ? Math.min(100, Math.round((100 * mv.done) / mv.total)) : 0;
  if (mv.phase === "copying") {
    return h("div", { class: "setting" }, h("div", { class: "txt" }, h("strong", {}, "Moving the index…"),
      h("span", {}, `${fmtSize(mv.done)} of ${fmtSize(mv.total)} copied to `, h("span", { class: "mono" }, mv.target)),
      h("div", { class: "bar", role: "progressbar", "aria-label": "Moving", "aria-valuenow": pct, "aria-valuemin": 0, "aria-valuemax": 100 }, h("span", { style: `width:${pct}%` })),
      h("span", { class: "sub" }, "Indexing is paused meanwhile.")));
  }
  if (mv.phase === "failed") {
    return h("div", { class: "setting" }, h("div", { class: "txt" }, h("strong", {}, "The index was not moved"),
      h("span", { class: "warn" }, mv.error || "Moving did not work."), h("span", {}, "Everything stays where it was.")),
      h("button", { type: "button", class: "btn small", onclick: moveIndex }, "Try again"));
  }
  return h("div", { class: "setting" }, h("div", { class: "txt" }, h("strong", {}, "The index is copied"),
    h("span", {}, "Start ImageSorter again to use it from ", h("span", { class: "mono" }, mv.target), ". The old copy is deleted after that start.")),
    h("button", { type: "button", class: "btn primary small", onclick: restartApp }, "Restart now"));
}

async function moveIndex() {
  let folder;
  if (hasNative()) folder = await window.pywebview.api.pick_folder();
  else folder = await dialog({ title: "Move the index to which folder?", message: "Type or paste a folder or drive, for example E:\\. An ImageSorter folder is made inside it.", okLabel: "Next", input: { placeholder: "E:\\" } });
  if (!folder) return;
  const ok = await dialog({
    title: "Move the index?",
    message: `The index, previews and models are copied to ${folder.replace(/[\\/]+$/, "")}${/imagesorter$/i.test(folder) ? "" : "\\ImageSorter"}. ` +
      "Indexing pauses while this runs, then ImageSorter starts again from there. Your photos and videos are not touched.",
    okLabel: "Move",
  });
  if (!ok) return;
  try {
    await api("POST", "/index/move", { folder });
    toast("Moving the index…");
    pollSoon();
    setTimeout(() => S.view === "settings" && renderSettings(), 300);
  } catch (e) { toast(e.message, 8000); }
}

async function restartApp() {
  try {
    await api("POST", "/app/restart");
    toast("Starting again…", 10000);
    setTimeout(() => location.reload(), 8000);       // in a browser: the new ImageSorter opens a new tab anyway
  } catch (e) { toast(e.message, 6000); }
}

function moveBanner(st, box) {
  const mv = st.move || {};
  if (mv.phase !== "copying" && mv.phase !== "done") return;
  if (S.view === "settings") return;                   // the card shows it there
  const pct = mv.total ? Math.min(100, Math.round((100 * mv.done) / mv.total)) : 0;
  box.append(h("div", { class: "banner info" },
    h("span", { class: "grow" }, mv.phase === "copying" ? [h("strong", {}, "Moving the index… "), `${pct}%`,
      h("div", { class: "bar", role: "progressbar", "aria-label": "Moving", "aria-valuenow": pct, "aria-valuemin": 0, "aria-valuemax": 100 }, h("span", { style: `width:${pct}%` }))]
      : [h("strong", {}, "The index is moved. "), "Start ImageSorter again to use it from its new place."]),
    mv.phase === "done" ? h("button", { type: "button", class: "btn primary small", onclick: restartApp }, "Restart now") : null));
}

// ---------------------------------------------------------------------------
// Backup of your own work
// ---------------------------------------------------------------------------
function renderBackupCard(st) {
  const card = h("div", { class: "card", id: "backup" }, h("h2", {}, "Backup of your work"),
    h("p", {}, "Names of people (and which faces you put with whom), places you set by hand, favourites, albums and settings: ",
      "the things ImageSorter cannot find again by itself. Everything else it works out again from your files. ",
      "Keep a backup on another drive or in the cloud; it is small."));
  const info = h("div", { class: "sub" }, "…");
  card.append(info);
  api("GET", "/backup").then((b) => {
    info.textContent = tr(`Now: ${plural(b.people, "named person", "named people")}, ${plural(b.places, "place")} set by hand, ${plural(b.favorites, "favourite")}, ${plural(b.albums, "album")}.`) + " " +
      tr(b.auto_files.length ? `A copy is also saved each week next to the index (newest: ${b.auto_files[0]}).` : "A copy is also saved each week next to the index.");
  }).catch(() => { info.textContent = ""; });
  card.append(h("div", { class: "setting" },
    h("div", { class: "txt" }, h("strong", {}, "Save a backup"), h("span", {}, "One file (.json) with your work, to keep somewhere safe.")),
    h("button", { type: "button", class: "btn small", onclick: saveBackup }, isServer() || !hasNative() ? "Download" : "Save…")));
  card.append(h("div", { class: "setting" },
    h("div", { class: "txt" }, h("strong", {}, "Restore a backup"),
      h("span", {}, "Adds a backup to this library: after a new start, on a new PC, or on the NAS. Faces that are not found yet are put in place as soon as ImageSorter finds them.")),
    h("button", { type: "button", class: "btn small", onclick: restoreBackup }, "Restore…")));
  return card;
}

async function saveBackup() {
  if (hasNative() && !isServer()) {
    let name = "ImageSorter backup.json";
    try { name = (await api("GET", "/backup")).file_name; } catch { /* keep the default */ }
    const path = await window.pywebview.api.pick_save(name);
    if (!path) return;
    try {
      const r = await api("POST", "/backup/save", { path });
      toast(`Backup saved: ${r.path}`, 6000);
    } catch (e) { toast(e.message, 6000); }
    return;
  }
  const a = h("a", { href: withToken("/api/backup/file"), download: "" });
  document.body.append(a);
  a.click();
  a.remove();
}

async function restoreBackup() {
  let body = null;
  if (hasNative() && !isServer()) {
    const path = await window.pywebview.api.pick_backup();
    if (!path) return;
    body = { path };
  } else {
    const file = await new Promise((resolve) => {
      const input = h("input", { type: "file", accept: ".json,application/json", hidden: true });
      input.addEventListener("change", () => resolve(input.files[0] || null));
      document.body.append(input);
      input.click();
      setTimeout(() => input.remove(), 60000);
    });
    if (!file) return;
    try { body = JSON.parse(await file.text()); } catch { toast("This is not an ImageSorter backup file."); return; }
  }
  try {
    const r = await api("POST", "/backup/restore", body);
    toast(`Restored: ${plural(r.people, "person", "people")}, ${plural(r.places, "place")}, ${plural(r.favorites, "favourite")}, ${plural(r.albums, "album")}.` +
      (r.faces_waiting ? ` ${plural(r.faces_waiting, "face")} will be put in place once ImageSorter finds them.` : ""), 8000);
    if (S.view === "settings") renderSettings();
  } catch (e) { toast(e.message, 6000); }
}

// ---------------------------------------------------------------------------
function onExtrasState(prev, st) {
  // Settings shows the move and the update as they go.
  const moved = (x) => x?.move?.phase + ":" + Math.floor((x?.move?.done || 0) / 5e7);
  if (prev && S.view === "settings" && moved(prev) !== moved(st)) renderSettings();
  const row = document.querySelector(".update-result .setting");
  if (row && row.redraw) row.redraw(st.update?.install);
  if (prev && prev.copy?.phase === "copying" && st.copy?.phase !== "copying" && S.view === "albums") renderAlbums();
}
