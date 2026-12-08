"use strict";
// Clean up: series of almost the same photo, photos and videos that look the same (a smaller copy
// from WhatsApp, saved again), edits with their originals, copies of the same file (by drive), old
// screenshots and pictures from
// the internet, and the bin folders on USB sticks and memory cards. Nothing is deleted for good
// without a warning. Uses the helpers in app.js.

const CLEANUP_KINDS = [
  ["series", "Series", "Photos the same camera took a few seconds apart that look alike: bursts, or the same scene shot several times. The sharpest, best lit one is suggested."],
  ["similar", "Look the same", "Different files of the same picture or video: sent through a messenger, made smaller or saved again. The biggest one is suggested."],
  ["edited", "Edited", "Photos and videos you edited, with the original they were made from. The library shows the edit with the original behind it, so keeping both is fine; nothing here is offered as a duplicate in the other tabs."],
  ["copies", "Copies", "The very same file in more than one place. ImageSorter shows it once; here is where each copy is. Pick a drive to tidy it, also a backup drive that is not connected now."],
  ["old", "Old screenshots and downloads", "Screenshots, screen recordings and pictures from the internet from more than a year ago. Favourites are left out."],
  ["sort", "Sort folders", "Tidy the real folders on your drive by date, event or place, with a full history and undo."],
  ["bin", "Bin on drives", "USB sticks and memory cards have no Recycle Bin, so what you put away there waits in a folder named “bin” on that drive. Put it back, or delete it for good."],
];
let cleanupKind = "series";
let cleanupGroups = [];
let cleanupDrive = "";

async function renderCleanup(more = false) {
  const view = $("#view-cleanup");
  let r;
  const kind = cleanupKind === "bin" || cleanupKind === "sort" ? "old" : cleanupKind;
  const drive = cleanupKind === "copies" && cleanupDrive ? `&drive=${cleanupDrive}` : "";
  try { r = await api("GET", `/cleanup?kind=${kind}&offset=${more ? cleanupGroups.length : 0}&limit=30${drive}`); } catch (e) { toast(e.message); return; }
  if (S.view !== "cleanup") return;
  cleanupGroups = more ? [...cleanupGroups, ...r.groups] : r.groups;
  view.innerHTML = "";
  const checking = r.hashed < r.photos;
  view.append(h("div", { class: "page-head" }, h("div", {}, h("h1", {}, "Clean up"),
    h("p", {}, "Photos you have more than once, and series of almost the same shot, with the best one marked. ",
      S.state?.can_trash ? "Nothing is deleted for good: what you do not want goes to the Recycle Bin, where you can restore it." : "Nothing is deleted or moved here: open the folder and decide yourself."),
    checking ? h("p", { class: "sub" }, `Still looking: ${fmtNum(r.hashed)} of ${fmtNum(r.photos)} photos checked so far.`) : null)));
  const tabs = CLEANUP_KINDS.filter(([key]) => key !== "bin" || r.counts.bin || cleanupKind === "bin");
  view.append(h("div", { class: "segmented cleanup-tabs", role: "tablist" }, tabs.map(([key, title]) =>
    h("button", { type: "button", role: "tab", "aria-selected": String(key === cleanupKind), "aria-pressed": String(key === cleanupKind),
      onclick: () => { cleanupKind = key; cleanupDrive = ""; renderCleanup(); } }, key === "sort" ? tr(title) : `${tr(title)} (${fmtNum(r.counts[key])})`))));
  const about = CLEANUP_KINDS.find((k) => k[0] === cleanupKind)[2];
  view.append(h("p", { class: "sub cleanup-about" }, about));
  if (cleanupKind === "old") { renderOld(view, r.groups); return; }
  if (cleanupKind === "bin") { renderDriveBin(view); return; }
  if (cleanupKind === "sort") { await renderSortFolders(view); return; }
  if (cleanupKind === "copies" && r.drives && r.drives.length > 1) view.append(copyDrives(r));
  if (!cleanupGroups.length) {
    view.append(h("div", { class: "empty" }, h("h2", {}, "Nothing found"),
      h("p", {}, checking ? "Come back when all photos are checked." : cleanupKind === "copies" ? "No file is in more than one place." : "Nothing like this in your library.")));
    return;
  }
  for (const g of cleanupGroups) view.append(cleanupKind === "copies" ? copiesCard(g) : cleanupKind === "edited" ? editedCard(g) : groupCard(g));
  const total = r.listed ?? r.counts[cleanupKind];
  if (cleanupGroups.length < total) {
    view.append(h("div", {}, h("button", { type: "button", class: "btn", onclick: () => renderCleanup(true) },
      `Show more (${fmtNum(total - cleanupGroups.length)} left)`)));
  }
}

