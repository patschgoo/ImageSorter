"use strict";
// Settings → XMP sidecars, and Settings → This PC (keep awake, pause for games, wake from the phone).
// Uses the helpers in app.js (h, api, toast, fmtNum, settingSwitch) only when called.

let xmpTimer = null;

function renderXmpCard() {
  const card = h("div", { class: "card", id: "xmp-card" }, h("h2", {}, "XMP sidecars"));
  fillXmpCard(card);
  return card;
}

const XMP_WHAT = [
  ["stars", "Stars", "A favourite gets 5 stars."],
  ["albums", "Albums", "As keywords: Albums › Holiday."],
  ["people", "People", "Named people as keywords and as face areas. People you hid are left out."],
  ["places", "Places", "Town, region and country, and the position from a GPS log."],
  ["dates", "Dates ImageSorter worked out", "From the file name, the photos around it or a camera clock fix."],
  ["descriptions", "Descriptions and their tags", "What happens in the photo or video, in the language set for descriptions."],
];

async function fillXmpCard(card) {
  clearTimeout(xmpTimer);
  let x;
  try { x = await api("GET", "/xmp"); } catch (e) { card.append(h("p", { class: "warn" }, e.message)); return; }
  if (!card.isConnected && card.parentNode) return;
  card.innerHTML = "";
  card.append(h("h2", {}, "XMP sidecars"),
    h("p", {}, "Lightroom, digiKam, darktable and most other photo programs read a small .xmp file next to a photo. "
      + "With this on, ImageSorter writes stars, albums, people and places there, so you see them in those programs too, "
      + "and they stay with the photo without ImageSorter. The photos themselves are never changed."));
  const set = async (body) => {
    try { await api("POST", "/xmp", body); } catch (e) { toast(e.message, 6000); }
    fillXmpCard(card);
  };
  const sw = h("input", { type: "checkbox", role: "switch", "aria-label": "XMP sidecars", ...(x.on ? { checked: true } : {}) });
  sw.addEventListener("change", () => set({ on: sw.checked }));
  const s = x.state || {};
  let line;
  if (s.running && s.phase === "remove") line = tr(`Taking ImageSorter’s values out… {0} of {1}`).replace("{0}", fmtNum(s.done)).replace("{1}", fmtNum(s.total));
  else if (s.running) line = tr(`Writing sidecars… {0} of {1}`).replace("{0}", fmtNum(s.done)).replace("{1}", fmtNum(s.total));
  else if (!x.on) line = tr("Off: no sidecars are written.");
  else line = tr("On: {0} sidecars hold ImageSorter’s values ({1} made by ImageSorter). New stars, albums and names follow within 5 minutes.")
    .replace("{0}", fmtNum(x.with_values)).replace("{1}", fmtNum(x.made));
  card.append(h("div", { class: "setting" },
    h("div", { class: "txt" }, h("strong", {}, "Write XMP sidecars"), h("span", {}, line),
      s.error ? h("span", { class: "warn" }, s.error) : null,
      x.read_only ? h("span", { class: "warn" }, tr("{0} could not be written: their folder is read-only (a NAS share, a CD). Make it writable, then Write now.").replace("{0}", fmtNum(x.read_only))) : null,
      x.failed > x.read_only ? h("span", { class: "warn" }, tr("{0} could not be written.").replace("{0}", fmtNum(x.failed - x.read_only))) : null),
    h("label", { class: "switch" }, sw, h("span", { class: "track" }))));
  if (x.on) {
    const what = new Set(x.what);
    const boxes = XMP_WHAT.map(([key, title, text]) => {
      const cb = h("input", { type: "checkbox", ...(what.has(key) ? { checked: true } : {}) });
      cb.addEventListener("change", () => {
        if (cb.checked) what.add(key); else what.delete(key);
        set({ what: [...what] });
      });
      return h("label", { class: "xmp-what" }, cb, h("span", { class: "txt" }, h("strong", {}, title), h("span", {}, text)));
    });
    card.append(h("div", { class: "xmp-whats" }, ...boxes));
    card.append(h("div", { class: "setting" },
      h("div", { class: "txt" }, h("strong", {}, "Names of the sidecars"),
        h("span", {}, "IMG_1234.xmp for camera RAW files (as Lightroom and Capture One expect), IMG_1234.JPG.xmp for all others (digiKam, darktable). A value you change in another program stays: ImageSorter changes only what it wrote itself.")),
      h("div", { style: "display:flex;gap:8px;flex-wrap:wrap;justify-content:flex-end" },
        h("button", { type: "button", class: "btn small", disabled: s.running ? true : null, onclick: async () => {
          try { await api("POST", "/xmp/write", {}); } catch (e) { toast(e.message, 6000); }
          fillXmpCard(card);
        } }, "Write now"))));
  }
  if (x.with_values || (s.running && s.phase === "remove")) {
    card.append(h("div", { class: "setting" },
      h("div", { class: "txt" }, h("strong", {}, "Remove ImageSorter’s values"),
        h("span", {}, "Turns this off and takes everything ImageSorter wrote out of the sidecars again. Sidecars it made that nothing else changed are deleted; what other programs wrote stays.")),
      h("button", { type: "button", class: "btn small danger", disabled: s.running ? true : null, onclick: async () => {
        const ok = await dialog({ title: "Remove ImageSorter’s values from the sidecars?", message: "Stars, albums, people and places that ImageSorter wrote are taken out again. Your photos are not touched.", okLabel: "Remove", danger: true });
        if (!ok) return;
        try { await api("POST", "/xmp/remove", {}); } catch (e) { toast(e.message, 6000); }
        fillXmpCard(card);
      } }, "Remove…")));
  }
  card.append(h("p", { class: "sub" }, "In Lightroom Classic: select the photos, then Metadata → Read Metadata from Files (Lightroom reads sidecars of RAW files only). In digiKam: Settings → Metadata → Sidecars → Read from sidecar files."));
  if (s.running) xmpTimer = setTimeout(() => { if (card.isConnected) fillXmpCard(card); }, 1500);
}

