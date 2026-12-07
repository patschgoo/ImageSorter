"use strict";
// Clean up: series of almost the same photo, photos that look the same (a smaller copy from
// WhatsApp, saved again) and copies of the same file, with the best one suggested.
// Nothing is deleted here: open the folder and decide. Uses the helpers in app.js.

const CLEANUP_KINDS = [
  ["series", "Series", "Photos the same camera took a few seconds apart that look alike: bursts, or the same scene shot several times. The sharpest, best lit one is suggested."],
  ["similar", "Look the same", "Different files of the same picture: sent through a messenger, made smaller or saved again. The biggest one is suggested."],
  ["copies", "Copies", "The very same file in more than one place. ImageSorter shows it once; here is where each copy is."],
];
let cleanupKind = "series";
let cleanupGroups = [];

async function renderCleanup(more = false) {
  const view = $("#view-cleanup");
  let r;
  try { r = await api("GET", `/cleanup?kind=${cleanupKind}&offset=${more ? cleanupGroups.length : 0}&limit=30`); } catch (e) { toast(e.message); return; }
  if (S.view !== "cleanup") return;
  cleanupGroups = more ? [...cleanupGroups, ...r.groups] : r.groups;
  view.innerHTML = "";
  const checking = r.hashed < r.photos;
  view.append(h("div", { class: "page-head" }, h("div", {}, h("h1", {}, "Clean up"),
    h("p", {}, "Photos you have more than once, and series of almost the same shot, with the best one marked. ",
      S.state?.can_trash ? "Nothing is deleted for good: what you do not want goes to the Recycle Bin, where you can restore it." : "Nothing is deleted or moved here: open the folder and decide yourself."),
    checking ? h("p", { class: "sub" }, `Still looking: ${fmtNum(r.hashed)} of ${fmtNum(r.photos)} photos checked so far.`) : null)));
  view.append(h("div", { class: "segmented cleanup-tabs", role: "tablist" }, CLEANUP_KINDS.map(([key, title]) =>
    h("button", { type: "button", role: "tab", "aria-selected": String(key === cleanupKind), "aria-pressed": String(key === cleanupKind),
      onclick: () => { cleanupKind = key; renderCleanup(); } }, `${title} (${fmtNum(r.counts[key])})`))));
  const about = CLEANUP_KINDS.find((k) => k[0] === cleanupKind)[2];
  view.append(h("p", { class: "sub cleanup-about" }, about));
  if (!cleanupGroups.length) {
    view.append(h("div", { class: "empty" }, h("h2", {}, "Nothing found"),
      h("p", {}, checking ? "Come back when all photos are checked." : cleanupKind === "copies" ? "No file is in more than one place." : "Nothing like this in your library.")));
    return;
  }
  for (const g of cleanupGroups) view.append(cleanupKind === "copies" ? copiesCard(g) : groupCard(g));
  if (cleanupGroups.length < r.counts[cleanupKind]) {
    view.append(h("div", {}, h("button", { type: "button", class: "btn", onclick: () => renderCleanup(true) },
      `Show more (${fmtNum(r.counts[cleanupKind] - cleanupGroups.length)} left)`)));
  }
}

function groupCard(g) {
  const big = h("div", { class: "compare" });
  const tiles = h("div", { class: "cleanup-row" });
  const pick = (it) => {
    tiles.querySelectorAll(".tile").forEach((t) => t.classList.toggle("current", t.dataset.id === it.id));
    big.innerHTML = "";
    const url = it.online ? withToken(`/preview/${it.id}`) : thumbUrl(it.id);
    big.append(h("img", { src: url, alt: "", onerror: (e) => { e.target.src = thumbUrl(it.id); } }),
      h("div", { class: "compare-info" },
        h("strong", {}, it.id === g.best ? "Suggested: keep this one" : "Another one of these"),
        h("span", {}, [it.w && it.h ? `${it.w} × ${it.h}` : "", it.taken && !undated(it) ? parseLocal(it.taken)?.toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "medium" }) : ""].filter(Boolean).join(" · ")),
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
      h("strong", {}, `${plural(g.items.length, "photo")}${g.items[0]?.taken && !undated(g.items[0]) ? " · " + parseLocal(g.items[0].taken)?.toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric" }) : ""}`),
      h("span", { class: "grow" }),
      h("button", { type: "button", class: "btn small", onclick: async () => {
        try { await api("POST", "/favorite", { ids: [g.best], on: true }); toast("The best one is in Favourites now."); } catch (e) { toast(e.message); }
      } }, icon("star"), "Favourite the best"),
      h("button", { type: "button", class: "btn small", onclick: () => pickAlbum(g.items.filter((x) => x.id !== g.best).map((x) => x.id)) },
        icon("album"), "Put the others in an album…"),
      S.state?.can_trash ? h("button", { type: "button", class: "btn small", onclick: async () => {
        const others = g.items.filter((x) => x.id !== g.best).map((x) => x.id);
        if (await moveToBin({ ids: others, what: `the ${plural(others.length, "other photo")}` })) renderCleanup();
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
      h("span", { class: "mono" }, f.path),
      h("span", { class: "sub" }, f.online ? f.drive : `${f.drive} · not connected`),
      f.online && !isServer() ? h("button", { type: "button", class: "btn small", onclick: async () => {
        try { await api("POST", `/media/${it.id}/reveal`, { path: f.path }); } catch (e) { toast(e.message); }
      } }, icon("folder"), "Show in folder") : null,
      f.online && S.state?.can_trash ? h("button", { type: "button", class: "btn small", disabled: connected < 2 || null,
        title: connected < 2 ? "The last connected copy is kept." : null, onclick: async () => {
          if (await moveToBin({ files: [{ id: it.id, path: f.path }], what: "this copy" })) renderCleanup();
        } }, icon("bin"), "Recycle Bin…") : null))));
}
