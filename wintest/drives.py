"""Extra drives made from disk images: NTFS, exFAT and FAT32, unplugged and plugged in again, also in the middle of things."""
from h import *
import photos, shutil
from collections import Counter
FS = os.environ.get("SUITE_N", "exfat"); install(); FF = str(APP / "ffmpeg/ffmpeg.exe"); IMG = "C:\\test.vhdx"
def dp(*l):
    f = OUT / "dp.txt"; f.write_text("\n".join(l)); r = subprocess.run(["diskpart", "/s", str(f)], capture_output=True, text=True); (r.returncode and note("diskpart", r.stdout[-400:])); time.sleep(2); return r.returncode
def plug(letter): dp(f'select vdisk file="{IMG}"', "attach vdisk"); dp(f'select vdisk file="{IMG}"', "select partition 1", "remove noerr", f"assign letter={letter}"); return os.path.exists(letter + ":\\")
def pull(): dp(f'select vdisk file="{IMG}"', "detach vdisk")
dp(f'create vdisk file="{IMG}" maximum=3000 type=expandable', f'select vdisk file="{IMG}"', "attach vdisk", "create partition primary", f"format fs={FS} quick label=USBTEST", "assign letter=R"); check("test drive ready", os.path.exists("R:\\"))
root = Path("R:/Handy Fotos"); photos.library(root, FF, n_home=300, odd=False); base = tree(root); hashes = lambda t: Counter(v[0] for v in t[0].values())
a = App(); note("add", a.post("/api/roots", {"path": str(root)})); a.idle(); n = a.media()["total"]; note("items", n); a.page.reload(); a.page.wait_for_selector(".tile")
with step("unplugged and back under another letter"):
    pull(); a.post("/api/index/start"); a.idle(); a.page.reload(); a.page.wait_for_selector(".tile"); check("photos stay in the library while unplugged", a.media()["total"] == n); a.page.click(".tile >> nth=0"); a.page.wait_for_timeout(1200); a.snap("offline"); note("viewer", a.page.inner_text(".stage")); a.page.keyboard.press("Escape"); a.nav("folders"); a.snap("offline-folders"); note("folders", a.text("#view-folders")[:400])
    check("plugged in as S:", plug("S")); a.post("/api/index/start"); a.idle(); r = a.get("/api/roots")["roots"]; check("found again under the new letter, once", a.media()["total"] == n and len(r) == 1 and r[0]["path"].startswith("S:"), r); d = a.media()["items"][0]["id"]; check("photo opens from S:", len(a.req("GET", f"/preview/{d}", raw=True)) > 1000)
    root = Path("S:/Handy Fotos")
rid = a.get("/api/roots")["roots"][0]["id"]
def wait(t=300):
    end = time.time() + t
    while time.time() < end:
        st = a.get("/api/sort")["state"]
        if st["phase"] not in ("sorting", "undoing", "redoing", "idle"): return st
        time.sleep(.3)
    raise RuntimeError(json.dumps(st))
def start(**o): p = a.post("/api/sort/preview", {"root_id": rid, "layout": "event", "mode": "move", "apart": True, "remove_empty": True, **o}); note("preview", p.get("counts") or p); return a.post("/api/sort/run", {"key": p.get("key")})
def undo(i): r = a.post(f"/api/sort/runs/{i}/undo"); return wait() if not r.get("_status") else r
with step("sort and undo on this drive"):
    note("run", start()); st = wait(); check("sorted, nothing lost", st["phase"] == "done" and hashes(tree(root)) == hashes(base), st); u = undo(st["run_id"]); check("undo on " + FS, *same_tree(base, tree(root))); note("links", start(mode="link", target="S:\\Links")); time.sleep(1); note("link state", a.get("/api/sort")["state"]); ld = wait(); note("link result", (ld, a.get("/api/sort")["runs"][0]["counts"]))
    if ld.get("run_id") != st["run_id"]: undo(ld["run_id"])
for when in (.4, 1.5):
    with step(f"unplugged while sorting, after {when} s"):
        a.idle(); start(layout="month"); time.sleep(when); s0 = a.get("/api/sort")["state"]; pull(); time.sleep(3); note("state", (s0, a.get("/api/sort")["state"])); st = wait(60); a.nav("cleanup"); a.page.click("button[role=tab]:has-text('Sort folders')"); a.page.wait_for_timeout(1500); a.snap(f"pulled-{when}"); note("page says", a.page.inner_text(".sort")[:500])
        plug("S"); check("nothing lost", hashes(tree(root)) == hashes(base)); a.post("/api/index/start"); a.idle(); d = a.get("/api/sort")["runs"][0]; note("run", (d["id"], d["state"], d["counts"])); u = undo(d["id"]) if d["state"] in ("done", "stopped") else None; check("undo after the drive is back", *same_tree(base, tree(root))); a.idle(); check("library count right", a.media()["total"] == n, a.media()["total"])
with step("unplugged during the first scan"):
    a.req("DELETE", f"/api/roots/{rid}"); a.post("/api/roots", {"path": str(root)}); time.sleep(1.2); pull(); ix = a.idle(); note("scan", (ix.get("summary"), ix.get("problems"))); plug("S"); a.post("/api/index/start"); a.idle(); check("all found after plugging in again", a.media()["total"] == n, a.media()["total"])
with step("photos from the drive to the bin"): i = a.media()["items"][5]; f = a.get(f"/api/media/{i['id']}")["files"][0]["path"]; note("bin", a.post("/api/trash", {"ids": [i["id"]]})); check("gone from its folder", not os.path.exists(f)); note("top of the drive", os.listdir("S:\\")); note("drive bin", a.get("/api/drive-bin"))
with step("full drive"):
    free = shutil.disk_usage("S:\\").free; fn = "S:\\filler.bin"; subprocess.run(["fsutil", "file", "createnew", fn, str(max(0, min(free - 4_000_000, 4_000_000_000)))], capture_output=True); note("free now", shutil.disk_usage("S:\\").free); os.makedirs("C:/Src", exist_ok=True); photos.library("C:/Src/P", FF, n_home=60, odd=False, videos=False); a.post("/api/roots", {"path": "C:\\Src\\P"}); a.idle(); r2 = [r["id"] for r in a.get("/api/roots")["roots"] if r["path"].startswith("C:")][0]; b2 = tree("C:/Src/P")
    p = a.post("/api/sort/preview", {"root_id": r2, "layout": "month", "mode": "copy", "target": "S:\\Copy"}); note("copy to a full drive: preview", p.get("counts") or p); a.post("/api/sort/run", {"key": p.get("key")}); st = wait(); note("result", (st, a.get("/api/sort")["runs"][0]["counts"])); g = a.get(f"/api/sort/runs/{st['run_id']}?show=skipped")["moves"][:1]; note("why", g); check("originals untouched", *same_tree(b2, tree("C:/Src/P"))); t = tree("S:/Copy"); x = [f for f in t[0] if t[0][f][0] not in hashes(b2)]; note("cut-off files", (len(x), x[:3], [os.path.getsize(lp('S:/Copy/' + f)) for f in x[:3]])); a.nav("cleanup"); a.page.click("button[role=tab]:has-text('Sort folders')"); a.page.wait_for_timeout(1500); a.snap("full-drive"); u = undo(st["run_id"]); note("left after undo", (u, len(tree("S:/Copy")[0]))); check("no cut-off copies left", set(hashes(t)) <= set(hashes(b2)), len(t[0]))
page_errors(a); log_review(a); finish()
