from h import *
import photos, threading, shutil, random, csv, io
from collections import Counter
PART, _, SEED = os.environ.get("SUITE_N", "click").partition("-"); random.seed(SEED or "1")
with step("install"): check("setup exit code 0", install() == 0)
FF = str(APP / "ffmpeg/ffmpeg.exe"); root = Path("C:/Photos/Phone backup")
facts = photos.library(root, FF); note("longest path", facts)
a = App(); rid = a.post("/api/roots", {"path": str(root)}); note("add root", rid); a.idle(); rid = a.get("/api/roots")["roots"][0]["id"]
base = tree(root); hashes = lambda t: Counter(v[0] for v in t[0].values())
def wait(run=None, t=300):
    end = time.time() + t
    while time.time() < end:
        st = a.get("/api/sort")["state"]
        if st["phase"] not in ("sorting", "undoing", "redoing", "idle"): return st
        time.sleep(.3)
    raise RuntimeError("sorting did not end: " + json.dumps(st))
def prev(**o): return a.post("/api/sort/preview", {"root_id": rid, "layout": "event", "mode": "move", "apart": True, "remove_empty": True, "rename": False, **o})
def run(**o):
    p = prev(**o)
    if "key" not in p: raise RuntimeError("preview: " + json.dumps(p)[:500])
    r = a.post("/api/sort/run", {"key": p["key"], "keep": False}); t = time.time()
    if r.get("_status"): raise RuntimeError("run: " + json.dumps(r))
    st = wait(); return p, st, time.time() - t
def undo(i): r = a.post(f"/api/sort/runs/{i}/undo"); return wait() if not r.get("_status") else r
total = a.media()["total"]
if PART == "click":
    with step("click through a move, undo, do it again, undo"):
        fav = [i["id"] for i in a.media()["items"][:12]]; a.post("/api/favorite", {"ids": fav, "on": True}); a.post("/api/albums", {"name": "Best of", "ids": fav[:5]}); total = a.media()["total"]
        P = a.page; a.nav("cleanup"); P.click("button[role=tab]:has-text('Sort folders')"); P.wait_for_selector(".sort-start"); a.snap("sort-start")
        P.click("text=Show me what would change"); P.wait_for_selector(".sort-preview"); a.snap("sort-preview"); note("preview", P.inner_text(".sort-preview")[:1800])
        check("the preview changed nothing", *same_tree(base, tree(root)))
        P.click(".sort-go .btn.primary"); P.wait_for_selector(".sort-result", timeout=120000); a.snap("sort-done"); note("result", P.inner_text(".sort-result"))
        t1 = tree(root); check("every file is still there with the same contents", hashes(t1) == hashes(base), f"{len(base[0])} files before, {len(t1[0])} after")
        note("folders after", sorted(t1[1])[:60]); a.idle(); check("library count unchanged after sorting", a.media()["total"] == total, f"{total} -> {a.media()['total']}")
        check("stars and album kept", a.media("fav=1")["total"] == 12 and a.media("album=1")["total"] == 5)
        P.click("text=Undo this run"); P.click("#dialog .btn.primary"); P.wait_for_selector(".sort-result:has-text('Undone')", timeout=120000); a.snap("sort-undone"); note("undone text", P.inner_text(".sort-result"))
        check("undo: everything exactly as before", *same_tree(base, tree(root)))
        P.click("text=See it in the history"); P.wait_for_selector(".sort-run"); a.snap("sort-history"); P.click("text=Do run 1 again"); time.sleep(1); wait(); time.sleep(1); a.snap("sort-redone")
        ok, d = same_tree(t1, tree(root)); check("do it again gives the same folders", ok, d); undo(1); check("undo after redo", *same_tree(base, tree(root)))
        a.idle(); check("library count unchanged at the end", a.media()["total"] == total)