// Copies: one chip per drive, and putting away every copy on one drive that is also elsewhere.
function copyDrives(r) {
  const box = h("div", { class: "copy-drives" });
  const chips = h("div", { class: "chips" },
    h("button", { type: "button", class: `chip ${cleanupDrive ? "" : "on"}`, "aria-pressed": String(!cleanupDrive),
      onclick: () => { cleanupDrive = ""; renderCleanup(); } }, "All drives"),
    r.drives.map((d) => h("button", { type: "button", class: `chip ${String(d.volume_id) === cleanupDrive ? "on" : ""}`,
      "aria-pressed": String(String(d.volume_id) === cleanupDrive), onclick: () => { cleanupDrive = String(d.volume_id); renderCleanup(); } },
      h("span", { class: `dot ${d.online ? "ok" : ""}` }), nm(d.drive), h("span", { class: "n" }, fmtNum(d.count)))));
  box.append(chips);
  const d = r.drives.find((x) => String(x.volume_id) === cleanupDrive);
  if (d && !d.online) {
    box.append(h("p", { class: "sub" }, `${nm(d.drive)} is not connected. Connect it to put its copies away; until then they are listed here.`));
  } else if (d && S.state?.can_trash) {
    box.append(h("div", { class: "row" }, h("button", { type: "button", class: "btn small", onclick: async () => {
      const ok = await dialog({ title: `Put away the copies on ${nm(d.drive)}?`,
        message: "Every copy on this drive that is also on another connected drive goes to the Recycle Bin (on a USB stick or memory card: to its bin folder). One copy of each photo always stays.",
        okLabel: "Put them away", danger: true });
      if (!ok) return;
      try {
        const res = await api("POST", "/cleanup/drive-copies", { volume_id: d.volume_id });
        toastPutAway(res);
      } catch (e) { toast(e.message, 6000); return; }
      pollSoon();
      renderCleanup();
    } }, icon("bin"), "Put away the copies on this drive…"),
      h("span", { class: "sub" }, "Keeps one copy of each photo on another connected drive.")));
  }
  return box;
}

// Old screenshots and pictures from the internet.
function renderOld(view, groups) {
  if (!groups.length) {
    view.append(h("div", { class: "empty" }, h("h2", {}, "Nothing found"),
      h("p", {}, "No screenshots, screen recordings or pictures from the internet older than a year.")));
    return;
  }
  for (const g of groups) {
    const before = new Date(g.before + "T00:00:00").toLocaleDateString(UI.locale, { day: "numeric", month: "long", year: "numeric" });
    view.append(h("div", { class: "card cleanup-group" },
      h("div", { class: "group-head" },
        h("div", { class: "txt" }, h("strong", {}, `${tr(g.title)}: ${fmtNum(g.count)}`),
          h("span", { class: "sub" }, `From before ${before} · ${fmtBytes(g.bytes)}`)),
        h("span", { class: "grow" }),
        h("button", { type: "button", class: "btn small", onclick: () => openScope(null, { made: g.made, from: "", to: dayBefore(g.before) }) },
          icon("grid"), "Look through them"),
        S.state?.can_trash ? h("button", { type: "button", class: "btn small", onclick: async () => {
          let ids;
          try { ids = (await api("GET", `/cleanup/old-ids?made=${g.made}`)).ids; } catch (e) { toast(e.message); return; }
          if (await moveToBin({ ids, what: `all ${fmtNum(ids.length)} ${tr(g.title).toLowerCase()}` })) renderCleanup();
        } }, icon("bin"), `All ${fmtNum(g.count)} to the Recycle Bin…`) : null),
      h("div", { class: "cleanup-row strip" }, g.items.map((it) =>
        h("button", { type: "button", class: "tile", "aria-label": tileLabel(it), onclick: () => openScope(null, { made: g.made, from: "", to: dayBefore(g.before) }) },
          it.thumb ? h("img", { src: thumbUrl(it.id), alt: "", loading: "lazy" }) : h("span", { class: "ph" }, icon("photo"))))),
      g.count > g.items.length ? h("p", { class: "sub" }, `The newest ${g.items.length} are shown. Look through them to see all, and to keep some (a star keeps one out of here).`) : null));
  }
}

