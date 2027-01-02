"use strict";
// Clean up → Sort folders: tidy the real folders by date, event or place (sortfolders.py). A preview
// first, then the run, and a history of every run with undo and redo. Uses the helpers in app.js.

const SORT = { view: "start", data: null, preview: null, run: null, runShow: "all", runMoves: [], find: "",
  form: { root_id: null, layout: "event", mode: "move", target: "", apart: true, remove_empty: true, rename: false, keep: false },
  timer: null, seen: "" };

const SORT_LAYOUTS = [
  ["event", "By year and month, with events", "2024\\2024-08-02 Riva del Garda\\IMG_4417.jpg",
    "Recommended. Trips, days out and parties get a folder of their own, other days go by month."],
  ["month", "By year and month", "2024\\2024-08\\IMG_4417.jpg", "Simple and predictable."],
  ["place", "By country, town and year", "Italy\\Riva del Garda\\2024\\IMG_4417.jpg", "Photos without a place go to “No place”."],
];
const SORT_MODES = [
  ["move", "Move them (tidy the real folders)", "No extra space. Every move is written down first and can be undone."],
  ["copy", "Copy into a new sorted folder", "Your folders stay exactly as they are. Needs as much free space as the photos take."],
  ["link", "Sorted view with links (advanced)", "A second folder tree that points to the same files: no extra space, same drive only. Deleting a photo in one place keeps it in the other."],
];
const SORT_STATES = { done: "Done", stopped: "Stopped", undone: "Undone", running: "Running", undoing: "Undoing", redoing: "Redoing" };

function sortWords() {
  return { no_date: tr("No date"), no_place: tr("No place"), screenshots: tr("Screenshots"), chats: tr("Chats") };
}