if PART == "layouts":
    k = 0
    for layout in ("event", "month", "place"):
        for rename in (False, True):
            with step(f"move {layout} rename={rename}"):
                p, st, secs = run(layout=layout, rename=rename); t = tree(root); c = p["counts"]
                check(f"move {layout} rename={rename}: done, nothing lost", st["phase"] == "done" and hashes(t) == hashes(base), json.dumps({"st": st, "counts": c, "secs": round(secs, 1)}))
                r = a.get(f"/api/sort/runs/{st['run_id']}?show=skipped"); note("skipped", Counter(m["note"] for m in r["moves"]))
                fam = lambda s: {(f.rsplit("\\", 1)[0]) for f in t[0] if any(t[0][f][0] == base[0][b][0] for b in base[0] if b.startswith("Pro\\IMG_" + s))}
                check(f"{layout}: RAW+JPEG+XMP, edit pair and Live Photo stay together", all(len(fam(s)) == 1 for s in ("5001", "5002", "6001")), {s: sorted(fam(s)) for s in ("5001", "5002", "6001")})
                left = [f for f in t[0] if f in base[0]]; note("not moved", left[:30]); again = prev(layout=layout, rename=rename); check(f"{layout}: a second preview has nothing left to do", again.get("counts", {}).get("move") == 0, again.get("counts"))
                u = undo(st["run_id"]); check(f"undo {layout} rename={rename}", u.get("phase") == "undone" and same_tree(base, tree(root))[0], (u, same_tree(base, tree(root))[1]))
if PART == "modes":
    for mode, target in (("copy", "C:/Sorted copy"), ("copy", "D:/Sorted copy"), ("link", "C:/Sorted links")):
        with step(f"{mode} to {target}"):
            p, st, secs = run(mode=mode, target=target.replace("/", "\\")); t = tree(target)
            note("counts", p["counts"]); check(f"{mode} to {target}: done, originals untouched", st["phase"] == "done" and same_tree(base, tree(root))[0], (st, round(secs, 1), len(t[0])))
            check("the copies are the same files", set(v[0] for v in t[0].values()) <= set(hashes(base)) and len(t[0]) > 200, len(t[0]))
            csvb = a.req("GET", f"/api/sort/runs/{st['run_id']}/csv", raw=True); note("csv", csvb[:400])
            u = undo(st["run_id"]); left = tree(target) if os.path.isdir(target) else ({}, set()); check(f"undo {mode}: the new folder is empty, originals untouched", not left[0] and not left[1] and same_tree(base, tree(root))[0], (u, left[0] and list(left[0])[:5], list(left[1])[:5]))
if PART == "edge":
    with step("refusals"):
        note("link to another drive", prev(mode="link", target="D:\\L").get("error")); note("copy into the library", prev(mode="copy", target=str(root / "x")).get("error")); note("empty target", prev(mode="copy", target="").get("error")); note("relative target", prev(mode="copy", target="abc").get("error")); note("bad drive", prev(mode="copy", target="Q:\\abc").get("error")); note("bad chars", prev(mode="copy", target="C:\\ab?c").get("error"))
    with step("a file that is open in another program"):
        import win32file, win32con
        f = next(iter(sorted((root / "DCIM/Camera").glob("*.jpg")))); hnd = win32file.CreateFile(str(f), win32con.GENERIC_READ, 0, None, win32con.OPEN_EXISTING, 0, None)
        p, st, _ = run(layout="month"); r = a.get(f"/api/sort/runs/{st['run_id']}?show=skipped"); m = [x for x in r["moves"] if f.name in x["src"] and "Camera" in x["src"]]
        check("a locked file is left and listed, the rest sorted", st["phase"] == "done" and f.exists() and m, m[:1]); win32file.CloseHandle(hnd)
        undo(st["run_id"]); check("undo after a locked file", *same_tree(base, tree(root)))
    with step("a video playing in the viewer while sorting"):
        a.nav("library"); a.page.click("#kind-filter [data-kind=video]"); a.page.wait_for_timeout(1500); a.page.click(".tile >> nth=0"); a.page.wait_for_selector(".stage video"); a.page.evaluate("document.querySelector('.stage video').muted=true; document.querySelector('.stage video').play()"); time.sleep(1)
        p, st, _ = run(layout="month"); r = a.get(f"/api/sort/runs/{st['run_id']}?show=skipped"); note("skipped while playing", [x for x in r["moves"] if x["src"].lower().endswith(("mp4", "mkv", "avi", "mov"))][:4]); a.page.keyboard.press("Escape")
        undo(st["run_id"]); check("undo after a playing video", *same_tree(base, tree(root))); a.page.click("#kind-filter [data-kind='']")
    with step("changed between preview and run, and after the run"):
        f = sorted((root / "DCIM/Camera").glob("*.jpg"))[3]; orig = f.read_bytes(), f.stat().st_mtime_ns; p = prev(layout="month"); f.write_bytes(orig[0] + b"x"); a.post("/api/sort/run", {"key": p["key"]}); st = wait()
        check("changed after the preview: left alone", f.exists()); f.write_bytes(orig[0]); os.utime(f, ns=(orig[1],) * 2)
        t = tree(root); moved = [x for x in t[0] if "2022-10" in x][0]; q = root / moved; q.write_bytes(q.read_bytes() + b"edit"); mv2 = [x for x in t[0] if "2019-11" in x and x not in base[0]][0]; shutil.move(root / mv2, root / "moved by hand.jpg")
        u = undo(st["run_id"]); now = tree(root); check("undo leaves files changed or moved by hand, puts the rest back", u.get("kept") == 2 and (root / moved).exists() and (root / "moved by hand.jpg").exists(), (u, same_tree(base, now)[1])); a.snap("undo-kept")
        # put the test folder back
        a.kill(); shutil.rmtree(lp(root), onexc=lambda fn, p, e: (os.chmod(p, 0o666), fn(p))); photos.library(root, FF); base = tree(root); a = App(); a.idle()