function dayBefore(iso) {
  const d = new Date(iso + "T12:00:00");
  d.setDate(d.getDate() - 1);
  return d.toISOString().slice(0, 10);
}

// The bin folders on USB sticks and memory cards.
async function renderDriveBin(view) {
  let r;
  try { r = await api("GET", "/drive-bin"); } catch (e) { toast(e.message); return; }
  if (!r.items.length) {
    view.append(h("div", { class: "empty" }, h("h2", {}, "The bins are empty"),
      h("p", {}, "When you put away a photo on a USB stick or memory card, it waits here.")));
    return;
  }
  const act = async (path, ids, verb) => {
    try {
      const res = await api("POST", `/drive-bin/${path}`, { ids });
      const n = res.restored ?? res.deleted ?? 0;
      if (res.failed.length) toast(`${n ? `${plural(n, "file")} ${verb}. ` : ""}${plural(res.failed.length, "file")} not: ${[...new Set(res.failed.map((f) => f.reason))].join(" ")}`, 9000);
      else toast(`${plural(n, "file")} ${verb}.`);
    } catch (e) { toast(e.message, 6000); }
    pollSoon();
    renderCleanup();
  };
  const forGood = async (ids, what, bytes) => {
    const ok = await dialog({ title: `Delete ${what} for good?`,
      message: `${fmtBytes(bytes)} will be deleted from the drive for good. This cannot be undone: there is no Recycle Bin on USB sticks and memory cards, and ImageSorter keeps no copy.`,
      okLabel: "Delete for good", danger: true });
    if (ok) act("delete", ids, "deleted for good");
  };
  for (const d of r.drives) {
    const items = r.items.filter((x) => x.volume_id === d.volume_id);
    view.append(h("div", { class: "card cleanup-group drive-bin" },
      h("div", { class: "group-head" },
        h("div", { class: "txt" }, h("strong", {}, `${nm(d.drive)}: ${plural(d.count, "file")}`),
          h("span", { class: "sub" }, d.online ? `${fmtBytes(d.bytes)} in its bin folder` : `${fmtBytes(d.bytes)} · not connected: connect it to put back or delete`)),
        h("span", { class: "grow" }),
        d.online ? h("button", { type: "button", class: "btn small", onclick: () => act("restore", items.map((x) => x.id), "put back") }, icon("undo"), "Put all back") : null,
        d.online ? h("button", { type: "button", class: "btn small danger", onclick: () => forGood(items.map((x) => x.id), `all ${plural(items.length, "file")} on ${nm(d.drive)}`, d.bytes) }, icon("bin"), "Delete all for good…") : null),
      h("div", { class: "files" }, items.map((it) => h("div", { class: "file" },
        it.tile?.thumb ? h("img", { class: "copy-thumb", src: thumbUrl(it.tile.id), alt: "" }) : h("span", { class: "copy-thumb ph" }, icon("photo")),
        h("div", { class: "txt" }, h("span", { class: "mono" }, it.was),
          h("span", { class: "sub" }, `Put away ${new Date(it.moved_at * 1000).toLocaleDateString(UI.locale, { day: "numeric", month: "short", year: "numeric" })} · ${fmtBytes(it.size)}`)),
        it.online ? h("button", { type: "button", class: "btn small", onclick: () => act("restore", [it.id], "put back") }, icon("undo"), "Put back") : null,
        it.online ? h("button", { type: "button", class: "btn small", onclick: () => forGood([it.id], "this file", it.size) }, "Delete for good…") : null)))));
  }
}

