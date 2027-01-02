"""The fixes after the first Windows round: damaged index, receipts, read-only copies, full preview."""
from h import *
import photos, random, shutil, sqlite3, win32gui, win32con
from PIL import Image, ImageDraw, ImageFont
install(); root = Path("C:/Photos/P"); FF = str(APP / "ffmpeg/ffmpeg.exe"); photos.library(root, FF, n_home=25, odd=False, videos=False)
for i in range(30):
    r = random.Random(i); im = Image.new("RGB", (1080, 1400), "white"); d = ImageDraw.Draw(im); f = ImageFont.load_default(size=40); d.text((350, 100), r.choice(["MARKT", "CAFE", "KINO", "BAHN"]), fill="black", font=f); y = 240
    for _ in range(r.randint(3, 12)): d.text((90, y), "abcdefghijkl mnop"[:r.randint(4, 17)], fill="black", font=f); d.text((850, y), f"{r.random()*50:.2f}", fill="black", font=f); y += 60
    (root / "Belege").mkdir(exist_ok=True); im.save(root / "Belege" / f"Beleg {i:02}.jpg", quality=90)
    if i == 7: im.resize((540, 700)).save(root / "Belege" / "Beleg 07 klein.jpg", quality=70)
a = App(); P = a.page; a.post("/api/roots", {"path": str(root)}); a.idle()
with step("receipts in Look the same"):
    g = a.get("/api/cleanup?kind=similar&limit=100"); nm = lambda i: a.get(f"/api/media/{i['id']}")["files"][0]["path"].split("\\")[-1]; names = [[nm(i) for i in x["items"]] for x in g["groups"]]; rec = [n for n in names if any("Beleg" in y for y in n)]; note("groups", names[:12]); check("only the real copy of a receipt is paired", [sorted(n) for n in rec] == [["Beleg 07 klein.jpg", "Beleg 07.jpg"]], rec)
    a.nav("cleanup"); P.wait_for_timeout(1000); note("head", a.text("#view-cleanup")[:300])
with step("read-only copies and links are undone"):
    ro = sorted(root.rglob("*.jpg"))[:5]; [os.chmod(x, 0o444) for x in ro]; a.post("/api/index/start"); a.idle(); rid = a.get("/api/roots")["roots"][0]["id"]; b = tree(root)
    for mode in ("copy", "link"):
        p = a.post("/api/sort/preview", {"root_id": rid, "layout": "month", "mode": mode, "target": "C:\\Sorted-" + mode}); note("preview", (p.get("counts"), p.get("free"))); a.post("/api/sort/run", {"key": p["key"]}); time.sleep(1)
        def wait():
            while True:
                s = a.get("/api/sort")["state"]
                if s["phase"] not in ("sorting", "undoing"): return s
                time.sleep(.4)
        s = wait(); n = len(tree("C:/Sorted-" + mode)[0]); a.post(f"/api/sort/runs/{s['run_id']}/undo"); time.sleep(1); note("undone", wait()); left = tree("C:/Sorted-" + mode); check(f"undo of {mode} leaves nothing", n > 20 and not left[0] and not left[1], (n, list(left[0])[:4], sorted(left[1])[:4])); check("originals still read-only and there", all(not os.access(x, os.W_OK) for x in ro) and same_tree(b, tree(root))[0], [os.access(x, os.W_OK) for x in ro])
with step("the copy preview says when there is no room"):
    a.nav("cleanup"); P.wait_for_timeout(1000); P.click("button[role=tab]:has-text('Sort folders')"); P.wait_for_timeout(1000)
    P.evaluate("""async () => { SORT.preview = await api('POST', '/sort/preview', {root_id: SORT.form.root_id, layout: 'month', mode: 'copy', target: 'C:\\\\Sorted-x'}); SORT.preview.free = 1000; SORT.form.mode = 'copy'; SORT.view = 'preview'; sortRefresh(); }"""); P.wait_for_timeout(1000); check("warning", "Not enough space" in a.text("#view-cleanup"), a.text("#view-cleanup")[-400:]); P.locator(".sort-go").scroll_into_view_if_needed(); a.snap("no-room")
with step("damaged index"):
    ids = [i["id"] for i in a.media()["items"][:5]]; a.post("/api/favorite", {"ids": ids, "on": True}); note("backup", list((DATA / "backups").glob("*"))); a.close(); a.kill(); db = DATA / "index.sqlite"; [x.unlink() for x in DATA.glob("index.sqlite-*")]
    if not list((DATA / "backups").glob("*")): (DATA / "backups").mkdir(exist_ok=True); (DATA / "backups/imagesorter-backup-2027-01-01.json").write_text(json.dumps({"imagesorter_backup": 1, "favorites": ids}))
    raw = db.read_bytes(); db.write_bytes(b"garbage" * 5000)
    def box(): return win32gui.FindWindow("#32770", "ImageSorter")
    def words(h): o = []; win32gui.EnumChildWindows(h, lambda c, _: o.append(win32gui.GetWindowText(c)), None); return o
    subprocess.Popen([str(EXE)]); t = time.time()
    while not box() and time.time() - t < 40: time.sleep(.3)
    h1 = box(); shot("damaged"); w = " ".join(words(h1)) if h1 else ""; check("it says what happened", "damaged" in w and "backup of" in w, w); win32gui.PostMessage(h1, win32con.WM_COMMAND, 7, 0); time.sleep(3); check("No leaves everything", not procs() and db.read_bytes() == b"garbage" * 5000, procs())
    import threading
    def yes():
        t = time.time()
        while not box() and time.time() - t < 60: time.sleep(.3)
        time.sleep(1); win32gui.PostMessage(box(), win32con.WM_COMMAND, 6, 0)
    threading.Thread(target=yes, daemon=True).start(); a = App(); check("damaged one kept", bool(list(DATA.glob("index-damaged-*.sqlite")))); a.post("/api/roots", {"path": str(root)}); a.idle(); check("stars are back", a.media("fav=1")["total"] == 5, a.media("fav=1")["total"]); a.page.wait_for_timeout(1500); a.snap("after-new-index")
page_errors(a); finish()