function renderPowerCard(s) {
  const card = h("div", { class: "card", id: "power-card" }, h("h2", {}, "This PC"));
  card.append(
    settingSwitch(s, "keep_awake", "Keep the PC awake while indexing",
      "While ImageSorter indexes or sorts folders, Windows does not go to sleep by itself. The screen can still turn off. On battery, a laptop sleeps as usual."),
    settingSwitch(s, "pause_for_games", "Pause for games",
      "While a game runs (full screen, or the graphics card busy with something else), smart search, speech, sounds and descriptions wait and give the graphics card’s memory back. They go on when the game is closed."));
  const wake = h("div", { class: "setting" }, h("div", { class: "txt" }, h("strong", {}, "Wake from the phone"), h("span", {}, "…")));
  card.append(wake);
  fillWake(wake);
  return card;
}

async function fillWake(row) {
  let p;
  try { p = await api("GET", "/power"); } catch { return; }
  const txt = row.querySelector(".txt");
  txt.innerHTML = "";
  txt.append(h("strong", {}, "Wake from the phone"),
    h("span", {}, "The Android app can switch this PC on when it is asleep, at home on the same Wi-Fi (Wake-on-LAN): Settings → Wake the PC in the app, and before a backup when there are new photos. Away from home this does not work: a sleeping PC is not on Tailscale."));
  const cable = p.adapters.filter((a) => !a.wifi);
  if (p.adapters.length) {
    txt.append(h("span", { class: "mono" }, p.adapters.map((a) => `${a.name}: ${a.mac} (${a.ip})`).join(" · ")));
    if (!cable.length) txt.append(h("span", { class: "warn" }, "This PC is only on Wi-Fi. Most PCs can be woken only over a network cable."));
  } else {
    txt.append(h("span", { class: "warn" }, "No network card on a home network was found."));
  }
  if (p.wake_armed) {
    txt.append(p.wake_armed.length
      ? h("span", { class: "sub" }, tr("Allowed to wake this PC: {0}").replace("{0}", p.wake_armed.join(", ")))
      : h("span", { class: "warn" }, "Windows lets no network card wake this PC yet."));
  }
  txt.append(h("details", { class: "phone-help" }, h("summary", {}, "How to allow it (once)"),
    phoneSteps(
      "In the PC’s BIOS or UEFI settings, turn on Wake on LAN (sometimes “Power On By PCI-E”).",
      "In Windows: Device Manager → Network adapters → your network card → Properties → Power Management: tick “Allow this device to wake the computer” and “Only allow a magic packet to wake the computer”.",
      "On the same card’s Advanced tab, set “Wake on Magic Packet” to Enabled, if it is there.",
      "Turning Fast Startup off (Control Panel → Power Options → Choose what the power buttons do) helps a PC that is shut down, not only asleep.")));
}
