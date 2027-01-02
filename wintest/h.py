"""Helpers: install the released app, start it, drive its real window, note what worked."""
import ctypes, hashlib, json, os, subprocess, sys, time, traceback, urllib.request, urllib.error
from pathlib import Path
OUT = Path("D:/a/out") if Path("D:/a").exists() else Path("C:/a/out")
OUT.mkdir(parents=True, exist_ok=True)
LOCAL = Path(os.environ["LOCALAPPDATA"])
APP = LOCAL / "Programs" / "ImageSorter"
EXE = APP / "ImageSorter.exe"
DATA = LOCAL / "ImageSorter"
RESULTS = []
T0 = time.time()
def log(*a): print(f"[{time.time()-T0:6.1f}]", *a, flush=True)
def check(name, ok, detail=""):
    RESULTS.append({"name": name, "ok": bool(ok), "detail": str(detail)[:1500]})
    log("PASS" if ok else "**FAIL**", name, "|", str(detail)[:700]); return bool(ok)
def note(name, detail="", *_): RESULTS.append({"name": name, "ok": None, "detail": str(detail)[:3000]}); log("note", name, "|", str(detail)[:1500])
class step:
    """with step("name"): an exception is a failed check, and the run goes on."""
    def __init__(s, name): s.name = name
    def __enter__(s): log("--", s.name); return s
    def __exit__(s, t, e, tb):
        if t and not issubclass(t, KeyboardInterrupt):
            shot("error-" + "".join(c if c.isalnum() else "-" for c in s.name)[:40])
            check(s.name + " (did not finish)", False, "".join(traceback.format_exception(t, e, tb))[-900:]); return True
def show_images(limit=40):
    """The pictures go into the log as small JPEGs: the log is what gets read afterwards."""
    import base64, io
    from PIL import Image
    for f in sorted(OUT.glob("*.png"), key=lambda p: p.stat().st_mtime)[:limit]:
        im = Image.open(f).convert("RGB"); im.thumbnail((1100, 1100)); b = io.BytesIO(); im.save(b, "JPEG", quality=55)
        print(f"@@IMG {f.stem} {base64.b64encode(b.getvalue()).decode()}")
def finish():
    try: show_images()
    except Exception as e: log("images", e)
    (OUT / "results.json").write_text(json.dumps(RESULTS, indent=1), encoding="utf-8")
    bad = [r for r in RESULTS if r["ok"] is False]; good = [r for r in RESULTS if r["ok"]]
    print(f"\n==== {len(good)} passed, {len(bad)} failed")
    for r in bad: print("  FAILED:", r["name"], "|", r["detail"][-600:])
    sys.stdout.flush(); os._exit(1 if bad else 0)
def shot(name):
    try:
        from PIL import ImageGrab
        ImageGrab.grab().save(OUT / f"{name}.png")
    except Exception as e: log("no screenshot", e)
def setup_exe(version):
    p = OUT.parent / "setups" / f"ImageSorter-{version}-setup.exe"; p.parent.mkdir(exist_ok=True)
    if not p.exists() and version == "0.17.1":      # today's source, built like a release
        subprocess.run(["pip", "install", "-q", "uv"], check=True); subprocess.run(["pwsh", "-File", "packaging/build_windows.ps1"], check=True, stdout=subprocess.DEVNULL)
        import shutil; shutil.copy2(next(Path("dist").glob("*-setup.exe")), p)
    if not p.exists():
        subprocess.run(["gh", "release", "download", f"v{version}", "-R", "patschgoo/ImageSorter", "-p", p.name, "-D", str(p.parent)], check=True)
    return p
