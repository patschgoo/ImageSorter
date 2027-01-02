import base64, hashlib, io, json, os, re, shlex, subprocess, sys, time, traceback, urllib.error, urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
import uiautomator2 as u2
from PIL import Image

PKG = "io.github.patschgoo.imagesorter"
ROOT = Path(__file__).resolve().parents[1]
RES = ROOT / "android/app/src/main/res"
TAG = os.environ.get("E2E_TAG", "local")
OUT = Path(os.environ.get("E2E_OUT", "/tmp/e2e-out")); OUT.mkdir(parents=True, exist_ok=True)
PCDIR = Path(os.environ.get("E2E_PC", "/tmp/e2e-pc"))
results = []

def sh(*cmd, check=False, timeout=120, raw=False):
    r = subprocess.run(["adb", *cmd], capture_output=True, timeout=timeout)
    if check and r.returncode: raise RuntimeError(f"adb {cmd}: {r.stderr.decode()[:300]}")
    return r.stdout if raw else (r.stdout.decode("utf-8", "replace") + (r.stderr.decode("utf-8", "replace") if r.returncode else "")).strip()
def adb(cmd, **k): return sh("shell", cmd, **k)

class Strings:
    def __init__(self, lang="en"):
        self.lang = lang; self.d = {}
        for f in [RES / "values/strings.xml"] + ([RES / f"values-{lang}/strings.xml"] if lang != "en" and (RES / f"values-{lang}").exists() else []):
            for e in ET.parse(f).getroot().iter("string"):
                self.d[e.get("name")] = re.sub(r"\\(.)", lambda m: "\n" if m[1] == "n" else m[1], "".join(e.itertext()).strip().strip('"'))
    def __call__(self, key, *args):
        t = self.d[key]
        for i, a in enumerate(args, 1): t = re.sub(rf"%{i}\$[ds]", lambda m: str(a), t)
        return re.sub(r"%d|%s", lambda m: str(args[0]), t) if args else t
    def rx(self, key): return re.sub(r"%\d\\\$[ds]|%d|%s", "(.+)", re.escape(self.d[key]).replace("%", "%"))
S = Strings()
def set_lang(l): global S; S = Strings(l); return S

