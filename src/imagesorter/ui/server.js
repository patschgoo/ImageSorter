"use strict";
// ImageSorter on a NAS (server mode): picking a shared folder, and Settings → This NAS
// (who is logged in, the password, logging out). Uses the helpers in app.js only when called.

const isServer = () => !!(S.state && S.state.server);

// Click through the folders shared with ImageSorter; resolves to a path or null.
function pickServerFolder() {
  return new Promise((resolve) => {
    const back = $("#dialog");
    let current = null;
    const list = h("div", { class: "folder-browser", role: "listbox", "aria-label": "Folders" });
    const where = h("p", { class: "mono" });
    const addBtn = h("button", { type: "button", class: "btn primary", disabled: true, onclick: () => done(current) }, "Add this folder");
    const done = (value) => { back.hidden = true; back.innerHTML = ""; document.removeEventListener("keydown", onKey, true); resolve(value); };
    const onKey = (e) => { if (e.key === "Escape") { e.stopPropagation(); done(null); } };
    const open = async (path) => {
      let r;
      try { r = await api("GET", `/server/browse${path ? `?path=${encodeURIComponent(path)}` : ""}`); } catch (e) { toast(e.message); return; }
      current = r.path;
      where.textContent = r.path || tr("Folders shared with ImageSorter");
      addBtn.disabled = !r.path;
      list.innerHTML = "";
      if (r.parent || r.path) {
        list.append(h("button", { type: "button", class: "folder-row up", onclick: () => open(r.parent) }, "↑ Up"));
      }
      for (const f of r.folders) {
        list.append(h("button", { type: "button", class: "folder-row", onclick: () => open(f.path) }, icon("folder"), h("span", {}, nm(f.name))));
      }
      if (!r.folders.length) list.append(h("p", { class: "sub" }, r.path ? "No folders inside. Add this one, or go up." : "No shared folders. Mount your photo folders into the container (see the NAS guide)."));
    };
    back.innerHTML = "";
    back.append(h("div", { class: "dialog wide", role: "dialog", "aria-modal": "true", "aria-label": "Add a folder" },
      h("h2", {}, "Add a folder"),
      h("p", {}, "Open the folder with your photos and videos, then add it. Folders inside it are included."),
      where, list,
      h("div", { class: "actions" }, h("button", { type: "button", class: "btn", onclick: () => done(null) }, "Cancel"), addBtn)));
    back.hidden = false;
    document.addEventListener("keydown", onKey, true);
    open(null);
  });
}

function renderServerCard(st) {
  const card = h("div", { class: "card", id: "server-card" }, h("h2", {}, "This NAS"));
  fillServerCard(card, st);
  return card;
}

async function fillServerCard(card, st) {
  let r;
  try { r = await api("GET", "/server/logins"); } catch (e) { card.append(h("p", { class: "warn" }, e.message)); return; }
  card.innerHTML = "";
  card.append(h("h2", {}, "This NAS"));
  card.append(h("p", {}, "ImageSorter runs on your NAS and you use it in the browser. On a phone, open ",
    h("span", { class: "mono" }, `${location.origin}/m`), " for the phone page; it uses the same password."));
  card.append(h("div", { class: "setting" }, h("div", { class: "txt" }, h("strong", {}, "Shared folders"),
    h("span", {}, "Folders can be added from these: ", h("span", { class: "mono" }, st.server.folders.join(", "))))));
  card.append(h("h3", {}, "Logged in"));
  for (const l of r.logins) {
    const me = l.id === r.me;
    card.append(h("div", { class: "setting" },
      h("div", { class: "txt" }, h("strong", {}, nm(l.name) + (me ? " (this browser)" : "")),
        h("span", {}, `Logged in ${new Date(l.created_at * 1000).toLocaleDateString(UI.locale, { day: "numeric", month: "short", year: "numeric" })}` +
          (l.last_seen ? `, last used ${new Date(l.last_seen * 1000).toLocaleDateString(UI.locale, { day: "numeric", month: "short" })}` : ""))),
      h("button", { type: "button", class: "btn small", onclick: async () => {
        if (me) return logOut();
        try { await api("DELETE", `/server/logins/${l.id}`); toast("Logged out."); } catch (e) { toast(e.message); }
        fillServerCard(card, st);
      } }, me ? "Log out" : "Log it out")));
  }
  if (st.server.password_from_env) {
    card.append(h("p", { class: "sub" }, "The password is set on the NAS (IMAGESORTER_PASSWORD); change it there."));
    return;
  }
  card.append(h("div", { class: "setting" }, h("div", { class: "txt" }, h("strong", {}, "Password"),
    h("span", {}, "Change it, and log out every other browser and phone if you like.")),
    h("button", { type: "button", class: "btn small", onclick: () => changePassword(card, st) }, "Change…")));
}

async function changePassword(card, st) {
  const old = await dialog({ title: "Change the password", message: "Your current password:", okLabel: "Next", input: { placeholder: "Current password", type: "password" } });
  if (!old) return;
  const neu = await dialog({ title: "Change the password", message: "The new password (at least 8 characters):", okLabel: "Next", input: { placeholder: "New password", type: "password" } });
  if (!neu) return;
  const others = await dialog({ title: "Log out the others?", message: "Log out every other browser and phone? They then need the new password.", okLabel: "Log them out", cancelLabel: "Keep them" });
  try {
    await api("POST", "/server/password", { old, new: neu, logout_others: !!others });
    toast("Password changed.");
  } catch (e) { toast(e.message, 6000); }
  fillServerCard(card, st);
}

async function logOut() {
  try { await api("POST", "/server/logout", {}); } catch { /* going anyway */ }
  location.replace("/login");
}