def install(version="0.17.1", setup=None):
    r = subprocess.run([str(setup or setup_exe(version)), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CURRENTUSER", f"/LOG={OUT/('setup-'+version+'.log')}"])
    log("installed", version, "exit", r.returncode); return r.returncode
def procs():
    r = subprocess.run(["tasklist", "/FI", "IMAGENAME eq ImageSorter.exe", "/FO", "CSV", "/NH"], capture_output=True, text=True).stdout
    return [int(l.split('","')[1]) for l in r.splitlines() if l.startswith('"ImageSorter')]
def file_version():
    from win32api import GetFileVersionInfo
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Uninstall\{6E0B3C1F-4B9D-4C7E-9A3E-1D52F7C08A41}_is1") as k:
        return winreg.QueryValueEx(k, "DisplayVersion")[0]
_PW = None
if os.environ.get("SCREEN", "big") == "big": subprocess.run(["powershell", "-NoProfile", "-Command", "Set-DisplayResolution -Width 1920 -Height 1080 -Force"], capture_output=True)
def allow_debugging(port=9222):
    """Ask WebView2 (by policy, for this app only) for a port the test can look through; the app itself is unchanged."""
    import winreg
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        with winreg.CreateKey(hive, r"Software\Policies\Microsoft\Edge\WebView2\AdditionalBrowserArguments") as k: winreg.SetValueEx(k, "ImageSorter.exe", 0, winreg.REG_SZ, f"--remote-debugging-port={port}")
class App:
    def __init__(s, exe=EXE, args=(), data=DATA, port=9222, env=None, attach=True):
        s.data, s.cdp, s.exe = Path(data), port, str(exe)
        allow_debugging(port)
        e = dict(os.environ, WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=f"--remote-debugging-port={port}", **(env or {}))
        s.env = e; t = time.time()
        run = s.data / "app-running.json"; run.unlink(missing_ok=True) if run.exists() and not procs() else None
        s.errors = []; s.page = None
        s.p = subprocess.Popen([s.exe, *args], env=e)
        s.wait_server(); s.t_server = time.time() - t
        if attach: s.attach(); s.t_window = time.time() - t
    def wait_server(s, timeout=90):
        end = time.time() + timeout; run = s.data / "app-running.json"
        while time.time() < end:
            try:
                d = json.loads(run.read_text()); s.port, s.token = d["port"], d["token"]; s.get("/api/state"); return
            except Exception: time.sleep(.3)
        raise RuntimeError("the app did not start")
    def attach(s, timeout=60):
        global _PW
        from playwright.sync_api import sync_playwright
        if _PW is None: _PW = sync_playwright().start()
        end = time.time() + timeout; last = None
        while time.time() < end:
            try:
                b = _PW.chromium.connect_over_cdp(f"http://127.0.0.1:{s.cdp}")
                pages = [p for c in b.contexts for p in c.pages if "127.0.0.1" in p.url]
                if pages:
                    s.b, s.page = b, pages[0]; s.page.set_default_timeout(15000)
                    s.page.on("pageerror", lambda e: s.errors.append(str(e)))
                    s.page.on("response", lambda r: s.errors.append(f"{r.status} {r.request.method} {r.url.split('t=')[0]}") if r.status >= 500 else None)
                    s.page.wait_for_function("document.querySelector('#index-card')?.textContent"); return s.page
                b.close()
            except Exception as e: last = e
            time.sleep(.5)
        shot("no-window"); r = subprocess.run(["powershell", "-NoProfile", "-Command", "Get-CimInstance Win32_Process | ? { $_.Name -match 'webview2|ImageSorter' } | % { $_.Name + ' :: ' + $_.CommandLine }"], capture_output=True, text=True).stdout; note("processes", r[:3000])
        raise RuntimeError(f"no window to attach to: {last}")
    def req(s, method, path, body=None, raw=False, timeout=120):
        r = urllib.request.Request(f"http://127.0.0.1:{s.port}{path}", method=method, headers={"X-Token": s.token, "Content-Type": "application/json"},
                                   data=json.dumps(body).encode() if body is not None else None)
        try:
            with urllib.request.urlopen(r, timeout=timeout) as f:
                d = f.read(); return d if raw else json.loads(d or b"{}")
        except urllib.error.HTTPError as e:
            if e.code >= 500: s.errors.append(f"{e.code} {method} {path}")
            d = e.read()
            try: j = json.loads(d)
            except ValueError: j = {"error": d[:200].decode("utf8", "replace")}
            j["_status"] = e.code; return j
    def get(s, p, **k): return s.req("GET", p, **k)
    def post(s, p, b=None, **k): return s.req("POST", p, b if b is not None else {}, **k)
    def idle(s, timeout=600, settle=2):
        end = time.time() + timeout; quiet = None
        while time.time() < end:
            ix = s.get("/api/state")["indexer"]
            if ix["running"]: quiet = None
            elif quiet is None: quiet = time.time()
            elif time.time() - quiet > settle: return ix
            time.sleep(.4)
        raise RuntimeError("still indexing: " + json.dumps(ix)[:400])
    def media(s, q="limit=1000"): return s.get("/api/media?" + q)
    def nav(s, view): s.page.click(f'.nav-item[data-view="{view}"]'); s.page.wait_for_timeout(700)
    def snap(s, name): s.page.screenshot(path=str(OUT / f"{name}.png"))
    def text(s, sel="#main"): return s.page.inner_text(sel)
    def close(s, wait=40):
        """Close the window like the X button does."""
        import win32gui, win32con, win32process
        def cb(hw, _):
            if win32gui.IsWindowVisible(hw) and win32gui.GetWindowText(hw) == "ImageSorter" and win32process.GetWindowThreadProcessId(hw)[1] in pids: win32gui.PostMessage(hw, win32con.WM_CLOSE, 0, 0)
        pids = procs(); win32gui.EnumWindows(cb, None); end = time.time() + wait; t = time.time()
        while time.time() < end and procs(): time.sleep(.2)
        return None if procs() else time.time() - t
    def kill(s): subprocess.run(["taskkill", "/F", "/T", "/IM", "ImageSorter.exe"], capture_output=True); time.sleep(1.5)
    def logtext(s): return (s.data / "logs" / "app.log").read_text(encoding="utf-8", errors="replace")
def log_review(app_or_path, name="app.log has no errors", allow=()):
    p = app_or_path.data if hasattr(app_or_path, "data") else Path(app_or_path)
    import re, shutil
    f = p / "logs" / "app.log"
    if not f.exists(): note("no app.log"); return
    shutil.copy(f, OUT / f"app-{len(RESULTS)}.log")
    t = f.read_text(encoding="utf-8", errors="replace"); L = t.splitlines()
    bad = [l for l in L if (" ERROR " in l or "Traceback" in l or re.match(r"^\w*(Error|Exception)\b", l)) and not any(a in l for a in allow)]
    warn = sorted({re.sub(r"^\S+ \S+ ", "", l)[:220] for l in L if " WARNING " in l})
    check(name, not bad, "\n".join(bad[:12])); note("warnings in app.log", "\n".join(warn[:25]))
def page_errors(a, name="no errors in the window"):
    e = list(a.errors)
    try: e += a.page.evaluate("window.__errors || []")
    except Exception: pass
    check(name, not e, e[:8])
def pick_folder(path, title_hint=None, timeout=25, button="Select Folder"):
    """Type a path into the Windows folder dialog and press Select Folder."""
    from pywinauto import Desktop
    end = time.time() + timeout
    while time.time() < end:
        for d in Desktop(backend="win32").windows(class_name="#32770", visible_only=True):
            try:
                from pywinauto import Application
                w = Application(backend="win32").connect(handle=d.handle).window(handle=d.handle)
                ed = [c for c in w.descendants(class_name="Edit") if c.is_visible()]
                if not ed: continue
                ed[-1].set_edit_text(str(path)); time.sleep(.5)
                bt = [c for c in w.descendants(class_name="Button") if c.window_text().replace("&", "") in (button, "Select Folder", "Ordner auswählen", "Open", "Save")]
                bt[0].click(); time.sleep(.8)
                if w.exists() and w.is_visible(): bt[0].click()
                return True
            except Exception as e: log("dialog:", repr(e)[:200])
        time.sleep(.4)
    return False
def sha(p):
    with open(lp(p), "rb") as f: return hashlib.file_digest(f, "sha256").hexdigest()
def lp(p): p = str(p); return p if p.startswith("\\\\?\\") else "\\\\?\\" + os.path.abspath(p)
def tree(root):
    """{relative path: (sha256, mtime_ns)} and the set of folders."""
    files, dirs = {}, set(); base = lp(root)
    for d, ds, fs in os.walk(base):
        rel = d[len(base):].lstrip("\\")
        if rel: dirs.add(rel)
        for f in fs:
            p = d + "\\" + f; files[(rel + "\\" + f).lstrip("\\")] = (sha(p), os.stat(p).st_mtime_ns)
    return files, dirs
def same_tree(a, b):
    (fa, da), (fb, db) = a, b
    diff = {"gone": sorted(set(fa) - set(fb))[:8], "new": sorted(set(fb) - set(fa))[:8], "changed": [k for k in fa if k in fb and fa[k] != fb[k]][:8], "dirs gone": sorted(da - db)[:8], "dirs new": sorted(db - da)[:8]}
    diff = {k: v for k, v in diff.items() if v}; return not diff, diff