// Edited: an edit and its original(s). Keep both (nothing to do), only the edit or only the original.
function editedCard(g) {
  const { tiles, big, pick } = compareParts(g, (it) => (g.edits.includes(it.id) ? "The edit: shown in the library" : "The original"));
  g.items.forEach((it) => {
    const t = tiles.querySelector(`[data-id="${it.id}"]`);
    if (t) t.after(h("div", { class: "role" }, g.edits.includes(it.id) ? "Edited" : "Original"));
  });
  const [first] = g.items;
  const kind = first?.kind === "video" ? "video" : "photo";
  const away = async (ids, what) => { if (await moveToBin({ ids, what })) renderCleanup(); };
  const card = h("div", { class: "card cleanup-group edited" },
    h("div", { class: "group-head" },
      h("strong", {}, `${tr(kind === "video" ? "Video" : "Photo")}${first?.taken && !undated(first) ? " · " + parseLocal(first.taken)?.toLocaleDateString(UI.locale, { day: "numeric", month: "long", year: "numeric" }) : ""}`),
      h("span", { class: "grow" }),
      S.state?.can_trash ? h("button", { type: "button", class: "btn small", onclick: () => away(g.originals, g.originals.length > 1 ? "the originals" : "the original") },
        icon("bin"), "Keep only the edit…") : null,
      S.state?.can_trash ? h("button", { type: "button", class: "btn small", onclick: () => away(g.edits, g.edits.length > 1 ? "the edits" : "the edit") },
        icon("bin"), "Keep only the original…") : null),
    h("div", { class: "cleanup-pair" }, tiles), big);
  pick(g.items[0]);
  return card;
}

function compareParts(g, title) {
  const big = h("div", { class: "compare" });
  const tiles = h("div", { class: "cleanup-row" });
  const pick = (it) => {
    tiles.querySelectorAll(".tile").forEach((t) => t.classList.toggle("current", t.dataset.id === it.id));
    big.innerHTML = "";
    const url = it.online && it.kind !== "video" ? withToken(`/preview/${it.id}`) : thumbUrl(it.id);
    big.append(h("img", { src: url, alt: "", onerror: (e) => { e.target.src = thumbUrl(it.id); } }),
      h("div", { class: "compare-info" },
        h("strong", {}, title(it)),
        h("span", {}, [it.w && it.h ? `${it.w} × ${it.h}` : "", it.kind === "video" && it.duration ? fmtDuration(it.duration) : ""].filter(Boolean).join(" · ")),
        h("div", { class: "row" },
          it.online && !isServer() ? h("button", { type: "button", class: "btn small", onclick: () => mediaAction(it.id, "reveal") }, icon("folder"), "Show in folder") : null,
          it.online && !isServer() ? h("button", { type: "button", class: "btn small", onclick: () => mediaAction(it.id, "open") }, icon("open"), "Open") : null,
          isServer() ? h("button", { type: "button", class: "btn small", onclick: () => download(it.id) }, icon("download"), "Download") : null,
          !it.online ? h("span", { class: "sub" }, "Its drive is not connected.") : null)));
  };
  for (const it of g.items) {
    tiles.append(h("div", { class: "pair-tile" }, h("button", { type: "button", class: `tile ${it.id === g.best ? "best" : ""}`, "data-id": it.id, onclick: () => pick(it), "aria-label": tileLabel(it) },
      it.thumb ? h("img", { src: thumbUrl(it.id), alt: "", loading: "lazy" }) : h("span", { class: "ph" }, icon(it.kind === "video" ? "video" : "photo")))));
  }
  return { tiles, big, pick };
}

