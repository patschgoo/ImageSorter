"use strict";
// The login page of ImageSorter on a NAS (server mode). The first time, it chooses the password
// with the set-up code from the server's log. Its texts are in the language set in ImageSorter (i18n.js).
(async () => {
  const $ = (id) => document.getElementById(id);
  const next = new URLSearchParams(location.search).get("next") === "/m" ? "/m" : "/";
  let setup = false;
  try {
    setup = (await (await fetch("/api/server")).json()).setup;
  } catch { /* shown when logging in */ }
  if (setup) {
    $("intro").textContent = tr("First time: choose the password for ImageSorter. The set-up code is in the log of the ImageSorter container (in your NAS's Docker or Container app).");
    $("code-row").hidden = $("again-row").hidden = false;
    $("password").autocomplete = "new-password";
    $("password").minLength = 8;
    $("go").textContent = tr("Save the password and log in");
  }
  $("password").focus();
  $("form").addEventListener("submit", async (e) => {
    e.preventDefault();
    $("error").textContent = "";
    const body = { password: $("password").value };
    if (setup) {
      if ($("password").value !== $("again").value) { $("error").textContent = tr("The two passwords are not the same."); return; }
      body.code = $("code").value;
    }
    $("go").disabled = true;
    try {
      const r = await fetch("/api/login", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      const data = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(tr(data.error || `Could not log in (${r.status})`));
      location.replace(next);
    } catch (err) {
      $("error").textContent = err.message;
      $("go").disabled = false;
    }
  });
})();