if PART == "kill":
    for n in range(3):
        with step(f"stop in the middle {n}"):
            p = prev(layout="place"); a.post("/api/sort/run", {"key": p["key"]}); time.sleep(random.uniform(.05, 1.2)); a.post("/api/sort/cancel"); st = wait(); t = tree(root)
            check(f"stopped ({st['phase']} at {st['done']} of {st['total']}): nothing lost", hashes(t) == hashes(base)); undo(st["run_id"]); check("undo after Stop", *same_tree(base, tree(root)))
    for n in range(6):
        with step(f"killed in the middle {n}"):
            a.idle(); mode = "copy" if n == 5 else "move"; before_kill = ("sort", "undo", "redo")[n % 3] if n < 5 else "sort"; p = prev(layout="event", mode=mode, target="D:\\K" if n == 5 else "")
            a.post("/api/sort/run", {"key": p["key"]})
            if before_kill != "sort": st = wait(); a.post(f"/api/sort/runs/{st['run_id']}/undo")
            if before_kill == "redo": wait(); a.post(f"/api/sort/runs/{st['run_id']}/redo")
            time.sleep(random.uniform(.1, 1.5)); s0 = a.get("/api/sort")["state"]; a.kill(); t = tree(root)
            check(f"killed during {before_kill} at {s0.get('done')} of {s0.get('total')}: nothing lost", hashes(t) == hashes(base)); a = App(); a.idle(); d = a.get("/api/sort"); r = d["runs"][0]; note("run after restart", {k: r[k] for k in ("id", "state", "counts")})
            if r["state"] in ("done", "stopped"): note("undo", undo(r["id"]))
            a.idle(); check(f"after a kill during {before_kill}: undo brings everything back", *same_tree(base, tree(root))); check("library count right", a.media()["total"] == total, a.media()["total"])
if PART == "keep":
    with step("keep it sorted"):
        if True:
            p = prev(layout="month"); a.post("/api/sort/run", {"key": p["key"], "keep": True}); wait(); a.idle(); photos.jpg(root / "DCIM/Camera/IMG_20250606_101010.jpg", 4242, datetime_ := photos.datetime(2025, 6, 6, 10, 10, 10)); a.post("/api/index/start"); t0 = time.time(); want = root / "2025/2025-06/IMG_20250606_101010.jpg"
            while time.time() - t0 < 900 and not want.exists(): time.sleep(5)
            check("a new photo is sorted by itself", want.exists(), f"after {time.time()-t0:.0f} s"); note("runs", [(r["id"], r["auto"], r["state"]) for r in a.get("/api/sort")["runs"][:3]])
page_errors(a); log_review(a); finish()
