"use strict";
// Settings → Ask Claude: whether Claude Desktop may search the library, what it may see,
// adding ImageSorter to Claude Desktop, and the list of what was shared.
// Uses the helpers in app.js (h, api, toast, dialog, fmtNum, fmtBytes, plural) only when called.

function renderClaudeSettings() {
  const card = h("div", { class: "card", id: "claude-card" }, h("h2", {}, "Ask Claude"));
  fillClaudeCard(card);
  return card;
}

async function fillClaudeCard(card) {
  let c;
  try { c = await api("GET", "/claude"); } catch (e) { card.append(h("p", { class: "warn" }, e.message)); return; }
  card.innerHTML = "";
  card.append(h("h2", {}, "Ask Claude"));
  card.append(h("p", {}, "Let Claude Desktop search your photos and videos, so you can ask things like ",
    "“find the video where Mia blows out the candles” or “which towns did we visit in summer 2023?”. ",
    "ImageSorter answers on this PC; Claude Desktop then sends the answers to Anthropic to write its reply. ",
    "Only what you allow here is shared, and every request is listed below."));

  const save = async (changes, msg = "Saved.") => {
    try { await api("POST", "/claude/settings", changes); toast(msg); } catch (e) { toast(e.message); }
    fillClaudeCard(card);
  };
  const sw = (on, label, onChange) => {
    const input = h("input", { type: "checkbox", role: "switch", "aria-label": label, ...(on ? { checked: true } : {}) });
    input.addEventListener("change", () => onChange(input.checked));
    return h("label", { class: "switch" }, input, h("span", { class: "track" }));
  };

  card.append(h("div", { class: "setting" },
    h("div", { class: "txt" }, h("strong", {}, "Let Claude search my library"),
      h("span", {}, c.enabled
        ? `Claude gets dates, places, the names you gave people, descriptions, what is said in videos, text in pictures and file names.${c.totals.calls ? ` ${plural(c.totals.calls, "request")} so far.` : ""}`
        : "Off: Claude Desktop gets no answers from ImageSorter.")),
    sw(c.enabled, "Let Claude search my library", (on) => save({ enabled: on }, on ? "Claude can search your library." : "Claude's access is off."))));

  if (c.enabled) {
    const size = h("select", { "aria-label": "Picture size", class: "small" },
      [384, 512, 768, 1024].map((px) => h("option", { value: px, ...(px === c.picture_px ? { selected: true } : {}) }, `${px} pixels`)));
    size.addEventListener("change", () => save({ picture_px: +size.value }));
    card.append(h("div", { class: "setting" },
      h("div", { class: "txt" }, h("strong", {}, "Pictures"),
        h("span", {}, c.pictures
          ? "Claude can look at a photo, or a moment of a video, that it found: a small copy is sent, never the file."
          : "Off: Claude only gets text. Turn on so Claude can look at what it found (a small copy is sent)."),
        c.pictures ? h("span", {}, "Longest side: ", size) : null),
      sw(c.pictures, "Pictures", (on) => save({ pictures: on }))));
    if (c.pictures) {
      card.append(h("div", { class: "setting" },
        h("div", { class: "txt" }, h("strong", {}, "Blur faces of people without a name"),
          h("span", {}, c.blur
            ? (c.faces_ready ? "Only the people you named stay recognisable in pictures sent to Claude."
              : "Needs the face models: turn on People first (a 39 MB download). Until then no pictures are sent.")
            : "Off: faces are sent as they are.")),
        sw(c.blur, "Blur faces of people without a name", (on) => save({ blur: on }))));
    }
    const kept = c.frames_kept || { videos: 0, bytes: 0 };
    if (c.pictures || kept.videos) {
      const forget = kept.videos ? h("button", { type: "button", class: "btn small", onclick: async () => {
        const ok = await dialog({ title: "Delete the kept frames?", message: `${plural(kept.videos, "video")}, ${fmtBytes(kept.bytes)}. Your videos are not touched.${c.frames ? " Frames are kept again for videos on drives that are connected, unless you turn this off." : ""}`, okLabel: "Delete" });
        if (!ok) return;
        try { await api("POST", "/claude/frames/forget", {}); toast("Kept frames deleted."); } catch (e) { toast(e.message); }
        fillClaudeCard(card);
      } }, "Delete kept frames") : null;
      card.append(h("div", { class: "setting" },
        h("div", { class: "txt" }, h("strong", {}, "Keep video frames on this PC"),
          h("span", {}, c.frames
            ? "Claude can look at a video even while its USB drive is unplugged: a frame every 15 seconds (at most 24 per video) is kept next to the index."
            : "Off: while a USB drive is unplugged, Claude only gets the small preview of its videos. On keeps a frame every 15 seconds of video on this PC: about 0.2 MB per minute of video, at most about 1 MB per video."),
          kept.videos ? h("span", { class: "sub" }, `Kept now: frames of ${plural(kept.videos, "video")}, ${fmtBytes(kept.bytes)}.`) : null,
          forget ? h("div", {}, forget) : null),
        sw(c.frames, "Keep video frames on this PC", (on) => save({ frames: on }, on ? "Frames are kept for videos on connected drives." : "No more frames are kept; the ones kept stay until you delete them."))));
    }
    card.append(h("div", { class: "setting" },
      h("div", { class: "txt" }, h("strong", {}, "Folders"),
        h("span", {}, c.paths ? "Claude sees where each file is (the full path)." : "Off: Claude only sees file names, not your folders.")),
      sw(c.paths, "Folders", (on) => save({ paths: on }))));
  }
  card.append(h("p", { class: "sub" }, "Never shared: your files themselves, people you hid, faces you did not name. Claude can only read; it cannot change or delete anything."));

  if (c.server) claudeKeys(card, c);
  else claudeDesktop(card, c);

  // What was shared
  card.append(h("h3", {}, "Shared with Claude"));
  if (!c.log.length) {
    card.append(h("p", { class: "sub" }, "Nothing yet."));
    return;
  }
  const titles = Object.fromEntries(c.tools.map((t) => [t.name, t.title]));
  const rows = c.log.map((r) => h("tr", { class: r.error ? "refused" : "" },
    h("td", { class: "when" }, new Date(r.at).toLocaleString([], { dateStyle: "short", timeStyle: "short" })),
    h("td", {}, h("strong", {}, titles[r.tool] || r.tool), " ", h("span", { class: "sub" }, claudeAsked(r.request))),
    h("td", { class: "what" }, r.error ? "nothing shared" : [
      r.items ? plural(r.items, "item") : "", r.pictures ? plural(r.pictures, "picture") : "", fmtBytes(r.bytes),
    ].filter(Boolean).join(" · "))));
  card.append(h("div", { class: "claude-log" }, h("table", {}, h("tbody", {}, rows))));
  card.append(h("div", { class: "setting" },
    h("div", { class: "txt" }, h("span", {}, `${plural(c.totals.calls, "request")}: ${plural(c.totals.items, "item")} and ${plural(c.totals.pictures, "picture")} shared in all. The newest 50 are listed.`)),
    h("button", { type: "button", class: "btn small", onclick: async () => {
      try { await api("POST", "/claude/log/clear", {}); toast("Cleared."); } catch (e) { toast(e.message); }
      fillClaudeCard(card);
    } }, "Clear the list")));
}

