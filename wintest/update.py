"""Update now, from real older versions and from today's updater code wearing an older number."""
from h import *
import photos
FROM = os.environ.get("SUITE_N", "0.16.4"); NEW = "0.17.1"; ver, _, how = FROM.partition("-")
root = Path("C:/Photos/Phone backup")
if ver == "built":      # the current source, built exactly like a release but calling itself 0.17.0.9, so the real 0.17.1 is newer for it
    src = Path.cwd() / "src/imagesorter/__init__.py"; t = src.read_text(); import re; src.write_text(re.sub(r'__version__ = ".*?"', '__version__ = "0.17.0.9"', t)); print(src.read_text()[-200:])
    subprocess.run(["pip", "install", "-q", "uv"], check=True); subprocess.run(["pwsh", "-File", "packaging/build_windows.ps1"], check=True); setup = next(Path("dist").glob("*-setup.exe")).resolve(); rc = install("built", setup)
else: rc = install(ver)
check("old version installed", rc == 0); note("installed", file_version()); EXE.exists()
photos.library(root, str(APP / "ffmpeg/ffmpeg.exe"), n_home=25, odd=False); before = tree(root)
a = App(); a.post("/api/roots", {"path": str(root)}); a.idle(); n = a.media()["total"]; ids = [i["id"] for i in a.media()["items"][:7]]; a.post("/api/favorite", {"ids": ids, "on": True}); a.post("/api/albums", {"name": "Urlaub", "ids": ids}); a.post("/api/settings", {"key": "language", "value": "en"}); a.page.reload(); a.page.wait_for_timeout(1500)
def state(x): return (x.media()["total"], x.media("fav=1")["total"], [(b["name"], b["count"]) for b in x.get("/api/albums")["albums"]])
s0 = state(a); note("library before", s0)
with step("check for updates and press Update now"):
    a.nav("settings"); P = a.page; P.click("text=Check for updates"); P.wait_for_selector(".update-result > *", timeout=30000); a.snap("update-offer"); note("offer", P.inner_text(".update-result")); check("offers " + NEW, NEW in P.inner_text(".update-result"))
    if how == "reopen":      # the user is impatient: opens ImageSorter again while the setup gets going
        import threading
        def again():
            while procs(): time.sleep(.05)
            for _ in range(6): subprocess.Popen([str(EXE)]) if EXE.exists() and not procs() else None; time.sleep(.7)
        old = procs(); threading.Thread(target=again, daemon=True).start()
    old = set(procs()); t = time.time(); P.click(".update-result button:has-text(\"Update now\")"); time.sleep(1.5)
    try: a.snap("update-loading")
    except Exception: pass
    while set(procs()) & old and time.time() - t < 240: time.sleep(.2)
    closed = time.time() - t; check("the old version closed by itself", not set(procs()) & old, f"{closed:.0f} s"); shot("update-installing"); time.sleep(3); shot("update-installing2")
    while (file_version() != NEW or not procs()) and time.time() - t < closed + 150: time.sleep(.5)
    note("seconds from click to open again", f"{time.time()-t:.0f}"); time.sleep(6); shot("update-after"); v = file_version(); opened = bool(procs()); note("installed now", (v, "open" if opened else "not open"))
    lg = DATA / "updates/setup.log"; note("setup.log end", lg.read_text(errors="replace")[-700:] if lg.exists() else "none"); note("updates folder", [x.name for x in (DATA / "updates").glob("*")])
    if ver in ("0.16.4", "0.17.0"): note("KNOWN old bug (fixed in 0.17.1): Update now does nothing from " + ver, v)
    elif how != "reopen": check("Update now installed " + NEW, v == NEW); check("ImageSorter opened again by itself", opened)
if how == "reopen" and file_version() != NEW:
    with step("what the user sees after a blocked update"): a = App() if not procs() else a; a.wait_server(); a.attach() if a.cdp else None; a.page.wait_for_timeout(3000); a.snap("blocked-note"); note("note", a.text("#banner")); check("says that the update did not work", "did not" in a.text("#banner"))
if file_version() != NEW:
    with step("by hand: the new setup over the old version"): a.kill(); check("setup exit code 0", install(NEW) == 0 and file_version() == NEW)
a.kill()
with step("library after the update"): a = App(); a.idle(); s1 = state(a); check("photos, stars and albums kept", s0 == s1, (s0, s1)); check("runs " + NEW, a.get("/api/state")["version"] == NEW); a.nav("settings"); a.page.click("text=Check for updates"); a.page.wait_for_timeout(3500); note("now", a.page.inner_text(".update-result")); a.snap("newest")
with step("only one installed entry and no leftovers"): r = subprocess.run(["reg", "query", r"HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall", "/s", "/f", "ImageSorter", "/d"], capture_output=True, text=True).stdout; check("one entry", r.count("DisplayName") == 1, r[:500])
check("photos untouched", *same_tree(before, tree(root))); page_errors(a); log_review(a); finish()