function groupCard(g) {
  const big = h("div", { class: "compare" });
  const tiles = h("div", { class: "cleanup-row" });
  const pick = (it) => {
    tiles.querySelectorAll(".tile").forEach((t) => t.classList.toggle("current", t.dataset.id === it.id));
    big.innerHTML = "";
    const url = it.online && it.kind !== "video" ? withToken(`/preview/${it.id}`) : thumbUrl(it.id);
    big.append(h("img", { src: url, alt: "", onerror: (e) => { e.target.src = thumbUrl(it.id); } }),
      h("div", { class: "compare-info" },
        h("strong", {}, it.id === g.best ? "Suggested: keep this one" : "Another one of these"),
        h("span", {}, [it.w && it.h ? `${it.w} × ${it.h}` : "", it.taken && !undated(it) ? parseLocal(it.taken)?.toLocaleString(UI.locale, { dateStyle: "medium", timeStyle: "medium" }) : ""].filter(Boolean).join(" · ")),
        h("div", { class: "row" },
          it.online && !isServer() ? h("button", { type: "button", class: "btn small", onclick: () => mediaAction(it.id, "reveal") }, icon("folder"), "Show in folder") : null,
          it.online && !isServer() ? h("button", { type: "button", class: "btn small", onclick: () => mediaAction(it.id, "open") }, icon("open"), "Open") : null,
          isServer() ? h("button", { type: "button", class: "btn small", onclick: () => download(it.id) }, icon("download"), "Download") : null,
          !it.online ? h("span", { class: "sub" }, "Its drive is not connected.") : null)));
  };
  for (const it of g.items) {
    const t = h("button", { type: "button", class: `tile ${it.id === g.best ? "best" : ""}`, "data-id": it.id, onclick: () => pick(it), "aria-label": tileLabel(it) },
      it.thumb ? h("img", { src: thumbUrl(it.id), alt: "", loading: "lazy" }) : h("span", { class: "ph" }, icon("photo")),
      it.id === g.best ? h("span", { class: "badge" }, icon("check"), "Best") : null);
    tiles.append(t);
  }
  const card = h("div", { class: "card cleanup-group" },
    h("div", { class: "group-head" },
      h("strong", {}, `${plural(g.items.length, g.items[0]?.kind === "video" ? "video" : "photo")}${g.items[0]?.taken && !undated(g.items[0]) ? " · " + parseLocal(g.items[0].taken)?.toLocaleDateString(UI.locale, { day: "numeric", month: "long", year: "numeric" }) : ""}`),
      h("span", { class: "grow" }),
      h("button", { type: "button", class: "btn small", onclick: async () => {
        try { await api("POST", "/favorite", { ids: [g.best], on: true }); toast("The best one is in Favourites now."); } catch (e) { toast(e.message); }
      } }, icon("star"), "Favourite the best"),
      h("button", { type: "button", class: "btn small", onclick: () => pickAlbum(g.items.filter((x) => x.id !== g.best).map((x) => x.id)) },
        icon("album"), "Put the others in an album…"),
      S.state?.can_trash ? h("button", { type: "button", class: "btn small", onclick: async () => {
        const others = g.items.filter((x) => x.id !== g.best).map((x) => x.id);
        if (await moveToBin({ ids: others, what: g.items[0]?.kind === "video" ? (others.length > 1 ? "the other videos" : "the other video") : `the ${plural(others.length, "other photo")}` })) renderCleanup();
      } }, icon("bin"), "Others to the Recycle Bin…") : null),
    tiles, big);
  pick(g.items.find((x) => x.id === g.best) || g.items[0]);
  return card;
}

function copiesCard(g) {
  const it = g.items[0];
  const connected = g.files.filter((f) => f.online).length;
  return h("div", { class: "card cleanup-group copies" },
    h("div", { class: "group-head" },
      it?.thumb ? h("img", { class: "copy-thumb", src: thumbUrl(it.id), alt: "" }) : null,
      h("div", { class: "txt" }, h("strong", {}, `In ${fmtNum(g.files.length)} places`),
        h("span", { class: "sub" }, `${fmtBytes(g.spare_bytes)} could be freed by keeping one`))),
    h("div", { class: "files" }, g.files.map((f) => h("div", { class: "file" },
      h("span", { class: "mono" }, nm(f.path)),
      h("span", { class: "sub" }, f.online ? nm(f.drive) : `${nm(f.drive)} · not connected`),
      f.online && !isServer() ? h("button", { type: "button", class: "btn small", onclick: async () => {
        try { await api("POST", `/media/${it.id}/reveal`, { path: f.path }); } catch (e) { toast(e.message); }
      } }, icon("folder"), "Show in folder") : null,
      f.online && S.state?.can_trash ? h("button", { type: "button", class: "btn small", disabled: connected < 2 || null,
        title: connected < 2 ? "The last connected copy is kept." : null, onclick: async () => {
          if (await moveToBin({ files: [{ id: it.id, path: f.path }], what: "this copy" })) renderCleanup();
        } }, icon("bin"), "Recycle Bin…") : null))));
}