// On a NAS: keys for Claude Desktop on the PCs (their ImageSorter bridge asks this library with one).
function claudeKeys(card, c) {
  const make = h("button", { type: "button", class: "btn small primary", onclick: async () => {
    const name = await dialog({ title: "A key for which PC?", message: "A name to tell the keys apart, such as the PC's name.", okLabel: "Make a key", input: { placeholder: "Living room PC" } });
    if (!name) return;
    let r;
    try { r = await api("POST", "/claude/keys", { name }); } catch (e) { toast(e.message); return; }
    if (!c.enabled) await api("POST", "/claude/settings", { enabled: true }).catch(() => {});
    const copy = h("button", { type: "button", class: "btn small", onclick: async () => {
      try { await navigator.clipboard.writeText(r.key); toast("Key copied."); } catch { toast("Could not copy: select the key and copy it."); }
    } }, "Copy the key");
    const back = $("#dialog");
    back.innerHTML = "";
    const done = () => { back.hidden = true; back.innerHTML = ""; fillClaudeCard(card); };
    back.append(h("div", { class: "dialog", role: "alertdialog", "aria-modal": "true", "aria-label": "The key for Claude Desktop" },
      h("h2", {}, `The key for ${nm(name)}`),
      h("p", {}, "It is shown only now. On that PC:"),
      h("ol", { class: "steps" },
        h("li", {}, "Install ImageSorter (the same version) and Claude Desktop, and open Claude Desktop once."),
        h("li", {}, "In ImageSorter there: Settings → Ask Claude → “My library is on a NAS”."),
        h("li", {}, "Type this NAS’s address, ", h("code", {}, location.origin), ", paste the key, and click Connect.")),
      h("pre", { class: "snippet" }, r.key), copy,
      h("p", { class: "sub" }, "The key only lets Claude Desktop use the search tools with the switches above: no browsing, no settings, no changes. Remove it here to stop it."),
      h("div", { class: "actions" }, h("button", { type: "button", class: "btn primary", onclick: done }, "Done"))));
    back.hidden = false;
  } }, c.keys.length ? "Make a key for another PC" : "Make a key for a PC");
  card.append(h("div", { class: "setting" },
    h("div", { class: "txt" }, h("strong", {}, "Claude Desktop on a PC"),
      h("span", {}, "Claude Desktop runs on a PC or Mac, not on the NAS. With a key, ImageSorter on that PC passes Claude’s questions to this library: Claude searches the NAS, and the switches above apply.")),
    make));
  if (c.keys.length) {
    card.append(h("div", { class: "phone-devices" }, c.keys.map((k) => h("div", { class: "row" },
      h("div", { class: "txt" }, h("strong", {}, nm(k.name)),
        h("span", { class: "sub" }, `Made ${fmtDay(k.added)}${k.last_used ? `, last used ${fmtAgo(k.last_used)}` : ", not used yet"}`)),
      h("button", { type: "button", class: "btn small", onclick: async () => {
        const ok = await dialog({ title: `Remove the key for ${nm(k.name)}?`, message: "Claude Desktop on that PC can no longer search this library.", okLabel: "Remove" });
        if (!ok) return;
        try { await api("DELETE", `/claude/keys/${k.id}`); toast("Key removed."); } catch (e) { toast(e.message); }
        fillClaudeCard(card);
      } }, "Remove")))));
  }
}

