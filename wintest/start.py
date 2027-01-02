"""Start the app again and again: how long it takes, and whether the library is complete each time."""
from h import *
import photos
install(); root = Path("C:/Photos/P"); photos.library(root, str(APP / "ffmpeg/ffmpeg.exe"), n_home=40, odd=False, videos=False); a = App(); a.post("/api/roots", {"path": str(root)}); a.idle(); a.close(); R = []
for k in range(14):
    a = App(); a.page.wait_for_timeout(4500); R.append((a.page.locator("#view-actions button").count(), a.page.locator(".tile").count(), a.page.evaluate("window.__errors"), round(a.t_server, 1), round(a.t_window, 1))); log(R[-1])
    if not R[-1][0]: a.snap(f"incomplete-{k}"); a.page.wait_for_timeout(8000); log("12 s later", a.page.locator("#view-actions button").count())
    c = a.close(); c is None and check("closes", False, procs()); a.kill()
bad = [r for r in R if not r[0] or r[2]]; check("Select and Copy buttons there after every start", not bad, f"{len(bad)} of {len(R)} starts: {bad[:3]}"); note("seconds until the window is ready", sorted(r[4] for r in R)); log_review(a); finish()
