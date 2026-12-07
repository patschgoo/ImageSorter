"use strict";
// Settings → Phone: the phone page over Tailscale, pairing phones, and Syncthing folders.
// Uses the helpers in app.js (h, api, toast, dialog, plural) only when called.

let phoneTimer = null;

function renderPhoneSettings() {
  const card = h("div", { class: "card", id: "phone-card" }, h("h2", {}, "Phone"));
  fillPhoneCard(card);
  return card;
}

function phoneSteps(...steps) {
  return h("ol", { class: "steps" }, steps.map((s) => h("li", {}, ...[].concat(s))));
}

async function fillPhoneCard(card) {
  clearTimeout(phoneTimer);
  let p;
  try { p = await api("GET", "/phone"); } catch (e) { card.append(h("p", { class: "warn" }, e.message)); return; }
  card.innerHTML = "";
  card.append(h("h2", {}, "Phone"));
  card.append(h("p", {}, "Search and look through your library on your phone, at home and away. ",
    "The phone talks to this PC through Tailscale, a private network only your own devices are in; ",
    "nothing goes through ImageSorter’s or anyone else’s server, and your photos stay on this PC. ",
    p.edit ? "From the phone you can look, star photos and put them in albums; nothing can be deleted."
      : "From the phone you can only look: nothing can be changed or deleted."));

  const save = async (changes) => {
    try { await api("POST", "/phone/settings", changes); } catch (e) { toast(e.message, 6000); }
    fillPhoneCard(card);
  };
  const ts = p.tailscale;
  const sw = h("input", { type: "checkbox", role: "switch", "aria-label": "Phone page", ...(p.enabled ? { checked: true } : {}) });
  sw.addEventListener("change", () => save({ enabled: sw.checked }));
  card.append(h("div", { class: "setting" },
    h("div", { class: "txt" }, h("strong", {}, "Phone page"),
      h("span", { class: p.enabled && p.error ? "warn" : "" }, !p.enabled ? "Off: nothing can reach ImageSorter from outside this PC."
        : p.error ? p.error
        : `On at ${p.url}${p.name_url ? ` (also ${p.name_url})` : ""}: only devices in your Tailscale network can open it.`)),
    h("label", { class: "switch" }, sw, h("span", { class: "track" }))));

  if (p.enabled && !p.error) {
    const editSw = h("input", { type: "checkbox", role: "switch", "aria-label": "Stars and albums from the phone", ...(p.edit ? { checked: true } : {}) });
    editSw.addEventListener("change", () => save({ edit: editSw.checked }));
    card.append(h("div", { class: "setting" },
      h("div", { class: "txt" }, h("strong", {}, "Stars and albums from the phone"),
        h("span", {}, p.edit ? "Paired phones can star photos and add them to albums (or take them out). Renaming and deleting albums stays on this PC."
          : "Off: the phone can only look.")),
      h("label", { class: "switch" }, editSw, h("span", { class: "track" }))));
    card.append(...uploadSettings(p, save));
    const hs = p.https;
    const httpsSw = h("input", { type: "checkbox", role: "switch", "aria-label": "HTTPS for the phone page", ...(hs.on ? { checked: true } : {}) });
    httpsSw.addEventListener("change", () => save({ https: httpsSw.checked }));
    const httpsText = !hs.on ? "Off: the page uses plain HTTP inside Tailscale (still encrypted by Tailscale). Phones can add it to the home screen, but not install it as an app."
      : hs.ready ? "On: the page has a certificate from Tailscale, so phones can install it as an app (browser menu, “Install app” or “Add to Home screen”)."
      : hs.busy ? "Asking Tailscale for a certificate… (the first time can take a minute)"
      : hs.error || "Waiting for Tailscale…";
    card.append(h("div", { class: "setting" },
      h("div", { class: "txt" }, h("strong", {}, "HTTPS (install as an app)"),
        h("span", { class: hs.on && !hs.ready && hs.error ? "warn" : "" }, httpsText),
        hs.on && !hs.ready && hs.error ? h("span", {}, h("button", { type: "button", class: "btn small", onclick: () => save({ https_retry: true }) }, "Try again")) : null),
      h("label", { class: "switch" }, httpsSw, h("span", { class: "track" }))));
    if (hs.busy) phoneTimer = setTimeout(() => { if (card.isConnected) fillPhoneCard(card); }, 3000);
  }

  if (!p.enabled || p.error) {
    card.append(h("details", { class: "phone-help", ...(p.enabled && !ts.running ? { open: true } : {}) },
      h("summary", {}, "How to set up Tailscale (once, about 5 minutes)"),
      phoneSteps(
        ["On this PC, install Tailscale (the Install button below, or ", h("strong", {}, "tailscale.com/download"), ") and sign in (a Google, Microsoft or Apple account works)."],
        ["On the phone, install ", h("strong", {}, "Tailscale"), " from the Play Store or the App Store (“For the phone…” below) and sign in with the same account."],
        "Turn on “Phone page” above. If Windows asks whether ImageSorter may use the network, allow it.",
        "Tap “Pair a phone” and scan the QR code with the phone’s camera.",
      ),
      programActions("tailscale"),
      h("p", { class: "sub" }, "Tailscale is free for personal use. It only connects your own devices, encrypted, and works on Wi-Fi and mobile data.")));
  }

  if (p.url && p.android) {
    // The Android app: download by QR code, then pair it like the phone page.
    const qr = h("div", { class: "qr", role: "img", "aria-label": "QR code to download the Android app" });
    qr.innerHTML = p.android.qr;
    card.append(h("div", { class: "phone-pair phone-app" }, qr, h("div", { class: "txt" },
      h("strong", {}, "Android app"),
      h("span", {}, "Scan this with an Android phone to download the ImageSorter app. It sends new photos and videos here by themselves, also when the app is closed, at home and away (through Tailscale)."),
      h("span", { class: "sub" }, "Android asks once whether to allow installing apps from your browser. The app updates itself, like ImageSorter on this PC. Then pair it with “Pair a phone” below. iPhones keep using the phone page."))));
  }

  if (p.url) {
    // Pairing
    const pairBox = h("div", { class: "phone-pair" });
    const showCode = (r) => {
      pairBox.innerHTML = "";
      const left = h("span", { class: "sub" });
      const tick = () => {
        const s = Math.max(0, Math.round(r.expires - Date.now() / 1000));
        left.textContent = tr(s ? `The code works once, for ${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")} more.` : "The code has expired.");
        if (s && card.isConnected) phoneTimer = setTimeout(tick, 1000);
        else if (card.isConnected) fillPhoneCard(card);
      };
      const qr = h("div", { class: "qr", role: "img", "aria-label": "QR code to pair a phone" });
      qr.innerHTML = r.qr;
      pairBox.append(qr, h("div", { class: "txt" },
        h("strong", {}, "Scan this with the phone’s camera"),
        h("span", {}, p.https && p.https.ready
          ? "Tailscale must be on, on the phone. The page opens in the phone’s browser; then use the browser menu, “Install app” (Android) or Share → “Add to Home Screen” (iPhone)."
          : "Tailscale must be on, on the phone. The page opens in the phone’s browser; then use the browser menu, “Add to Home screen”, to keep it like an app."),
        h("span", {}, "Or open ", h("code", {}, p.url), " on the phone and type ", h("code", { class: "code" }, `${r.code.slice(0, 4)}-${r.code.slice(4)}`)),
        left,
        h("div", {}, h("button", { type: "button", class: "btn small", onclick: async () => {
          await api("POST", "/phone/pair/cancel", {}).catch(() => {});
          fillPhoneCard(card);
        } }, "Done"))));
      tick();
      // When the phone has paired, show it in the list.
      const before = p.devices.length;
      const watch = async () => {
        if (!card.isConnected || !pairBox.isConnected) return;
        try {
          const now = await api("GET", "/phone");
          if (now.devices.length > before) { toast(`Paired: ${nm(now.devices[now.devices.length - 1].name)}`); fillPhoneCard(card); return; }
          if (!now.pairing) return;
        } catch { return; }
        setTimeout(watch, 2000);
      };
      setTimeout(watch, 2000);
    };
    const pairBtn = h("button", { type: "button", class: "btn small primary", onclick: async () => {
      try { showCode(await api("POST", "/phone/pair", {})); } catch (e) { toast(e.message, 6000); }
    } }, p.devices.length ? "Pair another phone" : "Pair a phone");
    card.append(h("div", { class: "setting" },
      h("div", { class: "txt" }, h("strong", {}, "Paired phones"),
        h("span", {}, p.devices.length ? "These can open the phone page. Remove a phone you no longer use."
          : "None yet. Each phone is paired once, with a QR code.")),
      pairBtn));
    if (p.devices.length) {
      card.append(h("div", { class: "phone-devices" }, p.devices.map((d) => h("div", { class: "row" },
        h("div", { class: "txt" }, h("strong", {}, nm(d.name), d.app ? h("span", { class: "sub" }, ` · ${d.app}`) : null),
          h("span", { class: "sub" }, `Paired ${fmtDay(d.added)}${d.last_seen ? `, last used ${fmtAgo(d.last_seen)}` : ", not used yet"}`),
          d.app ? h("span", { class: d.backup ? "good" : "sub" }, d.backup ? `Backup on: ${d.summary || "new photos"}` : "Backup off") : null,
          d.last_upload ? h("span", { class: "sub" }, `Last photo arrived ${fmtAgo(d.last_upload)}`) : null),
        h("button", { type: "button", class: "btn small", onclick: async () => {
          const ok = await dialog({ title: `Remove ${nm(d.name)}?`, message: "This phone can no longer open the phone page until it is paired again.", okLabel: "Remove" });
          if (!ok) return;
          try { await api("DELETE", `/phone/devices/${d.id}`); toast("Removed."); } catch (e) { toast(e.message); }
          fillPhoneCard(card);
        } }, "Remove")))));
    }
    card.append(pairBox);
  }

  // Syncthing
  card.append(h("h3", {}, "New phone photos, without cables"));
  if (p.synced.length) {
    card.append(h("p", {}, `Syncthing keeps ${p.synced.length === 1 ? "this folder" : "these folders"} in step with a phone. `,
      "ImageSorter looks for new files there every 2 minutes, so new photos show up by themselves (also on the phone page)."));
    card.append(h("ul", { class: "phone-synced" }, p.synced.map((s) => h("li", {}, h("code", {}, s.path)))));
  } else {
    card.append(h("p", {}, "With Syncthing, the photos and videos you take on the phone are copied to this PC by themselves, over Wi-Fi, and ImageSorter adds them to the library."));
    card.append(h("p", { class: "sub" }, "On Android, the ImageSorter app above does this without Syncthing."));
  }
  card.append(h("details", { class: "phone-help", ...(p.synced.length ? {} : { open: false }) },
    h("summary", {}, "How to set up Syncthing"),
    phoneSteps(
      ["On this PC, install Syncthing (the Install button below, or ", h("strong", {}, "syncthing.net"), ": “Syncthing Windows Setup”) and open it."],
      ["On an Android phone, install a Syncthing app (", h("strong", {}, "Syncthing-Fork"), " from F-Droid; syncthing.net/downloads lists the current ones) and pair it with the PC (scan the PC’s device ID). iPhones have no official Syncthing app."],
      ["On the phone, share the camera folder (", h("code", {}, "DCIM/Camera"), ") with the PC. Choose “Send only”, so nothing on the phone is ever changed from the PC."],
      ["On the PC, accept it into a folder, for example ", h("code", {}, "Pictures\\Phone"), ", and add that folder in ImageSorter under Folders."],
    ),
    programActions("syncthing"),
    h("p", { class: "sub" }, "ImageSorter recognises a Syncthing folder by its .stfolder and checks it every 2 minutes. Files Syncthing is still copying are left until they are complete. Over Tailscale, Syncthing also works away from home.")));
}

