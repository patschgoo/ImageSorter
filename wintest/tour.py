"""Setup wizard, first run, every screen, search, calendar, viewer, albums, copy out, Recycle Bin, languages."""
from h import *
import photos, re, shutil
from pywinauto import Desktop, Application
import warnings; warnings.filterwarnings("ignore")
PART = os.environ.get("SUITE_N", "wizard")
root = Path("C:/Photos/Phone backup")
def wizard_windows(): return [w for w in Desktop(backend="win32").windows(visible_only=True) if w.class_name() in ("TWizardForm", "TSelectLanguageForm", "#32770", "TUninstallProgressForm", "TMessageForm") and w.window_text()]
def press(*labels, timeout=60):
    end = time.time() + timeout
    while time.time() < end:
        for w in wizard_windows():
            for b in Application(backend="win32").connect(handle=w.handle).window(handle=w.handle).descendants():
                t = b.window_text().replace("&", "")
                if t in labels and b.is_visible() and b.is_enabled(): log("press", w.window_text(), "/", t); b.click(); time.sleep(1.2); return t
        time.sleep(.4)
    raise RuntimeError(f"no button {labels}; windows: {[w.window_text() for w in wizard_windows()]}")
def texts(): return [x.window_text() for w in wizard_windows() for x in w.descendants() if x.window_text()]
if PART == "wizard":
    with step("setup wizard, English"):
        subprocess.Popen([str(setup_exe("0.17.1")), "/LANG=english"]); time.sleep(4); shot("wiz1"); note("first page", texts()[:25])
        r = press("Install for me only (recommended)", "Next >", "Next", "OK"); k = 0
        while k < 8:
            shot(f"wiz{k+2}"); note(f"page {k+2}", texts()[:20]); r = press("Next", "Next >", "Install", "Finish", timeout=180); k += 1
            if r == "Finish": break
        check("wizard reached Finish", r == "Finish"); end = time.time() + 40
        while not procs() and time.time() < end: time.sleep(.5)
        check("Finish opens ImageSorter", bool(procs())); time.sleep(8); shot("after-finish"); subprocess.run(["taskkill", "/F", "/IM", "ImageSorter.exe"], capture_output=True); time.sleep(2)
        check("Start menu entry", (Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs/ImageSorter.lnk").exists())
    with step("open while running, and setup while running"):
        a = App(); n = len(procs()); p2 = subprocess.Popen([str(EXE)]); time.sleep(6); check("a second start does not open a second app", p2.poll() is not None and len(procs()) == n, (p2.poll(), n, procs()))
        subprocess.Popen([str(setup_exe("0.17.1")), "/LANG=german", "/CURRENTUSER"]); time.sleep(5); shot("setup-while-running"); t = texts(); check("setup asks to close the running app", any("ImageSorter" in x and ("läuft" in x or "ausgeführt" in x or "schließen" in x.lower()) for x in t), t[:8]); note("closed in", a.close()); press("OK", "Wiederholen", timeout=10); time.sleep(3); shot("german-wizard"); note("German page", texts()[:25]); subprocess.run(["taskkill", "/F", "/IM", "ImageSorter-0.17.1-setup.*"], capture_output=True)
    for answer in ("No", "Yes"):
        with step(f"uninstall, keep data? {answer}"):
            install(); a = App(); a.close(); subprocess.Popen([str(APP / "unins000.exe")]); time.sleep(2); press("Yes", "Ja"); time.sleep(6); shot(f"uninstall-{answer}"); t = texts(); note("question", t[:6]); press(answer, {"No": "Nein", "Yes": "Ja"}[answer]); time.sleep(2); press("OK", timeout=30); time.sleep(3)
            check(f"uninstall ({answer}): app gone", not EXE.exists(), list(APP.glob("*"))[:5] if APP.exists() else ""); check(f"uninstall ({answer}): index {'kept' if answer == 'No' else 'deleted'}", DATA.exists() == (answer == "No"), [str(x) for x in DATA.glob('*')][:5])
    with step("uninstall when the index was moved to another drive"):
        install(); a = App(); a.post("/api/index/move", {"folder": "D:\\Moved"}); time.sleep(4); a.post("/api/app/restart"); time.sleep(12); a.kill(); subprocess.Popen([str(APP / "unins000.exe")]); time.sleep(2); press("Yes"); time.sleep(6); shot("uninstall-moved"); note("question", [t for t in texts() if "index" in t]); press("Yes"); time.sleep(2); press("OK", timeout=30); time.sleep(2); left = [str(x) for x in Path("D:/Moved/ImageSorter").glob("*")]; check("uninstall with Yes deletes a moved index too", not left, left[:6])
    finish()
install(); facts = photos.library(root, str(APP / "ffmpeg/ffmpeg.exe")); before = tree(root)
a = App(); P = a.page
def q(t): P.fill("#q", t); P.wait_for_timeout(1300); return P.inner_text("#result-line"), a.page.locator(".tile").count()
if PART == "screens":
    with step("first run"):
        t = a.text(); check("welcome text", "Welcome to ImageSorter" in t); P.click("#library-empty .btn.primary"); check("folder dialog", pick_folder(root)); P.wait_for_selector(".tile", timeout=90000); a.snap("first-tiles"); ix = a.idle(); note("summary", json.dumps(ix.get("summary"))[:1500]); note("problems", ix.get("problems"))
    with step("numbers"):
        m = a.media("limit=2000"); names = {}
        for i in m["items"]:
            d = a.get(f"/api/media/{i['id']}")
            for f in d["files"]: names[f["path"].split("Phone backup\\", 1)[-1]] = (i, d)
        want = [f for f in before[0] if f.rsplit(".", 1)[-1].lower() in ("jpg", "jpeg", "png", "heic", "mp4", "mkv", "avi", "mov", "dng") and not f.startswith("Android")]
        note("files not in the library", sorted(set(want) - set(names))); check("every photo and video is found", set(want) - set(names) <= {"Broken\\empty.jpg"}, sorted(set(want) - set(names)))
        nothumb = [n for n, (i, d) in names.items() if not i.get("thumb")]; check("previews for all but the broken ones", all(n.startswith("Broken") for n in nothumb), nothumb)
        wrong = [n for n, (i, d) in names.items() if re.match(r"DCIM.Camera.(IMG|VID)_(\d{8})", n) and (i.get("taken") or "")[:10].replace("-", "") != re.search(r"_(\d{8})", n)[1]]; check("dates right", not wrong, wrong[:5])
        c = {n: (d.get("place") or {}).get("country") for n, (i, d) in names.items() if "Camera" in n}; note("countries", {k: list(c.values()).count(k) for k in set(c.values())})
        for n in ("Scans\\rotated.jpg", "Scans\\no date here.jpg", "Pro\\IMG_6001.HEIC", "Videos\\hevc.mp4", "Videos\\old camera.avi"): i, d = names[n]; note(n, {k: d.get(k) for k in ("kind", "taken_local", "time_source", "width", "height", "duration", "make", "model", "versions")})
    with step("search"):
        for t, lo in (("Rechnung 4711", 1), ("boarding", 1), ("Garda", 30), ("2024-08", 35), ("Canon", 1), ("Müller", 1), ("日本語", 1), ("🎉", 1), ("100%", 1), ("quoted", 1), ("Rome", 15), ("rom", 1), ("zzzznothing", 0), ("' OR 1=1 --", 0), ("\"", 0), ("%", 0), ("*", 0), ("a" * 3000, 0)): r = q(t); (check if lo else note)(f"search {t[:20]}", r[1] >= lo if lo else r, r)
        P.fill("#q", "")
    P.fill("#q", ""); P.wait_for_timeout(1000)
    with step("filters and calendar"):
        for k in ("photo", "video", ""): P.click(f"#kind-filter [data-kind='{k}']"); P.wait_for_timeout(600); note("kind " + k, P.inner_text("#result-line"))
        note("chips", P.inner_text("#sources")); P.click("#date-btn"); P.wait_for_selector(".cal-pop .cal-body button"); a.snap("calendar-month")
        for t in ("Year", "All years", "Month"): P.click(f".cal-pop button:text-is('{t}')"); P.wait_for_timeout(700); a.snap("calendar-" + t.replace(" ", ""))
        P.click(".cal-full-btn"); P.wait_for_timeout(1500); a.snap("calendar-full"); P.keyboard.press("Escape"); P.wait_for_timeout(300); P.keyboard.press("Escape")
    with step("viewer"):
        if P.locator("#cal-pop:visible").count(): P.click("#date-btn")
        for i in range(0, 40):
            if i == 0: P.click(".tile >> nth=0")
            else: P.keyboard.press("ArrowRight")
            P.wait_for_timeout(120)
        a.snap("viewer"); P.keyboard.press("Escape"); t = a.media("kind=video&limit=50")["items"]; P.click("#kind-filter [data-kind=video]"); P.wait_for_timeout(900)
        for k, i in enumerate(t):
            P.click(f".tile >> nth={k}"); P.wait_for_timeout(1500); d = a.get(f"/api/media/{i['id']}"); n = d["files"][0]["path"].split("\\")[-1]; v = P.evaluate("(()=>{const v=document.querySelector('.stage video');return v?{w:v.videoWidth,d:v.duration,e:v.error&&v.error.code}:document.querySelector('.stage').innerText})()"); note("plays? " + n, v); a.snap("video-" + n.split(".")[0].replace(" ", "")) if n in ("hevc.mp4", "noise.mp4") else None; P.keyboard.press("Escape")
        P.click("#kind-filter [data-kind='']")
    with step("open in Windows"):
        i = a.media()["items"][0]["id"]; note("open", a.post(f"/api/media/{i}/open")); note("reveal", a.post(f"/api/media/{i}/reveal")); time.sleep(4); shot("explorer")
        odd = [i for n, (i, d) in names.items() if "a;b=c" in n or "dots" in n or "deep" in n]; [note("reveal odd", a.post(f"/api/media/{o['id']}/reveal")) for o in odd]; time.sleep(3); shot("explorer-odd"); subprocess.run(["taskkill", "/F", "/IM", "mspaint.exe"], capture_output=True)
    for v in ("people", "places", "travel", "albums", "cleanup", "folders", "settings", "help"):
        with step("screen " + v): a.nav(v); P.wait_for_timeout(1800); a.snap("screen-" + v); note(v, a.text(f"#view-{v}")[:900])
    with step("globe and map"): a.nav("places"); [(P.click(f"#view-places button:text-is('{t}')"), P.wait_for_timeout(2500), a.snap("places-" + t)) for t in ("Map", "Globe")]
    with step("events"): a.nav("albums"); P.click("#view-albums button:has-text('Events')"); P.wait_for_timeout(1500); a.snap("events"); note("events", a.text("#view-albums")[:900]); P.click(".event-card >> nth=0"); P.wait_for_timeout(1200); a.snap("event")
    with step("clean up tabs"): a.nav("cleanup"); [(P.click(f"button[role=tab]:has-text('{t}')"), P.wait_for_timeout(1200), note("clean up " + t, a.text("#view-cleanup")[250:900]), a.snap("cleanup-" + t.replace(" ", ""))) for t in ("Series", "Look the same", "Edited", "Copies", "Old screenshots")]
    with step("languages"):
        import itertools
        for l in ("de", "fr", "es", "it", "nl", "en"):
            a.post("/api/settings", {"key": "language", "value": l}); P.reload(); P.wait_for_selector(".index-card h3, .index-card p"); [(a.nav(v), P.wait_for_timeout(400)) for v in ("settings", "cleanup", "library")]; a.nav("settings"); w = P.evaluate("document.querySelector('#main').scrollWidth-document.querySelector('#main').clientWidth"); check(f"{l}: nothing sticks out sideways", w <= 1, w); a.snap("lang-" + l)
        for th in ("light", "dark", "system"): note("theme", a.post("/api/settings", {"key": "theme", "value": th})); P.reload(); P.wait_for_timeout(1200); a.snap("theme-" + th)
if PART == "actions":
    a.post("/api/roots", {"path": str(root)}); a.idle(); P.reload(); P.wait_for_selector(".tile")
    with step("star and album in the viewer"):
        P.click(".tile >> nth=2"); P.click("text=Add to Favourites"); P.click("text=Add to album…"); P.fill("#dialog input", "Sommer & 'Co' <b>"); P.click("#dialog >> text=Create"); P.wait_for_timeout(800); a.snap("viewer-album"); P.keyboard.press("Escape"); check("one favourite, one album", a.media("fav=1")["total"] == 1 and a.get("/api/albums")["albums"][0]["count"] == 1, a.get("/api/albums"))
    with step("select and copy out"):
        P.click("#view-actions >> text=Select"); [P.click(f".tile >> nth={i}") for i in range(6)]; P.click("#select-bar >> text=Copy to folder…"); P.wait_for_selector("#dialog .dialog"); a.snap("copy-dialog"); P.click("#dialog .btn.primary"); os.makedirs("C:/Copied", exist_ok=True); check("folder dialog", pick_folder("C:\\Copied")); time.sleep(4); a.snap("copied"); n = tree("C:/Copied"); check("6 files copied", len(n[0]) == 6, list(n[0])); hs = {v[0] for v in before[0].values()}; check("the copies are the same", all(v[0] in hs for v in n[0].values()))
        if P.locator("#select-bar >> text=Done").count(): P.click("#select-bar >> text=Done")
    with step("Recycle Bin"):
        total = a.media()["total"]; i = [x for x in a.media("limit=2000")["items"] if any("WA0003.jpg" in f["path"] for f in a.get(f"/api/media/{x['id']}")["files"])][0]; f = a.get(f"/api/media/{i['id']}")["files"][0]["path"]
        P.fill("#q", "WA0003"); P.wait_for_timeout(1200); P.click("#kind-filter [data-kind=photo]"); P.wait_for_timeout(800); P.click(".tile >> nth=0"); P.click(".panel >> text=Recycle Bin…"); P.wait_for_selector("#dialog .btn.danger, #dialog .btn.primary"); a.snap("bin-dialog"); P.click("#dialog .btn.danger, #dialog .btn.primary"); P.wait_for_timeout(2500); shot("after-bin")
        check("the photo left its folder", not os.path.exists(f), f); ps = subprocess.run(["powershell", "-NoProfile", "-Command", "(New-Object -ComObject Shell.Application).NameSpace(10).Items() | % { $_.Name + '|' + $_.ExtendedProperty('System.Recycle.DeletedFrom') }"], capture_output=True, text=True).stdout; check("it is in the Windows Recycle Bin", "WA0003" in ps, ps[:300]); a.idle(); check("library has one less", a.media()["total"] == total - 1)
        r = a.post("/api/trash", {"ids": [x["id"] for n_, x in enumerate(a.media("limit=2000")["items"]) if any("deep photo" in g["path"] or "read only" in g["path"] or "Ünï" in g["path"] for g in a.get(f"/api/media/{x['id']}")["files"])]}); note("bin: very long path, read-only, umlauts", r)
        subprocess.run(["powershell", "-NoProfile", "-Command", "$i=(New-Object -ComObject Shell.Application).NameSpace(10).Items() | ? { $_.Name -like '*WA0003*' }; $i.InvokeVerb('undelete')"]); time.sleep(3)
        if os.path.exists(f): a.post("/api/index/start"); a.idle(); check("restored from the bin: back in the library", any("WA0003.jpg" in g["path"] for x in a.media("q=WA0003")["items"] for g in a.get(f"/api/media/{x['id']}")["files"]))
    with step("clips"):
        P.click("#kind-filter [data-kind='']"); P.fill("#q", "VID_20240804"); P.wait_for_timeout(1200); P.click(".tile >> nth=0"); P.wait_for_selector(".stage video"); P.wait_for_selector("text=Save this moment"); P.click("text=Add to clip bin"); P.wait_for_timeout(600); P.click("text=Save this moment"); P.wait_for_timeout(1500); a.snap("clip-panel"); note("clip panel", P.inner_text("body")[-900:]); P.keyboard.press("Escape"); P.wait_for_timeout(300); note("bin", a.get("/api/clips")); a.snap("video-viewer"); P.keyboard.press("Escape"); P.fill("#q", "")
    with step("backup and restore"):
        note("backup save", a.post("/api/backup/save", {"path": "C:\\Copied\\backup.json"})); note("info", a.get("/api/backup"))
    with step("kill, start again"):
        n = a.media()["total"]; a.kill(); a = App(); P = a.page; a.idle(); check("library is the same after a crash", a.media()["total"] == n, (n, a.media()["total"]))
    with step("start with Windows and the tray"):
        a.nav("settings"); P.locator("input[aria-label='Start with Windows']").evaluate("e=>e.click()"); P.wait_for_timeout(1500); import winreg; k = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run"); v = winreg.QueryValueEx(k, "ImageSorter")[0]; note("run key", v); a.close(wait=6); check("closing keeps it in the tray", bool(procs())); subprocess.Popen([str(EXE)]); time.sleep(6); import win32gui; check("starting it again shows the window", any(win32gui.IsWindowVisible(h) for h in [win32gui.FindWindow(None, "ImageSorter")] if h)); shot("tray"); a.kill()
        a = App(args=["--background"], attach=False); time.sleep(5); h = win32gui.FindWindow(None, "ImageSorter"); check("sign-in start has no window", not (h and win32gui.IsWindowVisible(h))); subprocess.Popen([str(EXE)]); time.sleep(8); h = win32gui.FindWindow(None, "ImageSorter"); check("opening it from the Start menu shows the window", bool(h and win32gui.IsWindowVisible(h))); shot("from-tray"); a.attach(); P = a.page; note("text", a.text()[:200])
    with step("move the index"):
        n = a.media()["total"]; r = a.post("/api/index/move", {"folder": "D:\\Index"}); note("move", r); end = time.time() + 90
        while a.get("/api/state")["move"].get("phase") == "copying" and time.time() < end: time.sleep(.5)
        note("moved", a.get("/api/state")["move"]); old = set(procs()); a.post("/api/app/restart"); time.sleep(12); a.data = Path("D:/Index/ImageSorter"); a.wait_server(); check("works from the new place", a.media()["total"] == n and set(procs()) - old, (n, procs())); note("left at the old place", [x.name for x in DATA.glob("*")]); a.kill()
        subprocess.run("subst /?", shell=True, capture_output=True); os.rename("D:/Index", "D:/IndexX"); p = subprocess.Popen([str(EXE)]); time.sleep(8); shot("index-missing"); note("index drive missing", [w.window_text() for w in Desktop(backend="win32").windows(class_name="#32770")]); p.kill(); os.rename("D:/IndexX", "D:/Index"); a = App(data="D:/Index/ImageSorter"); P = a.page; check("back again", a.media()["total"] == n)
now = tree(root)
if PART == "screens": check("no photo was changed", *same_tree(before, now))
page_errors(a); log_review(a); finish()
