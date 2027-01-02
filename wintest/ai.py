"""Set up everything: the real downloads, then smart search, people, speech, descriptions and Ask."""
from h import *
import photos, shutil
install(); FF = str(APP / "ffmpeg/ffmpeg.exe"); root = Path("C:/Photos/Phone backup"); photos.library(root, FF, n_home=12, odd=False, videos=False); DATAD = Path.cwd() / "src/imagesorter/data"
shutil.copy(DATAD / "sample_face.jpg", root / "portrait one.jpg")
from PIL import Image, ImageDraw
im = Image.open(DATAD / "sample_face.jpg").convert("RGB"); im.transpose(Image.FLIP_LEFT_RIGHT).save(root / "portrait two.jpg")
b = Image.new("RGB", (900, 700), (90, 160, 240)); d = ImageDraw.Draw(b); d.rectangle([0, 450, 900, 700], fill=(235, 210, 150)); d.ellipse([650, 60, 800, 210], fill=(255, 230, 60)); b.save(root / "beach drawing.jpg")
r = Image.new("RGB", (900, 700), "white"); ImageDraw.Draw(r).ellipse([250, 150, 650, 550], fill=(220, 20, 30)); r.save(root / "red circle.jpg")
subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=640x360:rate=5", "-i", str(DATAD / "sample_speech.ogg"), "-t", "15", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(root / "talk.mp4")], check=True)
a = App(); a.post("/api/roots", {"path": str(root)}); a.idle(); P = a.page; P.reload(); P.wait_for_selector(".su-card"); a.snap("setup-card"); note("card", P.inner_text(".su-card"))
with step("tick everything and start"):
    for c in P.locator(".su-card input[type=checkbox]").all(): c.check()
    P.click(".su-card .btn.primary"); P.wait_for_timeout(4000); a.snap("setup-progress"); note("progress", P.inner_text("#banner"))
def dl(): return a.get("/api/state")["downloads"]
with step("close in the middle and carry on"):
    time.sleep(8); note("before closing", json.dumps(dl())[:600]); a.close() ; a.kill(); a = App(); P = a.page; time.sleep(6); s = dl(); note("after opening again", json.dumps(s)[:600]); check("the downloads carry on by themselves", s["running"])
with step("downloads finish"):
    end = time.time() + 1500
    while dl()["running"] and time.time() < end: time.sleep(4)
    s = dl(); check("all downloaded", not s["running"] and not [p for p in s["parts"] if p["status"] == "error"], json.dumps(s)[:900]); a.snap("setup-ready")
with step("all steps finish"): t = time.time(); ix = a.idle(1700, settle=6); note("seconds", round(time.time() - t)); note("summary", json.dumps(ix)[:2000]); check("no problems noted", not ix["problems"], ix["problems"])
def q(t): P.fill("#q", t); P.wait_for_timeout(3500); m = a.get("/api/media?limit=3&q=" + __import__("urllib.parse").parse.quote(t)); return [a.get(f"/api/media/{i['id']}")["files"][0]["path"].split("\\")[-1] for i in m["items"]]
with step("searching by meaning"):
    P.click(".nav-item[data-view=library]"); x = {t: q(t) for t in ("a red circle", "ein roter Kreis", "beach with sun", "portrait of a person", "invoice")}; note("results", x); check("finds the right pictures", "red circle.jpg" in x["a red circle"][:2] and "red circle.jpg" in x["ein roter Kreis"][:2] and any("portrait" in f for f in x["portrait of a person"]), x); a.snap("search")
with step("speech"): d = [a.get(f"/api/media/{i['id']}") for i in a.media("kind=video")["items"]][0]; note("said", d.get("speech")); note("understood", d.get("understood")); check("speech written down", bool(d.get("speech"))); check("video described", bool(d.get("understood"))); w = d["speech"][0]["text"].split()[:4] if d.get("speech") else ["x"]; note("search words said", q(" ".join(w)))
with step("people"): a.nav("people"); P.wait_for_timeout(1500); a.snap("people"); g = a.get("/api/people"); note("people", json.dumps(g)[:700]); check("faces found", g["faces"] >= 2, g["faces"])
with step("ask"): t = time.time(); r = a.post("/api/ask", {"question": "When was I in Riva del Garda?", "q": "When was I in Riva del Garda?"}, timeout=400); note("answer", json.dumps(r)[:1200]); note("seconds", round(time.time() - t))
a.nav("settings"); P.wait_for_timeout(800); page_errors(a); log_review(a); note("closed in", a.close()); finish()