// Upload from the phone: on or off, and the library folder the photos go into (its "Phone uploads" folder).
function uploadSettings(p, save) {
  const u = p.upload;
  const sw = h("input", { type: "checkbox", role: "switch", "aria-label": "Upload from the phone", ...(u.on ? { checked: true } : {}) });
  sw.addEventListener("change", () => save({ upload: sw.checked }));
  const out = [h("div", { class: "setting" },
    h("div", { class: "txt" }, h("strong", {}, "Upload from the phone"),
      h("span", { class: u.on && !u.folders.length ? "warn" : "" }, !u.on ? "Off: photos come from the phone only by cable, Syncthing or a cloud folder."
        : !u.folders.length ? "Add a folder to the library first: uploads are saved in one of its folders."
        : "On: iPhones and Android phones can send photos and videos (Upload, at the top of the phone page). They are saved as they are, HEIC and HEVC included, and nothing on this PC is changed or deleted.")),
    h("label", { class: "switch" }, sw, h("span", { class: "track" })))];
  if (u.on && u.folders.length) {
    const sel = h("select", { "aria-label": "Library folder for uploads" },
      u.folders.map((f) => h("option", { value: String(f.id), ...(f.id === u.root ? { selected: true } : {}) },
        f.online ? nm(f.path) : `${nm(f.path)} (${tr("not connected")})`)));
    sel.addEventListener("change", () => save({ upload_root: +sel.value }));
    out.push(h("div", { class: "setting" },
      h("div", { class: "txt" }, h("strong", {}, "Save uploads in"),
        h("span", {}, u.path ? ["Each phone gets its own folder in ", h("code", {}, u.path), ". Photos the library already has are not saved twice."]
          : "This folder is not connected right now, so phones cannot upload.")),
      sel));
  }
  return out;
}

// On a NAS (Settings): the phone page is /m, so only the upload part is set here.
function renderUploadCard() {
  const card = h("div", { class: "card" }, h("h2", {}, "Upload from the phone"));
  const fill = async () => {
    let p;
    try { p = await api("GET", "/phone"); } catch (e) { card.append(h("p", { class: "warn" }, e.message)); return; }
    card.innerHTML = "";
    card.append(h("h2", {}, "Upload from the phone"), ...uploadSettings(p, async (changes) => {
      try { await api("POST", "/phone/settings", changes); } catch (e) { toast(e.message, 6000); }
      fill();
    }), h("p", { class: "sub" }, "The library folders must be writable for this: in docker-compose.yml, take :ro off the folder you choose."));
  };
  fill();
  return card;
}

function fmtDay(ts) {
  return new Date(ts * 1000).toLocaleDateString(UI.locale, { day: "numeric", month: "short", year: "numeric" });
}
function fmtAgo(ts) {
  const s = Date.now() / 1000 - ts;
  if (s < 120) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} minutes ago`;
  if (s < 86400 * 2) return `${Math.round(s / 3600)} hours ago`;
  return fmtDay(ts);
}
