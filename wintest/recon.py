from h import *
import platform
import photos
note("windows", platform.platform() + " " + os.environ.get("PROCESSOR_ARCHITECTURE", ""))
with step("install"): check("setup exit code 0", install() == 0); note("version", file_version())
import atexit
try: a = App()
except Exception as e: note("no app", e); finish()
note("seconds to server/window", f"{a.t_server:.1f} {a.t_window:.1f}"); note("welcome", a.text()[:900]); a.snap("welcome"); shot("desktop")
root = Path("C:/Photos/Phone backup")
with step("make photos"): note("facts", photos.library(root, str(APP / "ffmpeg/ffmpeg.exe")))
before = tree(root); note("files", len(before[0]))
with step("add by dialog"):
    a.page.click("#library-empty .btn.primary"); time.sleep(3); shot("dialog"); check("folder dialog", pick_folder(root)); time.sleep(3); shot("after-dialog")
    ix = a.idle(); note("index", json.dumps(ix)[:2500]); a.snap("library")
    m = a.media(); note("media", m["total"]); note("facets", json.dumps(a.get("/api/facets"))[:1500])
check("files untouched", *same_tree(before, tree(root)))
page_errors(a); note("closed in", a.close()); log_review(a); finish()