function sortWhen(t) {
  return t ? new Date(t * 1000).toLocaleString(UI.locale, { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "";
}

async function renderSortFolders(view) {
  const box = h("div", { class: "sort" });
  view.append(box);
  try { SORT.data = await api("GET", "/sort"); } catch (e) { box.append(h("p", { class: "sub" }, e.message)); return; }
  if (S.view !== "cleanup" || cleanupKind !== "sort") return;
  const d = SORT.data;
  if (SORT.form.root_id == null || !d.roots.some((r) => r.id === SORT.form.root_id)) {
    const first = d.roots.find((r) => r.online) || d.roots[0];
    SORT.form.root_id = first ? first.id : null;
  }
  SORT.form.keep = !!(d.keep && d.keep.root_id === SORT.form.root_id);
  box.append(sortNav());
  const st = d.state || {};
  if (["sorting", "undoing", "redoing"].includes(st.phase)) { box.append(sortProgress(st)); sortPoll(); }
  else if (["done", "stopped", "undone", "failed"].includes(st.phase) && SORT.seen !== `${st.run_id}|${st.phase}`) box.append(sortResult(st));
  if (SORT.view === "preview" && SORT.preview) box.append(sortPreview());
  else if (SORT.view === "history") box.append(sortHistory());
  else if (SORT.view === "run" && SORT.run) box.append(sortRunView());
  else if (SORT.view === "safe") box.append(sortSafe());
  else box.append(sortStart());
}

function sortRefresh() {
  if (S.view === "cleanup" && cleanupKind === "sort") renderCleanup();
}

function sortPoll() {
  clearTimeout(SORT.timer);
  SORT.timer = setTimeout(async () => {
    let st;
    try { st = (await api("GET", "/sort")).state; } catch { return; }
    if (["sorting", "undoing", "redoing"].includes(st.phase)) {
      const bar = document.querySelector(".sort-progress");
      if (bar) bar.replaceWith(sortProgress(st));
      sortPoll();
    } else {
      if (SORT.view === "run" && SORT.run) await sortOpenRun(SORT.run.run.id, false);
      sortRefresh();
    }
  }, 700);
}

function sortNav() {
  const tab = (key, label) => h("button", { type: "button", "aria-pressed": String(SORT.view === key || (key === "history" && SORT.view === "run") || (key === "start" && SORT.view === "preview")),
    onclick: () => { SORT.view = key; sortRefresh(); } }, label);
  return h("div", { class: "segmented sort-nav" }, tab("start", "Sort"), tab("history", `History (${fmtNum(SORT.data.runs.length)})`), tab("safe", "How it is kept safe"));
}

function sortProgress(st) {
  const pct = st.total ? Math.round((100 * st.done) / st.total) : 0;
  const what = st.phase === "undoing" ? "Putting files back…" : st.phase === "redoing" ? "Sorting again…" : "Sorting…";
  return h("div", { class: "card sort-progress" },
    h("strong", {}, what), h("span", { class: "sub" }, `${fmtNum(st.done)} of ${fmtNum(st.total)}`),
    h("div", { class: "bar", role: "progressbar", "aria-label": what, "aria-valuenow": pct, "aria-valuemin": 0, "aria-valuemax": 100 }, h("span", { style: `width:${pct}%` })),
    st.phase === "sorting" ? h("div", {}, h("button", { type: "button", class: "btn small", onclick: () => api("POST", "/sort/cancel").catch((e) => toast(e.message)) }, "Stop")) : null,
    h("p", { class: "sub" }, "You can keep using ImageSorter. If the PC turns off or the drive is unplugged, the next start finishes the bookkeeping, and the run can still be undone."));
}

function sortResult(st) {
  const run = SORT.data.runs.find((r) => r.id === st.run_id);
  const c = (run && run.counts) || {};
  const close = () => { SORT.seen = `${st.run_id}|${st.phase}`; sortRefresh(); };
  if (st.phase === "failed") {
    return h("div", { class: "card sort-result" }, h("strong", {}, "Sorting stopped"), h("p", {}, st.error || ""),
      h("div", { class: "row" }, h("button", { type: "button", class: "btn small", onclick: () => { close(); sortOpenRun(st.run_id); } }, "See what happened"),
        h("button", { type: "button", class: "btn small", onclick: close }, "Close")));
  }
  const undone = st.phase === "undone";
  const lines = undone
    ? [`${plural(c.undone || 0, "file")} are back where they were.`, st.kept ? `${fmtNum(st.kept)} were moved or changed since, so they stay where they are now.` : ""]
    : [`${plural(c.done || 0, "file")} sorted.`, c.renamed ? `${fmtNum(c.renamed)} got a “(2)” because the name was taken.` : "",
      c.full ? tr("There was no room for the other {0}. Free some space or choose another drive, then sort again: what is there already is not copied twice.").replace("{0}", fmtNum(c.skipped || 0))
        : c.skipped ? `${fmtNum(c.skipped)} left where they are.` : "", c.folders_removed ? `${fmtNum(c.folders_removed)} empty old folders removed.` : ""];
  return h("div", { class: "card sort-result" },
    h("div", { class: "row" }, c.full && !undone ? null : h("span", { class: "ok-dot" }, icon("check")), h("strong", {}, undone ? "Undone" : c.full ? "The drive is full" : st.phase === "stopped" ? "Stopped" : "Sorted")),
    h("p", {}, lines.filter(Boolean).flatMap((l, i) => (i ? [" ", l] : [l]))),
    undone ? null : h("p", { class: "sub" }, "Stars, albums, people and places are all still there."),
    h("div", { class: "row" },
      undone ? null : h("button", { type: "button", class: "btn small", onclick: () => sortChange(st.run_id, "undo") }, icon("undo"), "Undo this run"),
      h("button", { type: "button", class: "btn small", onclick: () => { close(); sortOpenRun(st.run_id); } }, "See it in the history"),
      run && !isServer() ? h("button", { type: "button", class: "btn small", onclick: () => api("POST", "/sort/open", { path: run.target || run.root }).catch((e) => toast(e.message)) }, icon("folder"), "Open the folder") : null,
      h("button", { type: "button", class: "btn small", onclick: close }, "Close")));
}

function sortStart() {
  const d = SORT.data, f = SORT.form;
  const wrap = h("div", { class: "sort-start" });
  if (!d.roots.length) {
    wrap.append(h("div", { class: "empty" }, h("h2", {}, "No library folders yet"), h("p", {}, "Add a folder first; then it can be sorted here.")));
    return wrap;
  }
  wrap.append(h("p", { class: "sort-intro" }, "So the folders make sense without ImageSorter too: in Explorer, on a NAS or on a USB drive. You see everything before it happens, and every run can be undone."));

  const radio = (name, value, on, onchange, disabled = false) => {
    const input = h("input", { type: "radio", name, value, ...(on ? { checked: true } : {}), ...(disabled ? { disabled: true } : {}) });
    input.addEventListener("change", onchange);
    return input;
  };
  wrap.append(h("h2", {}, "Which folder"), h("div", { class: "radio-list", role: "radiogroup", "aria-label": "Which folder" }, d.roots.map((r) =>
    h("label", { class: "radio-row" }, radio("sort-root", r.id, r.id === f.root_id, () => { f.root_id = r.id; f.keep = !!(d.keep && d.keep.root_id === r.id); sortRefresh(); }, !r.online),
      h("span", {}, h("strong", { class: "mono" }, nm(r.path)),
        h("span", { class: "sub" }, !r.online ? "The drive is not connected." : !r.writable ? "Read-only for ImageSorter (on a NAS: the share is mounted read-only). Copy works." : plural(r.files, "file")))))));
  const root = d.roots.find((r) => r.id === f.root_id);
  if (root && !root.writable && f.mode === "move") f.mode = "copy";
  wrap.append(h("p", { class: "sub" }, "Left alone: the phone upload folder, the bin folders, and folders where Lightroom, Capture One or Photos keep their library."));

  wrap.append(h("h2", {}, "How to sort"), h("div", { class: "radio-list", role: "radiogroup", "aria-label": "How to sort" }, SORT_LAYOUTS.map(([key, title, example, note]) =>
    h("label", { class: "radio-row" }, radio("sort-layout", key, f.layout === key, () => { f.layout = key; }),
      h("span", {}, h("strong", {}, title), h("span", { class: "mono sub" }, isServer() ? example.replaceAll("\\", "/") : example), h("span", { class: "sub" }, note))))));

  const targetRow = h("div", { class: "row sort-target", hidden: f.mode === "move" },
    (() => { const i = h("input", { type: "text", class: "field mono", placeholder: isServer() ? "/photos/sorted" : "E:\\Sorted photos", value: f.target, "aria-label": "Folder for the sorted files" });
      i.addEventListener("input", () => { f.target = i.value; }); return i; })(),
    hasNative() ? h("button", { type: "button", class: "btn small", onclick: async () => {
      const p = await window.pywebview.api.pick_folder();
      if (p) { f.target = p; sortRefresh(); }
    } }, icon("folder"), "Choose…") : null);
  wrap.append(h("h2", {}, "What to do with the files"), h("div", { class: "radio-list", role: "radiogroup", "aria-label": "What to do with the files" }, SORT_MODES.map(([key, title, note]) =>
    h("label", { class: "radio-row" }, radio("sort-mode", key, f.mode === key, () => { f.mode = key; targetRow.hidden = key === "move"; keepRow.hidden = key !== "move"; },
      key === "move" && root && !root.writable),
      h("span", {}, h("strong", {}, title), h("span", { class: "sub" }, note))))), targetRow);

  const check = (key, title, note) => {
    const i = h("input", { type: "checkbox", ...(f[key] ? { checked: true } : {}) });
    i.addEventListener("change", () => { f[key] = i.checked; });
    return h("label", { class: "radio-row" }, i, h("span", {}, h("strong", {}, title), h("span", { class: "sub" }, note)));
  };
  const keepRow = check("keep", "Keep it sorted", "New photos are sorted the same way as they arrive, each time as a run of its own in the history.");
  keepRow.hidden = f.mode !== "move";
  wrap.append(h("h2", {}, "Options"), h("div", { class: "radio-list" },
    check("apart", "Keep screenshots and chat pictures apart", "Into “Screenshots” and “Chats” in each year."),
    check("remove_empty", "Remove old folders left empty", "Only truly empty ones. Undo brings them back."),
    check("rename", "Also rename files to date and time", "2024-08-03 14.22.10.jpg. Files that belong together keep matching names."),
    keepRow));
  if (d.keep && d.keep.root_id) {
    wrap.append(h("p", { class: "sub" }, "Keep it sorted is on. ",
      h("button", { type: "button", class: "link", onclick: async () => { await api("POST", "/sort/keep", {}).catch((e) => toast(e.message)); sortRefresh(); } }, "Turn it off")));
  }
  wrap.append(h("div", { class: "sort-go" },
    h("button", { type: "button", class: "btn primary", disabled: !root || !root.online, onclick: sortMakePreview }, "Show me what would change"),
    h("span", { class: "sub" }, "Nothing is moved yet.")));
  return wrap;
}

async function sortMakePreview() {
  const f = SORT.form;
  try {
    SORT.preview = await api("POST", "/sort/preview", { root_id: f.root_id, layout: f.layout, mode: f.mode, target: f.target,
      apart: f.apart, remove_empty: f.remove_empty, rename: f.rename, words: sortWords() });
  } catch (e) { toast(e.message, 7000); return; }
  SORT.view = "preview";
  sortRefresh();
}

function sortTree(title, rows, accent) {
  return h("div", { class: `card sort-tree ${accent ? "after" : ""}` }, h("h3", {}, title),
    rows.length ? rows.map((r) => h("div", { class: "tree-row", style: `padding-left:${r.level * 18}px` },
      icon("folder"), h("span", { class: "grow" }, r.name ? nm(r.name) : tr("(the folder itself)")), h("span", { class: "n" }, fmtNum(r.count))))
      : h("p", { class: "sub" }, "Nothing."));
}

// A path inside the library folder (or the target) without that folder in front: shorter on a phone.
function sortShort(path, p) {
  for (const base of [p.target, p.root]) {
    if (base && path.toLowerCase().startsWith(base.toLowerCase()) && path.length > base.length) {
      return "…" + path.slice(base.replace(/[\\/]$/, "").length);
    }
  }
  return path;
}

function sortPreview() {
  const p = SORT.preview, c = p.counts, f = SORT.form;
  const wrap = h("div", { class: "sort-preview" });
  wrap.append(h("p", { class: "sort-intro" }, "A dry run: this is exactly what would happen. Nothing has been touched."));
  const stat = (n, label, strong) => h("div", { class: `card stat ${strong ? "strong" : ""}` }, h("strong", {}, fmtNum(n)), h("span", {}, label));
  wrap.append(h("div", { class: "sort-stats" },
    stat(c.move, f.mode === "copy" ? "will be copied" : f.mode === "link" ? "will be linked" : "will be moved", true),
    f.mode === "move" ? stat(c.in_place, "already in the right place") : null,
    stat(c.renamed, "name taken, get “(2)”"),
    stat(c.sidecars, "sidecars go with their photo"),
    stat(c.same, f.mode === "move" ? "exact copies: stay, see Clean up" : "already there"),
    stat(c.skipped + c.left_alone, "left where they are")));
  wrap.append(h("div", { class: "sort-trees" }, sortTree("Now", p.before, false), sortTree(f.mode === "move" ? "After sorting" : "The new folder", p.after, true)));
  if (p.examples.length) {
    wrap.append(h("h2", {}, "Examples"), h("div", { class: "sort-moves" }, p.examples.map((m) => h("div", { class: "card move" },
      h("span", { class: "mono from" }, nm(sortShort(m.src, p))), h("span", { class: "mono to" }, "→ ", nm(sortShort(m.dst, p))),
      m.with.length ? h("span", { class: "sub" }, `${tr("Goes along:")} `, nm(m.with.join(", "))) : null))));
  }
  if (p.skipped.length || p.left_alone.length) {
    wrap.append(h("details", { class: "sort-skipped" }, h("summary", {}, "What is left where it is, and why"),
      p.left_alone.map((l) => h("p", {}, `${tr(l.why)} (${fmtNum(l.count)})`)),
      p.skipped.map((s) => h("p", {}, h("span", { class: "mono" }, nm(s.src)), " · ", tr(s.note)))));
  }
  wrap.append(h("p", { class: "sub" }, f.mode === "move"
    ? "On the same drive files are only renamed: their contents are never read or written again. Nothing is deleted or overwritten."
    : f.mode === "copy" ? "Each copy is compared byte for byte with the original. Your folders do not change." : "Links take no space. Your folders do not change."));
  if (p.free != null && c.bytes > p.free) {
    wrap.append(h("p", { class: "card warn" }, tr("Not enough space: the copies need {0}, the drive has {1} free. Free some space or choose another drive.")
      .replace("{0}", fmtSize(c.bytes)).replace("{1}", fmtSize(p.free))));
  }
  wrap.append(h("div", { class: "sort-go" },
    h("button", { type: "button", class: "btn primary", disabled: !c.move, onclick: async (e) => {
      e.currentTarget.disabled = true;             // writing down a big plan takes a moment
      const button = e.currentTarget;
      try { await api("POST", "/sort/run", { key: p.key, keep: f.keep && f.mode === "move" }); } catch (err) { toast(err.message, 7000); button.disabled = false; return; }
      SORT.preview = null; SORT.view = "start"; SORT.seen = "";
      sortRefresh();
    } }, f.mode === "copy" ? `Copy ${plural(c.move, "file")}` : f.mode === "link" ? `Link ${plural(c.move, "file")}` : `Sort ${plural(c.move, "file")}`),
    h("button", { type: "button", class: "btn", onclick: () => { SORT.view = "start"; sortRefresh(); } }, "Change the options")));
  return wrap;
}

function sortRunTitle(r) {
  const how = { event: "By year, month and event", month: "By year and month", place: "By country, town and year" }[r.layout] || r.layout;
  const mode = r.mode === "copy" ? " · copied" : r.mode === "link" ? " · links" : "";
  return `${tr(r.auto ? "New photos kept sorted" : how)}${tr(mode)}`;
}

function sortHistory() {
  const wrap = h("div", { class: "sort-history" });
  wrap.append(h("p", { class: "sort-intro" }, "Every run is kept, with every file it moved. Open one to undo it, do it again or see where a file went."));
  const q = h("input", { type: "search", class: "field", placeholder: "Where did a file go? Type its name", value: SORT.find, "aria-label": "Where did a file go?" });
  const results = h("div", { class: "sort-moves" });
  let t = null;
  q.addEventListener("input", () => {
    clearTimeout(t);
    t = setTimeout(async () => {
      SORT.find = q.value;
      results.innerHTML = "";
      if (q.value.trim().length < 2) return;
      const r = await api("GET", `/sort/find?q=${encodeURIComponent(q.value)}`).catch(() => ({ items: [] }));
      if (!r.items.length) results.append(h("p", { class: "sub" }, "Not found in any run."));
      for (const m of r.items) results.append(sortMoveCard(m, true));
    }, 250);
  });
  wrap.append(q, results);
  if (!SORT.data.runs.length) { wrap.append(h("p", { class: "sub" }, "Nothing sorted yet.")); return wrap; }
  wrap.append(h("div", { class: "sort-runs" }, SORT.data.runs.map((r) => {
    const c = r.counts || {};
    const what = r.state === "undone"
      ? `${tr("{0} moved, then undone {1}").replace("{0}", fmtNum(c.move)).replace("{1}", sortWhen(r.undone_at))}`
      : [`${fmtNum(c.done ?? c.move)} ${tr(r.mode === "copy" ? "copied" : r.mode === "link" ? "linked" : "moved")}`,
        c.renamed ? `${fmtNum(c.renamed)} ${tr("renamed")}` : "", c.skipped ? `${fmtNum(c.skipped)} ${tr("left out")}` : ""].filter(Boolean).join(" · ");
    return h("button", { type: "button", class: "card run", onclick: () => sortOpenRun(r.id) },
      h("span", { class: "row" }, h("strong", { class: "grow" }, `${tr("Run {0}").replace("{0}", r.id)} · `, sortRunTitle(r)),
        h("span", { class: `state ${r.auto ? "auto" : r.state}` }, r.auto && r.state === "done" ? "Auto" : SORT_STATES[r.state] || r.state)),
      h("span", {}, sortWhen(r.started_at), " · ", h("span", { class: "mono" }, nm(r.target || r.root))),
      h("span", { class: "sub" }, what));
  })));
  wrap.append(h("p", { class: "sub" }, "The history is kept next to the index (folder sort-history), as a plain list of every step."));
  return wrap;
}

async function sortOpenRun(id, render = true) {
  try { SORT.run = await api("GET", `/sort/runs/${id}?show=${SORT.runShow}`); } catch (e) { toast(e.message); return; }
  SORT.runMoves = SORT.run.moves;
  SORT.view = "run";
  if (render) sortRefresh();
}

function sortMoveCard(m, withRun, base) {
  const short = (x) => (base ? sortShort(x, base) : x);
  const tag = { done: "Moved", skipped: "Left out", undone: "Put back", planned: "Planned" }[m.state] || m.state;
  return h("div", { class: "card move" },
    h("span", { class: "row" }, h("span", { class: `state ${m.state}` }, tag), m.sidecar ? h("span", { class: "sub" }, "sidecar") : null,
      withRun ? h("span", { class: "sub" }, tr("Run {0}").replace("{0}", m.run)) : null,
      m.at ? h("span", { class: "sub" }, sortWhen(m.at)) : null),
    h("span", { class: "mono from" }, nm(short(m.src))), m.dst ? h("span", { class: "mono to" }, "→ ", nm(short(m.dst))) : null,
    m.note ? h("span", { class: "sub" }, tr(m.note.replace(/^with .*/, "Goes with its photo.").replace(/^name taken.*/, "Name taken by another file."))) : null);
}

async function sortChange(id, what) {
  if (what === "undo") {
    const ok = await dialog({ title: tr("Undo run {0}?").replace("{0}", id),
      message: "Every file goes back where it was, but only files that are still exactly where this run put them. Anything you moved or changed since stays where it is.",
      okLabel: "Undo" });
    if (!ok) return;
  }
  try { await api("POST", `/sort/runs/${id}/${what}`, {}); } catch (e) { toast(e.message, 7000); return; }
  SORT.seen = "";
  sortRefresh();
}

function sortRunView() {
  const d = SORT.run, r = d.run, c = r.counts || {};
  const wrap = h("div", { class: "sort-run" });
  wrap.append(h("button", { type: "button", class: "btn small", onclick: () => { SORT.view = "history"; sortRefresh(); } }, icon("left"), "History"));
  wrap.append(h("h2", {}, `${tr("Run {0}").replace("{0}", r.id)} · `, sortRunTitle(r)),
    h("p", {}, sortWhen(r.started_at), " · ", h("span", { class: "mono" }, nm(r.root)), r.target ? h("span", {}, " → ", h("span", { class: "mono" }, nm(r.target))) : null),
    h("p", { class: "sub" }, r.state === "undone"
      ? tr("Undone {0}: the files are back where they were. Do it again moves them again.").replace("{0}", sortWhen(r.undone_at))
      : [`${fmtNum(c.done || 0)} ${tr(r.mode === "copy" ? "copied" : r.mode === "link" ? "linked" : "moved")}`, c.renamed ? `${fmtNum(c.renamed)} ${tr("renamed")}` : "",
        c.skipped ? `${fmtNum(c.skipped)} ${tr("left out")}` : "", c.folders_removed ? `${fmtNum(c.folders_removed)} ${tr("empty folders removed")}` : ""].filter(Boolean).join(" · ")));
  const busy = ["sorting", "undoing", "redoing"].includes((SORT.data.state || {}).phase);
  wrap.append(h("div", { class: "row" },
    ["done", "stopped"].includes(r.state) ? h("button", { type: "button", class: "btn primary", disabled: busy, onclick: () => sortChange(r.id, "undo") }, icon("undo"), tr("Undo run {0}").replace("{0}", r.id)) : null,
    r.state === "undone" ? h("button", { type: "button", class: "btn primary", disabled: busy, onclick: () => sortChange(r.id, "redo") }, tr("Do run {0} again").replace("{0}", r.id)) : null,
    h("a", { class: "btn", href: withToken(`/api/sort/runs/${r.id}/csv`), download: "" }, icon("download"), "Export as CSV")));
  const filters = [["all", "All"], ["renamed", "Renamed"], ["skipped", "Left out"]];
  wrap.append(h("div", { class: "chips" }, filters.map(([key, label]) => h("button", { type: "button", class: "chip", "aria-pressed": String(SORT.runShow === key),
    onclick: async () => { SORT.runShow = key; await sortOpenRun(r.id); } }, label))));
  const list = h("div", { class: "sort-moves" }, SORT.runMoves.map((m) => sortMoveCard(m, false, { root: r.root, target: r.target })));
  wrap.append(list);
  if (SORT.runMoves.length < d.total) {
    wrap.append(h("button", { type: "button", class: "btn", onclick: async () => {
      const more = await api("GET", `/sort/runs/${r.id}?show=${SORT.runShow}&offset=${SORT.runMoves.length}`).catch((e) => { toast(e.message); return null; });
      if (!more) return;
      SORT.runMoves = [...SORT.runMoves, ...more.moves];
      sortRefresh();
    } }, `Show more (${fmtNum(d.total - SORT.runMoves.length)} left)`));
  }
  wrap.append(h("p", { class: "sub" }, "Undo puts every file back where it was, but only a file that is still where this run left it, unchanged. Anything you moved or changed since is left alone and listed."));
  return wrap;
}

function sortSafe() {
  const rules = [
    ["Look first, then act", "Every run starts as a preview. Nothing moves until you press the button."],
    ["Moved, never changed", "Files are only renamed in place on the same drive. No saving again, no converting, no new dates in the files."],
    ["Nothing is deleted or overwritten", "A name that is taken gets “(2)”. Exact copies stay where they are and show in Clean up."],
    ["Written down before it happens", "Each move goes into the history first. After a crash or an unplugged drive, the next start checks the drive and marks what was done, so it can still be undone."],
    ["Checked after each move", "Same size and time before and after. Copies are compared byte for byte before they get their name."],
    ["Your stars and albums stay", "ImageSorter knows photos by their content, not by their path, so people, places, stars, albums and events stay with them."],
    ["What belongs together stays together", "RAW + JPEG, .xmp and .aae files, Live Photo videos, and an edit with its original always go to the same folder."],
    ["Some places are left alone", "Read-only NAS shares (Copy works instead), files only in the cloud, the phone upload folder, the bin folders and folders where another program keeps its library, like a Lightroom catalog."],
    ["Undo and do again, any run", "Every run and every file is kept in the history. Undo any run, not just the last one."],
    ["Other programs", "Programs that keep their own list of your photos (Lightroom, digiKam) lose track of files that moved. Use Copy, or tell that program where the folders went."],
  ];
  return h("div", { class: "sort-safe" }, rules.map(([t, x]) => h("div", { class: "card rule" }, h("span", { class: "ok-dot" }, icon("check")), h("span", {}, h("strong", {}, t), h("span", { class: "sub" }, x)))));
}
