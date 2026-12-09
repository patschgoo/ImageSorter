"use strict";
// Help on the phone page: the "?" at the top opens a short help, one topic per part of the page,
// with a button that goes there. Loaded after m.js (uses its h(), $(), show() and ev).

const M_HELP = [
  ["around", "Getting around", [
    "The bar at the bottom has Library, People, Places, Travel and Albums. Search is at the top: describe what you are looking for, like “dog in the snow” or “Anna beach”.",
    "Tap a photo to see it large and swipe to the next. The buttons under it share, download, star or add it to an album.",
  ], { view: "library", part: null, label: "Open Library" }],
  ["events", "Events and best shots", [
    "Albums → Events: your photos sorted by themselves into trips, days out and celebrations, each with its best shots first.",
    "A burst shows as one photo with its count. Tap it to see them all.",
  ], { view: "albums", part: "events", label: "Open Albums" }],
  ["globe", "Globe and Travel", [
    "Places opens on a globe: turn it, zoom in and tap a point to see what was taken there. Travel lists your trips by year, day by day.",
  ], { view: "places", part: null, label: "Open Places" }],
  ["upload", "Upload from this phone", [
    "The arrow at the top sends photos and videos from this phone to the PC, once the PC allows it (Settings → Phone on the PC). Photos the library already has are not sent again.",
  ], null],
  ["stars", "Stars and albums", [
    "Star a photo or add it to an album under the photo, when the PC lets this phone change things.",
  ], null],
  ["moments", "Mark for editing", [
    "On a video, Mark for editing keeps a moment for the clip bin on the PC, where it becomes an MP4 of its own or part of one video.",
  ], null],
  ["folders", "Sorted folders", [
    "Albums → Folders shows how the PC sorted its folders, every file and where it went, with undo when the PC allows changes from the phone.",
  ], { view: "albums", part: "folders", label: "Open Albums" }],
  ["app", "The Android app", [
    "With the ImageSorter app for Android, new photos go to the PC by themselves. The app can also sort this phone’s photos without a PC and wake the PC at home. The PC shows a QR code for it in Settings → Phone.",
  ], null],
];
let mHelpOpen = 0;

function mHelpGo(go) {
  mHelpClose();
  if (go.part) { ev.part = go.part; ev.page = "list"; }
  show(go.view);
}

function mHelpClose() {
  $("help").hidden = true;
  document.body.classList.remove("sheet-open");
  $("help-btn").focus();
}

function mHelpRender(filter = "") {
  const sheet = $("help-sheet");
  const words = filter.toLowerCase().split(/\s+/).filter(Boolean);
  const close = h("button", { type: "button", class: "icon-btn", "aria-label": "Close", onclick: mHelpClose },
    h("span", { "aria-hidden": "true" }, "×"));
  const box = h("input", { type: "search", class: "field help-find", placeholder: "Find a topic", "aria-label": "Find a topic", value: filter });
  box.addEventListener("input", () => { mHelpRender(box.value); const b = $("help-sheet").querySelector(".help-find"); b.focus(); b.setSelectionRange(b.value.length, b.value.length); });
  const list = h("div", { class: "help-topics" });
  M_HELP.forEach(([id, title, paras, go], i) => {
    const text = (tr(title) + " " + paras.map(tr).join(" ")).toLowerCase();
    if (words.some((w) => !text.includes(w))) return;
    const open = words.length > 0 || i === mHelpOpen;
    const head = h("button", { type: "button", class: "row help-topic", "aria-expanded": String(open),
      onclick: () => { mHelpOpen = open ? -1 : i; mHelpRender(filter); } },
      h("span", { class: "grow" }, title), h("span", { class: "help-arrow", "aria-hidden": "true" }, open ? "−" : "+"));
    list.append(head);
    if (open) list.append(h("div", { class: "help-body" }, paras.map((p) => h("p", {}, p)),
      go ? h("button", { type: "button", class: "btn primary", onclick: () => mHelpGo(go) }, go.label) : null));
  });
  if (!list.children.length) list.append(h("p", { class: "sub" }, "No topic found"));
  sheet.replaceChildren(h("div", { class: "sheet-head" }, h("strong", {}, "Help"), close), box, list,
    h("p", { class: "sub made-by" }, nm("Made by patschgo")));
}

$("help-btn").addEventListener("click", () => {
  mHelpRender();
  $("help").hidden = false;
  document.body.classList.add("sheet-open");
  $("help-sheet").querySelector(".icon-btn").focus();
});
$("help").addEventListener("click", (e) => { if (e.target === $("help")) mHelpClose(); });
$("help").addEventListener("keydown", (e) => { if (e.key === "Escape") mHelpClose(); });