class Node:
    def __init__(self, e, click):
        self.text = e.get("text") or ""; self.desc = e.get("content-desc") or ""; self.id = e.get("resource-id") or ""
        self.cls = e.get("class") or ""; self.pkg = e.get("package") or ""
        self.b = tuple(map(int, re.findall(r"-?\d+", e.get("bounds", "[0,0][0,0]")))); self.click = e.get("clickable") == "true"
        self.enabled = e.get("enabled") == "true"; self.checked = e.get("checked") == "true"; self.anc = click; self.scroll = e.get("scrollable") == "true"
    w = property(lambda s: s.b[2] - s.b[0]); h = property(lambda s: s.b[3] - s.b[1])
    c = property(lambda s: ((s.b[0] + s.b[2]) // 2, (s.b[1] + s.b[3]) // 2))
    def __repr__(s): return f"<{s.text or s.desc or s.id or s.cls.split('.')[-1]} {s.b}>"

class UI:
    def __init__(self): self.d = None; self.dialogs = []; self.connect()
    def connect(self):
        for i in range(4):
            try: self.d = u2.connect(); self.d.info; return
            except Exception as e: print("u2 connect", e); time.sleep(5)
        raise RuntimeError("uiautomator2 does not connect")
    def nodes(self, depth=0):
        for i in range(4):
            try: x = self.d.dump_hierarchy(compressed=False); break
            except Exception as e:
                print("dump failed", str(e)[:120]); time.sleep(2)
                if i == 2: self.connect()
        else: raise RuntimeError("no dump")
        out = []
        def walk(e, anc):
            if e.tag != "hierarchy":
                n = Node(e, anc); out.append(n)
                if n.click: anc = n
            for k in e: walk(k, anc)
        walk(ET.fromstring(x), None)
        bad = next((n for n in out if re.search(r"(has|keeps) stopp|isn.t responding", n.text)), None)
        if bad and depth < 6:            # a dialog of the emulator's own programs: away with it (ours are found in the log)
            if bad.text not in self.dialogs: self.dialogs.append(bad.text); print("SYSTEM DIALOG", bad.text, flush=True)
            b = next((n for n in out if n.text.lower() in ("close app", "wait", "close", "app info") ), None)
            if b: self.d.click(*b.c); time.sleep(1); return self.nodes(depth + 1)
        return out
    def texts(self): return [n.text or n.desc for n in self.nodes() if (n.text or n.desc)]
    def find(self, text=None, rx=None, id=None, pred=None, ns=None):
        """text matches text or description exactly (case ignored), rx anywhere, id at the end of the resource id."""
        for n in (ns or self.nodes()):
            if text is not None and text.lower() not in (n.text.lower(), n.desc.lower()): continue
            if rx is not None and not (re.search(rx, n.text, re.S | re.I) or re.search(rx, n.desc, re.S | re.I)): continue
            if id is not None and not re.search(id + "$", n.id): continue
            if pred and not pred(n): continue
            if text is None and rx is None and id is None and pred is None: continue
            return n
    def wait(self, text=None, t=15, **k):
        end = time.time() + t
        while True:
            n = self.find(text, **k)
            if n or time.time() > end: return n
            time.sleep(0.4)
    def need(self, text=None, t=15, **k):
        n = self.wait(text, t, **k)
        if not n: raise AssertionError(f"not on screen: {text or k} ; there is: {self.texts()[:40]}")
        return n
    def gone(self, text=None, t=15, **k):
        end = time.time() + t
        while time.time() < end:
            if not self.find(text, **k): return True
            time.sleep(0.4)
        return False
    def tap(self, text=None, t=15, settle=0.7, **k):
        n = text if isinstance(text, Node) else self.need(text, t, **k)
        self.d.click(*n.c); time.sleep(settle); return n
    def scroll_to(self, text=None, tries=12, up=False, **k):
        for _ in range(tries):
            n = self.find(text, **k)
            W, H = self.size()
            if n and n.h > 4 and n.c[1] < H * 0.95: return n
            self.swipe_v(up); 
        return None
    def size(self): return self.d.window_size()
    def swipe_v(self, up=False, part=0.45, x=0.5):
        W, H = self.size(); a, b = (0.72, 0.72 - part)
        if up: a, b = b, a
        self.d.swipe(W * x, H * a, W * x, H * b, 0.25); time.sleep(0.8)
    def back(self): self.d.press("back"); time.sleep(0.8)
    def type(self, s): adb("input text " + shlex.quote(s.replace(" ", "%s"))); time.sleep(0.5)
    def tiles(self, ns=None):
        W, H = self.size()
        return [n for n in (ns or self.nodes()) if n.click and n.pkg == PKG and not n.desc and (not n.text or n.text.startswith("▶")) and W / 7 < n.w < W / 2 and abs(n.w - n.h) < 6]
    def shot(self, name, w=400, q=55, full=False):
        try:
            im = Image.open(io.BytesIO(sh("exec-out", "screencap", "-p", raw=True))).convert("RGB")
            f = OUT / f"{TAG}__{name}.webp"; 
            if not full: im.thumbnail((max(w, 400) if im.width <= im.height else int(w * 1.9), 1200))
            im.save(f, quality=q); return im
        except Exception as e: print("no screenshot", name, e)

ui: UI = None
scenario = "?"
def check(name, ok, detail=""):
    r = {"tag": TAG, "scenario": scenario, "check": name, "ok": bool(ok), "detail": str(detail)[:700]}
    results.append(r); print("RESULT", json.dumps(r, ensure_ascii=False), flush=True)
    if not ok and ui: ui.shot(f"FAIL_{scenario}_{re.sub(r'[^a-z0-9]+', '-', name.lower())[:50]}")
    return bool(ok)
def note(name, detail): print("NOTE", json.dumps({"tag": TAG, "scenario": scenario, "note": name, "detail": str(detail)[:900]}, ensure_ascii=False), flush=True)

def sdk(): return int(adb("getprop ro.build.version.sdk"))
def launch(extra=""): adb(f"am start -n {PKG}/.MainActivity {extra}"); time.sleep(3.5)
def stop(): adb(f"am force-stop {PKG}"); time.sleep(0.5)
def clear(): adb(f"pm clear {PKG}"); time.sleep(0.5)
PERMS = ["READ_MEDIA_IMAGES", "READ_MEDIA_VIDEO", "READ_MEDIA_VISUAL_USER_SELECTED", "READ_EXTERNAL_STORAGE", "WRITE_EXTERNAL_STORAGE", "ACCESS_MEDIA_LOCATION", "POST_NOTIFICATIONS"]
def grant(*skip):
    for p in PERMS:
        if p not in skip: adb(f"pm grant {PKG} android.permission.{p} 2>/dev/null")
def prefs():
    x = adb(f"cat /data/data/{PKG}/shared_prefs/imagesorter.xml")
    d = {}
    try:
        for e in ET.fromstring(x[x.index("<map"):] if "<map" in x else "<map/>"):
            d[e.get("name")] = [s.text for s in e] if e.tag == "set" else (e.get("value") if e.get("value") is not None else e.text)
    except Exception: pass
    return d
def hide_keyboard(): pass      # the on-screen keyboard is off in these runs (scenario "keyboard" looks at it)
def db(name, q): return adb(f"sqlite3 /data/data/{PKG}/databases/{name}.db {shlex.quote(q)}")
def media_rows(video=False):
    k = "video" if video else "images"
    o = adb(f"content query --uri content://media/external/{k}/media --projection _id:_display_name:_size:bucket_display_name")
    return [m.groupdict() for m in re.finditer(r"Row: \d+ _id=(?P<id>\d+), _display_name=(?P<name>.*?), _size=(?P<size>\d+|NULL), bucket_display_name=(?P<bucket>.*)", o)]
def rescan():
    if sdk() >= 29: adb("content call --uri content://media --method scan_volume --arg external_primary", timeout=300)
    else: adb("am broadcast -a android.intent.action.MEDIA_MOUNTED -d file:///storage/emulated/0 --receiver-include-background >/dev/null 2>&1; am broadcast --user 0 -a android.intent.action.MEDIA_SCANNER_SCAN_FILE -d file:///sdcard/DCIM >/dev/null")
def push_media(src, want=None):
    for top in sorted(Path(src, "sdcard").iterdir()): sh("push", str(top), "/sdcard/", check=True, timeout=900)
    rescan_wait(json.loads(Path(src, "manifest.json").read_text()))
def rescan_wait(items, t=240):
    rescan(); end = time.time() + t; n = 0
    while time.time() < end:
        have = {r["name"] for r in media_rows()} | {r["name"] for r in media_rows(True)}
        miss = [i["name"] for i in items if i["name"] not in have]
        if not miss: return True
        n += 1
        if sdk() <= 29 and n % 3 == 1:
            for i in items:
                if i["name"] in miss:
                    adb("am broadcast --user 0 -a android.intent.action.MEDIA_SCANNER_SCAN_FILE -d " + shlex.quote("file:///storage/emulated/0/" + urllib.request.pathname2url(i["path"])))
        elif sdk() == 29 and n == 18: print('restarting the emulator: media store empty'); sh('reboot'); time.sleep(25); sh('wait-for-device', timeout=200); time.sleep(40); sh('root'); time.sleep(8); rescan()
        elif n % 6 == 5: rescan()
        time.sleep(3)
    note("media store misses", miss[:20]); return False

def crashes():
    """Crashes and freezes of the app since the log was last cleared."""
    log = adb("logcat -d -b crash,main,system -v brief", timeout=60)
    bad = []
    L = log.splitlines()
    for i, l in enumerate(L):
        if "FATAL EXCEPTION" in l and any(PKG in x for x in L[i:i + 3]): bad.append("\n".join(x.split("): ", 1)[-1] for x in L[i:i + 18]))
        if re.search(rf"ANR in {re.escape(PKG)}", l): bad.append("\n".join(L[i:i + 6]))
    adb("logcat -c"); return bad

# ---- the PC -------------------------------------------------------------------------------
class PC:
    def __init__(self): self.p = None; self.lib = PCDIR / "library"; self.url = PCDIR / "url.json"; PCDIR.mkdir(parents=True, exist_ok=True)
    def start(self):
        if self.p: return
        self.url.unlink(missing_ok=True)
        self.p = subprocess.Popen([str(ROOT / ".venv/bin/python"), str(ROOT / "e2e/pc.py"), str(PCDIR / "data"), str(self.lib), str(self.url)], stdout=open(PCDIR / "pc.log", "a"), stderr=subprocess.STDOUT)
        for _ in range(120):
            if self.url.exists() and self.url.stat().st_size: break
            time.sleep(0.25)
        time.sleep(0.3)
    def stop(self, hard=False):
        if self.p: (self.p.kill if hard else self.p.terminate)(); self.p.wait(30); self.p = None
    def call(self, m, path, body=None):
        j = json.loads(self.url.read_text())
        r = urllib.request.Request(j["url"] + path, method=m, headers={"X-Token": j["token"], "Content-Type": "application/json"}, data=json.dumps(body).encode() if body is not None else None)
        with urllib.request.urlopen(r, timeout=60) as x: return json.load(x)
    def reset(self):
        self.stop()
        for d in (self.lib, PCDIR / "data"): __import__("shutil").rmtree(d, ignore_errors=True)
    def setup(self, upload=True, edit=True):
        self.start()
        if not self.call("GET", "/api/roots")["roots"]: self.call("POST", "/api/roots", {"path": str(self.lib)})
        for _ in range(90):
            st = self.call("POST", "/api/phone/settings", {"enabled": True, "upload": upload, "edit": edit})
            if st.get("url"): return st
            time.sleep(1)
        raise RuntimeError(f"phone page does not start: {st.get('error')}")
    def code(self): return self.call("POST", "/api/phone/pair", {})["code"]
    def devices(self): return self.call("GET", "/api/phone")["devices"]
    def files(self): 
        d = self.lib / "Phone uploads"
        return {p.name: p for p in d.rglob("*") if p.is_file() and not p.name.startswith(".")} if d.exists() else {}
    def wait_files(self, n, t=180):
        end = time.time() + t
        while time.time() < end and len(self.files()) < n: time.sleep(1)
        return len(self.files())
    def media(self, **q):
        return self.call("GET", "/api/media?limit=500" + "".join(f"&{k}={v}" for k, v in q.items()))
pc = PC()
def sha(p): return hashlib.sha1(Path(p).read_bytes()).hexdigest()