function claudeDesktop(card, c) {
  const d = c.desktop;
  const addBtn = h("button", { type: "button", class: `btn small ${d.added ? "" : "primary"}`, onclick: async () => {
    try {
      const r = await api("POST", "/claude/desktop", {});
      if (!c.enabled) await api("POST", "/claude/settings", { enabled: true });
      await dialog({ title: "Added to Claude Desktop",
        message: "Quit Claude Desktop (also from the taskbar corner) and open it again. Then ask Claude about your photos; it asks before it uses ImageSorter the first time." +
          (r.changed.length > 1 ? `\n\nChanged: ${r.changed.join(", ")}` : ""), cancelLabel: null });
    } catch (e) { toast(e.message, 8000); }
    fillClaudeCard(card);
  } }, d.added ? "Add again" : "Add to Claude Desktop");
  const removeBtn = d.added ? h("button", { type: "button", class: "btn small", onclick: async () => {
    try { await api("POST", "/claude/desktop", { remove: true }); toast("Removed from Claude Desktop. Restart it to take effect."); } catch (e) { toast(e.message); }
    fillClaudeCard(card);
  } }, "Remove") : null;
  card.append(h("div", { class: "setting" },
    h("div", { class: "txt" }, h("strong", {}, "Claude Desktop"),
      h("span", {}, d.nas ? `Claude Desktop searches the library of ImageSorter on the NAS at ${d.nas}. “Add” switches it back to the library on this PC.`
        : d.added ? "ImageSorter is in Claude Desktop’s settings. It works while ImageSorter is closed, too."
        : d.installed ? "Adds ImageSorter to Claude Desktop’s settings (a backup of them is kept)."
        : "Claude Desktop was not found on this PC. Install it from claude.ai/download, open it once, then add ImageSorter here.")),
    h("div", { class: "actions-row" }, removeBtn, addBtn)));
  const copy = h("button", { type: "button", class: "btn small", onclick: async () => {
    try { await navigator.clipboard.writeText(d.snippet); toast("Copied."); } catch { toast("Could not copy."); }
  } }, "Copy");
  const url = h("input", { type: "url", placeholder: "http://nas:47390", "aria-label": "Address of ImageSorter on the NAS", class: "mono", value: d.nas || "" });
  const key = h("input", { type: "password", placeholder: "isk_…", "aria-label": "Key from the NAS", class: "mono", autocomplete: "off" });
  const connect = h("button", { type: "button", class: "btn small primary", onclick: async () => {
    connect.disabled = true;
    try {
      await api("POST", "/claude/desktop", { nas: { url: url.value, key: key.value } });
      await dialog({ title: "Claude Desktop now searches the NAS",
        message: "Quit Claude Desktop (also from the taskbar corner) and open it again. The switches for what Claude may see are the ones in ImageSorter on the NAS.", cancelLabel: null });
      fillClaudeCard(card);
    } catch (e) { toast(e.message, 9000); connect.disabled = false; }
  } }, "Connect");
  card.append(h("details", { class: "claude-manual", ...(d.nas ? { open: true } : {}) }, h("summary", {}, "My library is on a NAS"),
    h("p", { class: "sub" }, "If ImageSorter runs on a NAS, Claude Desktop on this PC can search the library there. Make a key in ImageSorter on the NAS (Settings → Ask Claude → “Make a key for a PC”), then type the NAS’s address and the key here."),
    h("div", { class: "inline-form" }, url, key, connect)));
  card.append(h("details", { class: "claude-manual" }, h("summary", {}, "Set it up by hand, or in another app that supports MCP"),
    h("p", { class: "sub" }, "Add this to the app’s MCP settings (in Claude Desktop: Settings → Developer → Edit Config):"),
    h("pre", { class: "snippet" }, d.snippet), copy));

}

function claudeAsked(req) {
  const bits = [];
  if (req.query) bits.push(`“${nm(req.query)}”`);
  for (const k of ["person", "place", "tag", "kind", "from", "to"]) if (req[k]) bits.push(`${k}: ${nm(req[k])}`);
  if (req.id) bits.push(req.at !== undefined ? `${req.id.slice(0, 8)}… at ${req.at} s` : `${req.id.slice(0, 8)}…`);
  return bits.join(", ");
}
