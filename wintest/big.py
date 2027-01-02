"""20,000 pictures: how long it takes, whether the window stays quick, sorting and undoing all of them."""
from h import *
import photos, io, random
from datetime import datetime, timedelta
from PIL import Image
N = int(os.environ.get("SUITE_N", "20000")); install(); root = Path("D:/Big"); t = time.time()
for i in range(N):
    w = datetime(2005, 1, 1) + timedelta(hours=i * 9); im = Image.frombytes("RGB", (9, 8), random.Random(i).randbytes(216)).resize((160, 120), Image.BICUBIC); b = io.BytesIO(); im.save(b, "JPEG", exif=photos.exif(w, photos.GARDA if i % 50 < 10 else None), quality=80); photos.put(root / f"d{i // 500:03d}" / f"IMG_{i:05d}.jpg", b.getvalue(), w)
note("made", round(time.time() - t)); a = App(); t = time.time(); a.post("/api/roots", {"path": str(root)}); last = None; slow = 0
while True:
    s = time.time(); st = a.get("/api/state", timeout=900)["indexer"]; note("slow answer", (st.get("phase"), round(time.time() - s))) if time.time() - s > 3 else None; slow = max(slow, time.time() - s)
    if st.get("phase") != last: last = st.get("phase"); log("phase", last, round(time.time() - t))
    if not st["running"] and time.time() - t > 5: break
    time.sleep(.5)
note("indexed in s", round(time.time() - t)); note("slowest answer while indexing", round(slow, 2)); check("all found", a.media("limit=1")["total"] == N)
P = a.page; P.reload(); P.wait_for_selector(".tile"); t = time.time()
for _ in range(25): P.evaluate("document.querySelector('#main').scrollBy(0, 4000)"); P.wait_for_timeout(120)
note("scrolled", (round(time.time() - t, 1), P.locator(".tile").count())); [note("search ms " + x, [round((lambda s: (a.get("/api/media?limit=100&q=" + x), time.time() - s)[1])(time.time()) * 1000) for _ in range(3)]) for x in ("IMG_19", "2010-05", "Garda")]
with step("sort all"):
    rid = a.get("/api/roots")["roots"][0]["id"]; t = time.time(); p = a.post("/api/sort/preview", {"root_id": rid, "layout": "month", "mode": "move"}, timeout=600); note("preview s", (round(time.time() - t, 1), p.get("counts"))); t = time.time(); note("run", a.post("/api/sort/run", {"key": p["key"]}, timeout=600)); time.sleep(2); w = 0
    def wait():
        global w
        while True:
            s = time.time(); st = a.get("/api/sort")["state"]; w = max(w, time.time() - s)
            if st["phase"] not in ("sorting", "undoing", "idle"): return st
            time.sleep(1)
    st = wait(); note("sorted in s", round(time.time() - t)); n = sum(len(f) for _, _, f in os.walk(root)); check("all there", n == N and st["phase"] == "done", (n, st)); t = time.time(); u = a.post(f"/api/sort/runs/{st['run_id']}/undo", timeout=900); note("undo right after sorting", u); k = time.time()
    while "_status" in u and time.time() - k < 900: time.sleep(2); u = a.post(f"/api/sort/runs/{st['run_id']}/undo", timeout=900)
    note("waited for undo s", round(time.time() - k)); t = time.time(); time.sleep(2); note("undo", wait()); note("undone in s", round(time.time() - t)); check("all back", len(list(root.glob("d*/IMG_*.jpg"))) == N); note("slowest answer while sorting", round(w, 2))
a.idle(1500); check("library count right", a.media("limit=1")["total"] == N); page_errors(a); log_review(a); finish()
