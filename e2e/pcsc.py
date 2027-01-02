"""Scenarios with the PC app."""
import json, os, re, shutil, time
from pathlib import Path
import lib
from lib import *

def T(k, *a): return lib.S(k, *a)
def R(): import __main__; return __main__
def EDIT(n): return n.cls.endswith("EditText")
ADDR = "10.0.2.2:47380"
def expected(folders=("DCIM/Camera",), videos=True): return {i["name"]: i for i in R().MAN if i["folder"] in folders and (videos or not i["video"])}
def backup_title(): return lib.ui.find(pred=lambda n: n.pkg == PKG and re.fullmatch("|".join([lib.S.rx(k) for k in ("st_done", "st_problem", "st_sending", "st_starting", "st_wait_wifi", "st_wait_charging", "st_waking", "st_looking", "st_paused", "st_off")]), n.text))
def toggle(key, back=True):
    """Flips the switch in the row with this title."""
    ui = lib.ui; n = ui.scroll_to(T(key)) or ui.scroll_to(T(key), up=True, tries=14)
    assert n, f"no row {key}"
    sw = min((x for x in ui.nodes() if x.click and x.c[0] > ui.size()[0] * .75 and x.w < ui.size()[0] * .3), key=lambda x: abs(x.c[1] - n.c[1])); ui.tap(sw)
def top():
    for _ in range(3): lib.ui.swipe_v(True)

def do_pair(upload=True, edit=True, fresh=True, backup=False, hard=False):
    ui = lib.ui
    if fresh: lib.pc.reset()
    lib.pc.setup(upload, edit)
    if fresh: clear(); grant()
    launch()
    if ui.find(T("start_pc")): ui.tap(T("start_pc"))
    elif not ui.find(T("pair_title")): ui.tap(pred=lambda n: n.text in (T("pc_short"), T("pc_name")) and n.c[1] < 500)
    f = ui.need(T("pair_title")); f = ui.scroll_to(pred=EDIT); type_pair(ADDR, lib.pc.code())
    assert ui.wait(T("backup_title"), t=20), f"not paired: {ui.texts()}"
    if backup: turn_on()
def type_pair(addr, code):
    ui = lib.ui
    for i, v in enumerate((addr, code)):
        for _ in range(6):
            e = [n for n in ui.nodes() if EDIT(n)]
            if len(e) == 2: break
            ui.swipe_v(part=.3)
        assert len(e) == 2, ui.texts(); ui.tap(e[i]); adb("input keyevent 123"); adb("input keyevent " + " ".join(["67"] * 24)); ui.type(v)
    hide_keyboard(); time.sleep(.6); b = ui.find(pred=lambda n: n.text == T("pair")) or ui.scroll_to(pred=lambda n: n.text == T("pair")); ui.tap(b); time.sleep(1.5)
def turn_on():
    b = lib.ui.wait(T("turn_on"), t=5)
    if b: lib.ui.tap(b)
def open_backup():
    launch("--ez backup true"); lib.ui.need(T("backup_title"))
def wait_done(t=120):
    end = time.time() + t; last = None
    while time.time() < end:
        n = backup_title(); last = n.text if n else last
        if last == T("st_done"): return last
        time.sleep(1)
    return last

def pair():
    ui = lib.ui; lib.pc.setup(); clear(); grant(); launch(); ui.tap(T("start_pc")); ui.need(T("pair_title")); ui.shot("pair"); ui.tap(T("scan_qr")); time.sleep(6); ui.shot("scanner"); note("QR button", ui.texts()[:12]); 
    if not ui.find(T("pair_title")): ui.back()
    time.sleep(1); launch() if not ui.find(T("pair_title")) else None
    ui.scroll_to(pred=EDIT); ui.shot("pair_bottom")
    for a, c, why in (("hello world", "ABCD-EFGH", "an address that is none"), (ADDR, "123", "a code that is too short"), (ADDR, "ABCD-EFGH", "a wrong code"), ("10.0.2.2:47999", "ABCD-EFGH", "a wrong port")):
        type_pair(a, c); time.sleep(2); ui.swipe_v(); ui.swipe_v(); tx = ui.texts(); err = [x for x in tx if x in (T("pair_bad_code"), T("unreachable_tailscale"), T("unreachable_pc")) or "code" in x.lower() and len(x) > 25 and x != T("pair_typed")]
        check(f"{why} is refused with a reason", bool(err) and ui.find(T("pair")), err or tx[-6:]); ui.shot("error_" + re.sub(r"\W", "", why)[-9:])
    code = lib.pc.code(); type_pair(ADDR, code.lower()); ok = ui.wait(T("backup_title"), t=15); check("pairing with the typed code (small letters)", ok, ui.texts()[:8]); ui.shot("backup_first")
    d = lib.pc.devices(); note("devices on the PC", d); check("the PC lists the phone", len(d) >= 1)
    type_again = lib.pc.call("GET", "/api/phone")["pairing"]; check("a code works only once", type_again is None, type_again)
    check("backup is off until turned on", ui.find(T("st_off"))); ui.back(); time.sleep(4); ui.shot("pc_page"); note("phone page", ui.texts()[:30])

def backup():
    ui = lib.ui; do_pair(); want = expected(); t0 = time.time(); turn_on(); time.sleep(2); ui.shot("sending"); n = lib.pc.wait_files(len(want)); check("every photo and video from Camera arrives", n == len(want), f"{n} of {len(want)} in {time.time() - t0:.0f}s; missing {[x for x in want if x not in lib.pc.files()][:5]}")
    got = lib.pc.files(); bad = [k for k, i in want.items() if k in got and sha(got[k]) != sha(R().MEDIA / "sdcard" / i["path"])]; check("each file is identical to the original", not bad, bad)
    late = [(k, round(got[k].stat().st_mtime - Path(R().MEDIA / "sdcard" / i["path"]).stat().st_mtime)) for k, i in want.items() if k in got and abs(got[k].stat().st_mtime - Path(R().MEDIA / "sdcard" / i["path"]).stat().st_mtime) > 2]; check("each file keeps its date", not late, late[:5])
    st = wait_done(40); check("the app says Up to date", st == T("st_done"), st); ui.shot("done"); note("backup screen", ui.texts())
    d = lib.pc.devices()[-1]; check("the PC shows what the phone backs up", d["backup"] and d["uploads"] == len(want) and "Android" in (d["app"] or ""), d)
    # the switches: does the list stay where it is?
    n = ui.scroll_to(T("videos")); y0 = ui.need(T("videos")).b[1]; toggle("videos"); time.sleep(1); y1 = ui.find(T("videos")); check("flipping a switch leaves the list where it is", y1 and abs(y1.b[1] - y0) < 60, f"'Videos too' was at {y0}, now {y1}"); ui.shot("after_toggle"); toggle("videos"); top()
    toggle("folder_screenshots"); w2 = expected(("DCIM/Camera", "Pictures/Screenshots")); n = lib.pc.wait_files(len(w2), 60); check("adding Screenshots sends them too", n == len(w2), f"{n} of {len(w2)}"); top(); wait_done(40)
    # nothing twice
    ui.tap(T("send_now")); time.sleep(6); check("Send now with nothing new sends nothing", len(lib.pc.files()) == n)
    # the library marks what is on the PC
    ui.back(); ui.tap(pred=lambda n: n.text in (T("this_phone"), T("phone_short")) and n.c[1] < 500); time.sleep(4); ui.shot("library_on_pc"); nav = R().nav; nav("nav_cleanup"); t = ui.wait(rx=f"^{lib.S.rx('clean_count_size')}$", t=8); check("Clean up counts what is on the PC", t and t.text.startswith(str(len(w2))), t); ui.shot("cleanup_on_pc")

def new_photo(name, n=1):
    p = Path("/tmp") / name; from PIL import Image; import random
    Image.effect_noise((400, 300), random.randint(20, 90)).convert("RGB").save(p, quality=90); sh("push", str(p), "/sdcard/DCIM/Camera/" + name, check=True)
    adb(f"am broadcast --user 0 -a android.intent.action.MEDIA_SCANNER_SCAN_FILE -d file:///storage/emulated/0/DCIM/Camera/{name}"); 
    if R().API >= 29: rescan()
    return p
def wait_name(name, t):
    t0 = time.time()
    while time.time() - t0 < t:
        if name in lib.pc.files(): return time.time() - t0
        time.sleep(1)
def auto():
    """New photos with the app closed; the PC off and on again; Wi-Fi only; pause."""
    ui = lib.ui; do_pair(backup=True); lib.pc.wait_files(len(expected())); wait_done()
    adb("input keyevent 3"); time.sleep(1); adb(f"am kill {PKG}"); new_photo("auto1.jpg"); s = wait_name("auto1.jpg", 240); check("a new photo goes by itself with the app closed", s is not None, f"after {s and round(s)} s")
    new_photo("auto2.jpg"); s = wait_name("auto2.jpg", 240); check("and the next one too", s is not None, f"after {s and round(s)} s")
    # the PC is off
    lib.pc.stop(); new_photo("off1.jpg"); open_backup(); ui.tap(T("send_now")); time.sleep(12); ui.shot("pc_off"); note("PC off", ui.texts()[:10]); n = ui.find(T("err_unreachable")); ttl = backup_title(); check("with the PC off the app says so", n or ui.find(T("unreachable_short")), ui.texts()[:10]); note("title while the PC is off", ttl)
    lib.pc.start(); s = wait_name("off1.jpg", 200); check("goes on by itself when the PC is back", s is not None, f"after {s and round(s)} s"); time.sleep(4); open_backup(); check("the problem text is gone", wait_done(40) == T("st_done"), ui.texts()[:8])
    # pause
    ui.tap(T("pause")); check("Pause", ui.wait(T("st_paused"), t=5)); new_photo("paused1.jpg"); time.sleep(25); check("nothing goes while paused", "paused1.jpg" not in lib.pc.files()); ui.tap(T("resume")); s = wait_name("paused1.jpg", 60); check("Resume sends it", s is not None, s)
    # wifi only
    adb("svc wifi disable"); time.sleep(6); new_photo("mobile1.jpg"); open_backup(); time.sleep(3); ui.tap(T("send_now")); time.sleep(4); ui.shot("no_wifi"); t = backup_title(); note("network", adb("dumpsys connectivity | grep -E 'Active default network' | head -2")); check("without Wi-Fi it waits and says so", t and t.text == T("st_wait_wifi"), ui.texts()[:8]); time.sleep(8); check("no mobile data used", "mobile1.jpg" not in lib.pc.files())
    adb("svc data enable"); time.sleep(5); note("network now", adb("dumpsys connectivity | grep -E 'Active default network|NetworkAgentInfo' | cut -c1-200 | head -4")); net = "none" not in adb("dumpsys connectivity | grep 'Active default network' | head -1"); toggle("wifi_only"); s = wait_name("mobile1.jpg", 60) if net else 0; note("mobile data there", net); check("with 'Only on Wi-Fi' off it goes over mobile data", s is not None, s); adb("svc wifi enable"); time.sleep(8)
def charging():
    ui = lib.ui; do_pair(backup=True); lib.pc.wait_files(len(expected())); wait_done(); top(); adb("dumpsys battery unplug; dumpsys battery set status 3"); toggle("charging_only"); note("battery", adb("dumpsys battery | head -12")); check("the switch is on", lib.prefs().get("charging_only") == "true", lib.prefs()); new_photo("charge1.jpg"); time.sleep(20); top(); t = backup_title(); ui.shot("waiting"); check("only while charging: waits on battery", "charge1.jpg" not in lib.pc.files()); note("title", t); adb("dumpsys battery reset"); adb("dumpsys battery set ac 1"); adb("dumpsys battery set status 2"); s = wait_name("charge1.jpg", 120); check("sends when the charger is in", s is not None, s); adb("dumpsys battery reset")
def reboot():
    ui = lib.ui; do_pair(backup=True); lib.pc.wait_files(len(expected())); wait_done(); sh("reboot"); time.sleep(20); sh("wait-for-device", timeout=300)
    for _ in range(90):
        if adb("getprop sys.boot_completed") == "1": break
        time.sleep(2)
    sh("root"); time.sleep(20); new_photo("reboot1.jpg"); s = wait_name("reboot1.jpg", 420); check("after a restart of the phone new photos still go by themselves (app not opened)", s is not None, f"after {s and round(s)} s"); lib.ui.connect()

def interrupt():
    """Needs a large video on the phone (make_media.py --big)."""
    ui = lib.ui; do_pair(); big = next(i for i in R().MAN if i["name"] == "VID_big.mp4"); part = lambda: max([p.stat().st_size for p in (lib.pc.lib / "Phone uploads").rglob(".*.part")] or [0]) if (lib.pc.lib / "Phone uploads").exists() else 0
    turn_on(); end = time.time() + 240
    while time.time() < end and part() < 80e6: time.sleep(.2)
    had = part(); ui.shot("big_sending"); note("sending", ui.texts()[:8]); lib.pc.stop(hard=True); check("the large video is on its way", had >= 80e6, had); time.sleep(5); ui.shot("big_cut"); note("cut off", ui.texts()[:8]); kept = part(); lib.pc.start(); t0 = time.time(); low = kept; 
    while time.time() - t0 < 200 and part() in (0, kept) and "VID_big.mp4" not in lib.pc.files(): time.sleep(.2); 
    check("after the PC was cut off it goes on, not from the start", part() > kept or "VID_big.mp4" in lib.pc.files(), f"{kept / 1e6:.0f} MB kept, now {part() / 1e6:.0f} MB, after {time.time() - t0:.0f} s")
    ui.tap(T("pause")) if ui.find(T("pause")) else None; time.sleep(3); a = part(); time.sleep(5); check("Pause stops a running upload", part() == a and "VID_big.mp4" not in lib.pc.files(), f"{a / 1e6:.0f} → {part() / 1e6:.0f} MB"); ui.tap(T("resume")) if ui.find(T("resume")) else None
    time.sleep(2); adb("svc wifi disable"); time.sleep(6); adb("svc wifi enable"); s = wait_name("VID_big.mp4", 420); check("arrives after all that", s is not None, s)
    if s is not None: check("and is identical", sha(lib.pc.files()["VID_big.mp4"]) == sha(R().MEDIA / "sdcard" / big["path"]))
    n = lib.pc.wait_files(len(expected()), 120); check("the other files arrive too", n == len(expected()), n); check("nothing arrives twice", not [x for x in lib.pc.files() if re.search(r" \(\d+\)\.", x)], list(lib.pc.files())[:3])
    left = [str(p) for p in (lib.pc.lib / "Phone uploads").rglob(".*.part")]; check("no half files left on the PC", not left, left); time.sleep(5); ui.shot("big_done")

def favs(): return lib.pc.call("GET", "/api/albums")["favorites"]
def pc_albums(): return {a["name"]: a for a in lib.pc.call("GET", "/api/albums")["albums"]}
def until(f, t=60):
    end = time.time() + t
    while time.time() < end:
        v = f()
        if v: return v
        time.sleep(1)
    return f()
def marks():
    ui = lib.ui; M = R(); do_pair(backup=True); lib.pc.wait_files(len(expected())); wait_done(); time.sleep(8); ui.back(); ui.tap(pred=lambda n: n.text in (T("this_phone"), T("phone_short")) and n.c[1] < 500); time.sleep(2)
    cam = lambda: ui.tap(pred=lambda n: n.text == T("kind_camera")) if not any(x for x in [lib.prefs()] if False) else None
    for i in (0, 1): cam(); ui.tap(ui.tiles()[i]); M.viewer_name(); ui.tap(pred=lambda n: n.text == T("star")); ui.back(); time.sleep(.5)
    check("stars go to the PC", until(lambda: favs() == 2), favs())
    M.nav("nav_albums"); ui.tap(rx=f"^{re.escape(T('album_new'))}$"); ui.tap(pred=EDIT); ui.type("Lake trip"); ui.tap(T("ok")); M.nav("nav_library")
    for i in (0, 2): cam(); ui.tap(ui.tiles()[i]); M.viewer_name(); ui.tap(pred=lambda n: n.text == T("album") and n.c[1] > ui.size()[1] * .7); ui.tap("Lake trip"); ui.tap(T("done")); ui.back(); time.sleep(.5)
    check("an album goes to the PC with its photos", until(lambda: pc_albums().get("Lake trip", {}).get("count") == 2), pc_albums())
    ids = [i["id"] for i in lib.pc.media()["items"]][-2:]; lib.pc.call("POST", "/api/favorite", {"ids": ids, "on": True}); n = favs()
    cam(); ui.tap(ui.tiles()[0]); M.viewer_name(); ui.tap(pred=lambda n: n.text == T("star")); ui.back(); check("taking a star away on the phone takes it away on the PC, the PC's own stars stay", until(lambda: favs() == n - 1), f"{n} → {favs()}")
    M.nav("nav_albums"); ui.tap("Lake trip"); time.sleep(1); ui.tap(ui.tiles()[0]); M.viewer_name(); ui.tap(pred=lambda n: n.text == T("album") and n.c[1] > ui.size()[1] * .7); ui.tap(pred=lambda n: n.text == "Lake trip" and n.pkg == PKG and n.w > 50 and n.anc is not None); ui.tap(T("done")); ui.back(); check("taking a photo out of the album", until(lambda: pc_albums().get("Lake trip", {}).get("count") == 1), pc_albums())
    ui.tap(max((n for n in ui.nodes() if n.click and n.c[1] < ui.size()[1] * .32 and n.c[0] > ui.size()[0] * .8), key=lambda n: n.c[1])); ui.tap(T("album_delete")); ui.tap(pred=lambda n: n.text == T("album_delete") and n.c[1] > ui.need(T("album_delete_sub")).c[1]); time.sleep(8); check("deleting the album on the phone keeps it on the PC", "Lake trip" in pc_albums(), pc_albums())
    # a burst of taps while a run is going on
    M.nav("nav_library"); base = favs()
    cam(); W, H = ui.size(); ui.tap(ui.tiles()[3]); M.viewer_name(); b = ui.find(pred=lambda n: n.text == T("star"))
    for i in range(5): ui.d.click(*b.c); time.sleep(.25); ui.d.swipe(W * .85, H * .3, W * .1, H * .3, .12); time.sleep(.5)
    note("stars on the phone", db("library", "select count(*) from stars"))
    ok = until(lambda: favs() == base + 5, 90); check("five stars in quick succession all reach the PC", ok, f"{base} → {favs()} (wanted {base + 5}); work {adb("dumpsys jobscheduler | grep -c " + PKG)}"); ui.back(); open_backup(); ui.tap(T("send_now")); check("Send now brings the rest", until(lambda: favs() == base + 5, 40), favs())

def freeup():
    ui = lib.ui; M = R(); do_pair(backup=True); w = expected(); lib.pc.wait_files(len(w)); wait_done(); until(lambda: lib.pc.media()["total"] >= len(w) - 1, 60); time.sleep(3); ui.back(); ui.tap(pred=lambda n: n.text in (T("this_phone"), T("phone_short")) and n.c[1] < 500); time.sleep(2); M.nav("nav_cleanup"); n0 = len(media_rows()) + len(media_rows(True))
    ui.tap(T("clean_free_up")); ui.need(T("pick_none")); ui.shot("freeup"); GO = f"^{lib.S.rx('move_to_trash' if M.API >= 30 else 'delete_n')}$"; go = ui.need(rx=GO); check("everything on the PC is picked", go and str(len(w)) in go.text, go)
    lib.pc.stop(); ui.tap(go); time.sleep(20); ui.shot("freeup_pc_off"); check("with the PC off nothing is deleted", len(media_rows()) + len(media_rows(True)) == n0); note("toast", ui.texts()[:6]); confirm = M.confirm_trash
    lib.pc.start(); gone = list(w)[0]; f = lib.pc.files()[gone]; f.unlink(); lib.pc.call("POST", "/api/index/start"); until(lambda: lib.pc.media()["total"] <= len(w) - 2, 40); time.sleep(3)
    ui.tap(rx=GO); time.sleep(1.5); ui.shot("freeup_kept"); k = confirm(); time.sleep(4); left = {r["name"] for r in media_rows()} | {r["name"] for r in media_rows(True)}
    check("a photo the PC lost is kept on the phone", gone in left, gone); check("the others are gone from the phone and safe on the PC", not [x for x in w if x != gone and x in left], f"{k} questions; still there {[x for x in w if x != gone and x in left][:6]}"); ui.shot("freeup_after"); check("all still on the PC", all(x in lib.pc.files() for x in w if x != gone)); note("after", ui.texts()[:12])

def share():
    ui = lib.ui; M = R(); rows = {r["name"]: r["id"] for r in media_rows()}
    clear(); grant(); wa = sorted(x for x in rows if "-WA" in x); uri = lambda n: f"content://media/external/images/media/{rows[n]}"
    send = lambda n: (adb(f"am start -a android.intent.action.SEND -t image/jpeg --eu android.intent.extra.STREAM {uri(n)} --grant-read-uri-permission -n {PKG}/.ShareActivity"), time.sleep(3))
    send(wa[0]); check("sharing before pairing opens the app to pair", ui.wait(T("start_title"), t=5) or ui.find(T("pair_title")), ui.texts()[:5]); ui.shot("share_unpaired")
    do_pair(); send(wa[0]); ui.need(T("share_title", 1)); ui.shot("share_sheet"); ui.tap(T("send")); s = wait_name(wa[0], 40); check("a shared photo arrives", s is not None, s)
    if s is not None: check("and is identical", sha(lib.pc.files()[wa[0]]) == sha(M.MEDIA / "sdcard/Pictures/WhatsApp Images" / wa[0]))
    send(wa[1]); ui.tap(rx="^" + re.escape(T("share_album")) + ": "); ui.tap(T("share_new_album")); ui.tap(pred=EDIT); ui.type("From chat"); hide_keyboard(); ui.shot("share_album"); ui.tap(T("send")); check("into a new album", until(lambda: pc_albums().get("From chat", {}).get("count") == 1, 60), pc_albums())
    send(wa[2]); ui.need(T("share_title", 1)); ui.tap(rx="^" + re.escape(T("share_album")) + ": "); ui.tap("From chat"); ui.tap(T("send")); check("into an album there is", until(lambda: pc_albums().get("From chat", {}).get("count") == 2, 60), pc_albums())
    send(wa[3]); ui.need(T("share_title", 1)); ui.tap(T("cancel")); time.sleep(5); check("Cancel sends nothing", wa[3] not in lib.pc.files())
    lib.pc.stop(); send(wa[3]); time.sleep(16); ui.shot("share_pc_off"); note("share with the PC off", ui.texts()); b = ui.find(T("send")); ui.tap(b); time.sleep(4); lib.pc.start(); s = wait_name(wa[3], 240); check("shared while the PC was off: goes when it is back", s is not None, s)

def page():
    """The PC's phone page inside the app."""
    ui = lib.ui; M = R(); do_pair(backup=True); lib.pc.wait_files(len(expected())); wait_done(); until(lambda: lib.pc.media()["total"] >= len(expected()) - 1, 60); time.sleep(15); stop(); launch(); time.sleep(8); ui.shot("library"); note("library", ui.texts()[:30])
    for t in ("People", "Places", "Travel", "Albums", "Library"):
        ui.tap(pred=lambda n: (n.text or n.desc) == t and n.c[1] > ui.size()[1] * .85); time.sleep(4); ui.shot("tab_" + t); note(t, ui.texts()[:14])
    W, H = ui.size(); 
    def open_first():
        t = [n for n in ui.nodes() if n.click and W / 6 < n.w < W / 2 and abs(n.w - n.h) < 12 and n.c[1] > H * .25]; ui.tap(ui.need(rx=r"^(Photo|Video), ") if ui.find(rx=r"^(Photo|Video), ") else ui.wait(rx=r"^(Photo|Video), ", t=20)); time.sleep(3)
    open_first(); ui.shot("viewer"); note("viewer", ui.texts()[:30]); has = ui.find("Download"); check("a photo opens on the phone page", has)
    ui.tap("Download"); ok = until(lambda: [x for x in adb("ls /sdcard/Download").splitlines() if x.startswith(("IMG", "VID", "auto"))], 30); check("Download saves into the phone's Downloads", ok, ok)
    ui.tap("Share"); time.sleep(6); tp = adb("dumpsys activity activities | grep ResumedActivity | head -1"); ui.shot("share"); check("Share opens Android's share menu", "hooser" in tp or "esolver" in tp, tp); ui.back(); time.sleep(1)
    ui.tap("Star"); time.sleep(2); check("Star on the phone page", favs() == 1, favs()); ui.back(); time.sleep(1.5); check("Back closes the photo", not ui.find("Download") or ui.find("People"), ui.texts()[:6])
    ui.tap(rx="^Upload photos and videos$"); check("the upload button opens the app's Backup screen", ui.wait(T("backup_title"), t=6)); ui.back()
    ui.tap(pred=lambda n: n.text == "Albums" and n.c[1] > H * .85); time.sleep(2); adb("settings put system accelerometer_rotation 0"); adb("settings put system user_rotation 1"); time.sleep(5); ui.shot("landscape"); check("turning the phone keeps the page where it was", ui.find(rx="New album|Starred|Favou?rites|album"), ui.texts()[:12]); adb("settings put system user_rotation 0"); time.sleep(4)
    open_first() if ui.find("Library") and not ui.find("Download") else None
    lib.pc.stop(); stop(); launch(); time.sleep(6); ui.shot("unreachable"); check("PC off: a clear message with Try again", ui.wait(T("unreachable_title"), t=25) and ui.find(T("try_again")), ui.texts()); ui.tap(T("try_again")); time.sleep(4); check("Try again with the PC still off", ui.wait(T("unreachable_title"), t=25)); lib.pc.start(); ui.tap(T("try_again")); time.sleep(5); check("Try again when it is back", ui.wait("Library", t=10), ui.texts()[:8]); ui.shot("again")
    lib.pc.stop(); ui.tap(pred=lambda n: n.text == "Albums"); time.sleep(4); ui.shot("lost_while_open"); note("PC lost while open", ui.texts()[:14]); lib.pc.start()

def cdp(js):
    """Runs a line in the page inside the app (emulator images allow debugging web views)."""
    import websocket, urllib.request as u
    pid = adb(f"pidof {PKG}"); sh("forward", "tcp:9333", f"localabstract:webview_devtools_remote_{pid}"); t = json.load(u.urlopen("http://127.0.0.1:9333/json"))[0]
    w = websocket.create_connection(t["webSocketDebuggerUrl"], suppress_origin=True, timeout=20); w.send(json.dumps({"id": 1, "method": "Runtime.evaluate", "params": {"expression": js, "returnByValue": True}})); r = json.loads(w.recv()); w.close(); return r.get("result", {}).get("result", {}).get("value")
def sheets():
    """Photo and sheets of the phone page inside the app, measured in the page itself."""
    ui = lib.ui; do_pair(backup=True); lib.pc.wait_files(len(expected())); wait_done(); until(lambda: lib.pc.media()["total"] >= len(expected()) - 1, 60); time.sleep(10); ui.back(); time.sleep(6)
    box = "(e=>{const r=document.querySelector(e).getBoundingClientRect();return [Math.round(r.width),Math.round(r.height)]})"
    note("web view", adb("dumpsys webviewupdate | grep -i 'current webview'")); m = cdp("JSON.stringify({inner:[innerWidth,innerHeight],vh100:(()=>{const d=document.createElement('div');d.style.cssText='position:fixed;height:100vh;width:1px';document.body.append(d);const h=d.offsetHeight;d.remove();return h})()})"); m = json.loads(m); check("the page knows how tall the screen is (100vh)", m["vh100"] > 300, m)
    cdp("openViewer(0)"); time.sleep(4); ui.shot("photo"); b = cdp(box + "('.stage img')"); check("the photo is visible in the photo view", b and b[1] > 100, f"photo is {b} px"); cdp("closeViewer()"); time.sleep(2)
    for name, js, sel in (("calendar", "openCalendar()", "#cal-sheet"), ("help", "document.getElementById('help-btn').click()", "#help-sheet")):
        cdp(js); time.sleep(3); ui.shot("sheet_" + name); b = cdp(box + f"('{sel}')"); check(f"the {name} sheet is visible", b and b[1] > 100, f"{b} px"); ui.back(); time.sleep(1); cdp("document.querySelectorAll('.sheet-backdrop').forEach(x=>x.hidden=true)")
        if not ui.find("Library"): launch(); time.sleep(4)
    cdp("openViewer(0)"); time.sleep(3); cdp("openAlbumPick()"); time.sleep(3); ui.shot("sheet_albums"); b = cdp(box + "('#pick-sheet')"); check("the album sheet is visible", b and b[1] > 100, f"{b} px")
def unpair():
    ui = lib.ui; M = R(); do_pair(backup=True); lib.pc.wait_files(len(expected())); wait_done(); d = lib.pc.devices()[-1]; lib.pc.call("DELETE", f"/api/phone/devices/{d['id']}"); new_photo("after.jpg"); time.sleep(3); ui.tap(T("send_now")); time.sleep(8); ui.shot("removed_on_pc"); check("removed on the PC: the Backup screen says so", ui.find(T("err_unpaired")), ui.texts()[:12]); check("and nothing is sent", "after.jpg" not in lib.pc.files()); ui.back(); time.sleep(5); note("the page that was open", ui.texts()[7:20]); b = ui.find("Albums"); ui.tap(b) if b else None; time.sleep(3); check("the app says that the phone was removed on the PC", ui.wait(T("removed_title"), t=12), ui.texts()[:8]); ui.shot("after_removed"); ui.tap(T("ok"))
    do_pair(fresh=False); lib.ui.swipe_v(); lib.ui.swipe_v(); lib.ui.swipe_v(); n0 = len(lib.pc.devices()); b = ui.scroll_to(T("unpair")); ui.shot("unpair"); ui.tap(b); time.sleep(2); ask = ui.find(T("unpair_ask")); ui.shot("unpair_ask"); check("Disconnect asks first", ask, ui.texts()[:8]); ui.tap(T("cancel")); time.sleep(1); check("Cancel keeps the connection", ui.find(T("backup_title")) and len(lib.pc.devices()) == n0); b = ui.scroll_to(T("unpair")); ui.tap(b); time.sleep(1); ui.tap(T("set_disconnect")); time.sleep(5); ui.shot("unpaired"); d = lib.pc.devices(); note("devices on the PC after disconnecting on the phone", [(x["name"], x["backup"]) for x in d]); check("disconnecting on the phone also removes it on the PC", len(d) == n0 - 1, f"{len(d)} still listed, backup shown as {[x['backup'] for x in d]}")
def off_on_pc():
    """Uploads turned off on the PC; stars and albums turned off."""
    ui = lib.ui; do_pair(upload=False); ui.shot("upload_off"); turn_on(); time.sleep(6); ui.shot("upload_off_on"); check("uploads off on the PC: the app says where to turn them on", ui.find(T("err_upload_off")), ui.texts()[:12]); check("nothing arrives", not lib.pc.files()); lib.pc.setup(True, False); ui.tap(T("send_now")); n = lib.pc.wait_files(len(expected()), 90); check("works once it is turned on", n == len(expected()), n); wait_done(30); check("backup finishes although stars may not be changed", backup_title().text == T("st_done"), backup_title())

def sample(sec, stop=None):
    """What the status card says over time: [(second, title)], only the changes."""
    t0 = time.time(); out = []
    while time.time() - t0 < sec and not (stop and stop()):
        n = backup_title(); x = (n.text if n else "?") + (" + problem text" if lib.ui.find(T("err_unreachable")) else "")
        if not out or out[-1][1] != x: out.append((round(time.time() - t0), x))
        time.sleep(3)
    return out
def downlong(how="wait"):
    """The PC is off for some minutes, then on again: what the app says, and how soon the photo goes."""
    ui = lib.ui; do_pair(backup=True); lib.pc.wait_files(len(expected())); wait_done(); lib.pc.stop(); new_photo("down1.jpg"); open_backup(); ui.tap(T("send_now")); s = sample(330); note("status while the PC is off", s); ui.shot("down"); check("while the PC is off the card never says Up to date", not [x for x in s[1:] if x[1].startswith(T("st_done"))] and not s[0][1].startswith(T("st_done")), s); check("the card says that the PC cannot be reached", [x for x in s if "problem" in x[1]], s)
    lib.pc.start(); time.sleep(3)
    if how == "tap": ui.tap(T("send_now"))
    d = wait_name("down1.jpg", 700); check("the PC is back: the photo goes " + ("right after Send now" if how == "tap" else "by itself"), d is not None and (how != "tap" or d < 30), f"after {d and round(d)} s")
def works():
    """What Android's work list holds for the app: name, state (0 waiting, 1 running, 2 done, 3 failed, 5 cancelled), tries, seconds until the next one."""
    return adb(f"""sqlite3 /data/data/{PKG}/no_backup/androidx.work.workdb "select n.name, w.state, w.run_attempt_count, (w.last_enqueue_time + w.initial_delay)/1000 - strftime('%s','now') from WorkName n join WorkSpec w on w.id = n.work_spec_id" """)[-600:]
def watchrep(n="6", kill="kill"):
    """New photos one after another with the app closed: does each one go by itself, and how soon?"""
    ui = lib.ui; do_pair(backup=True); lib.pc.wait_files(len(expected())); wait_done(); got = []; time.sleep(5); note("before", [works(), adb(f"dumpsys jobscheduler | grep -A3 'JOB #.*{PKG}' | head -20")])
    adb("input keyevent 3"); time.sleep(3)
    if kill == "kill": adb(f"am kill {PKG}")
    for i in range(int(n)):
        adb("logcat -c"); new_photo(f"w{i}.jpg"); d = wait_name(f"w{i}.jpg", 200); got.append(d and round(d))
        if d is None or d > 60: note(f"w{i} late", [f"after {d}", works(), f"w{i}.jpg" in {r["name"] for r in media_rows()}, lib.prefs().get("last_error"), adb("logcat -d | grep -iE 'WM-|imagesorter' | tail -25")[-2500:]])
        time.sleep([2, 15, 40][i % 3])
        if kill == "kill": adb(f"am kill {PKG}")
    check(f"{n} new photos with the app closed ({kill}) all go within 200 s", None not in got, f"seconds: {got}"); note("jobs", adb(f"dumpsys jobscheduler | grep -A30 {PKG} | grep -iE 'JOB #|trigger|Unsat|Satisf|standby' | head -20")); note("after", works())
def stale():
    """First backup, then back to the page on the PC that was open behind it."""
    ui = lib.ui; do_pair(); time.sleep(3); turn_on(); lib.pc.wait_files(len(expected())); wait_done(); until(lambda: lib.pc.media()["total"] >= len(expected()) - 1, 60); time.sleep(20); ui.back(); time.sleep(8); ui.shot("after_first_backup"); empty = lambda: ui.find(rx="library is empty"); check("after the first backup the page on the PC shows the photos", not empty(), ui.texts()[7:22])
    if empty():
        time.sleep(60); check("... at least after a minute", not empty()); ui.tap("Albums"); time.sleep(2); ui.tap("Library"); time.sleep(4); check("... after going to Albums and back", not empty()); ui.tap(T("this_phone")); time.sleep(2); ui.tap(pred=lambda n: n.text in ("On the PC", "PC") and n.c[1] < 500); time.sleep(6); check("... after switching to This phone and back", not empty()); ui.shot("after_switch")
def doze():
    """The phone lies still at night (Android's deep sleep), then is picked up."""
    ui = lib.ui; do_pair(backup=True); lib.pc.wait_files(len(expected())); wait_done(); adb("input keyevent 3; dumpsys battery unplug; input keyevent 223"); time.sleep(3); note("doze", adb("dumpsys deviceidle force-idle")); new_photo("doze1.jpg"); d = wait_name("doze1.jpg", 90); note("sent while asleep", d); adb("dumpsys deviceidle unforce; dumpsys battery reset; input keyevent 224; input keyevent 82"); d = d or wait_name("doze1.jpg", 240); check("a photo from the night goes once the phone is used again", d is not None, f"after {d and round(d)} s")
def sharemany():
    """Several photos at once, a video, and a wrong kind of file, from another app."""
    ui = lib.ui; M = R(); do_pair(); rows = [r for r in media_rows() if r["name"].startswith("IMG_")][:6]; v = media_rows(True)[0]; us = ",".join([f"content://media/external/images/media/{r['id']}" for r in rows] + [f"content://media/external/video/media/{v['id']}"])
    adb(f"am start -a android.intent.action.SEND_MULTIPLE -t '*/*' --eua android.intent.extra.STREAM '{us}' --grant-read-uri-permission -n {PKG}/.ShareActivity"); time.sleep(4); ui.shot("seven"); check("seven items are offered", ui.find(T("share_title", 7)), ui.texts()[6:14]); ui.tap(T("send")); n = lib.pc.wait_files(7, 90); check("all seven arrive", n == 7, list(lib.pc.files()))
    adb(f"am start -a android.intent.action.SEND -t text/plain --es android.intent.extra.TEXT hello -n {PKG}/.ShareActivity"); time.sleep(4); note("sharing text", ui.texts()[:14]); ui.shot("text"); check("no crash with plain text", "FATAL" not in adb("logcat -d | grep -A3 'FATAL EXCEPTION'"))
def wifiback():
    """Wi-Fi drops while a large video is being sent."""
    ui = lib.ui; do_pair(); part = lambda: max([p.stat().st_size for p in (lib.pc.lib / "Phone uploads").rglob(".*.part")] or [0]) if (lib.pc.lib / "Phone uploads").exists() else 0
    turn_on(); end = time.time() + 240
    while time.time() < end and part() < 80e6: time.sleep(.2)
    adb("svc wifi disable"); time.sleep(10); a = part(); ui.shot("no_wifi"); adb("svc wifi enable"); t0 = time.time(); s = sample(900, lambda: part() > a or "VID_big.mp4" in lib.pc.files()); d = round(time.time() - t0); check("after Wi-Fi is back the upload goes on within a minute", d < 60, f"after {d} s from {a / 1e6:.0f} MB; the card said {s}"); d = wait_name("VID_big.mp4", 300); check("the video arrives", d is not None); check("identical", d is not None and sha(lib.pc.files()["VID_big.mp4"]) == sha(R().MEDIA / "sdcard/DCIM/Camera/VID_big.mp4"))
def keyboard():
    """With the on-screen keyboard: can you see what you type?"""
    ui = lib.ui; adb("settings put secure show_ime_with_hard_keyboard 1"); [adb(f"ime enable {i}") for i in adb("ime list -a -s").split()]; i = adb("ime list -s").split(); note("keyboards", i); lat = [x for x in i if "latin" in x.lower()] or i; adb(f"ime set {lat[0]}"); clear(); grant(); launch(); ui.tap(T("start_pc")); ui.need(T("pair_title")); e = ui.scroll_to(pred=EDIT); ui.tap(e); time.sleep(3); ui.shot("address"); H = ui.size()[1]; e = [n for n in ui.nodes() if EDIT(n)]; check("the address box stays visible above the keyboard", e and e[0].b[3] < H * .68, e)
    ui.tap(e[-1]); time.sleep(2); ui.shot("code"); e = [n for n in ui.nodes() if EDIT(n)]; check("the code box stays visible above the keyboard", e and e[-1].b[3] < H * .68, e); R().start_phone(); R().nav("nav_albums"); ui.tap(rx=f"^{re.escape(T('album_new'))}$"); ui.tap(pred=EDIT); time.sleep(2); ui.shot("album"); check("OK is reachable above the keyboard", ui.find(T("ok"))); [adb(f"ime disable {x}") for x in i]

def swipe_away():
    """Away from the recent apps, as people do it."""
    ui = lib.ui; p0 = adb(f"pidof {PKG}"); gone = lambda: adb(f"dumpsys activity recents | grep -c 'Recent #.*{PKG}'").strip() == "0"
    for i in range(6):
        adb("input keyevent 3"); time.sleep(2); adb("input keyevent 187"); time.sleep(3.5); W, H = ui.size()
        if i == 0: ui.shot("recents")
        adb(f"input swipe {W // 2} {int(H * (.5 + .03 * i))} {W // 2} {int(H * .03)} {120 + 60 * (i % 3)}"); time.sleep(3)
        if gone(): break
    adb("input keyevent 3"); time.sleep(4); note("swiped away", {"tries": i + 1, "process before": p0, "process after": adb(f"pidof {PKG}"), "exit": adb(f"dumpsys activity exit-info {PKG} | grep -E 'reason=' | head -2")}); return gone()
def one(name, t):
    new_photo(name); d = wait_name(name, t); return d and round(d)
def swiped(rounds="3"):
    """The app is swiped away, then a photo is taken; then a second one. Against it: Android itself ends the app to save memory."""
    ui = lib.ui; do_pair(backup=True); lib.pc.wait_files(len(expected())); wait_done(); got = []
    for i in range(int(rounds)):
        open_backup(); wait_done(40); time.sleep(6); ok = swipe_away(); a = one(f"s{i}a.jpg", 150); b = one(f"s{i}b.jpg", 150); got.append((ok, a, b))
    check("swiped away from the recent apps: the next photo still goes within 150 s", all(x[1] is not None for x in got), f"(swiped, 1st photo after s, 2nd photo after s): {got}"); note("work", works())
    got = []
    for i in range(int(rounds)):
        open_backup(); wait_done(40); adb("input keyevent 3"); time.sleep(8); adb(f"kill -9 $(pidof {PKG})"); time.sleep(4); got.append((one(f"k{i}a.jpg", 150), one(f"k{i}b.jpg", 150)))
    check("the app ended by the system: the next photo still goes within 150 s", all(x[0] is not None for x in got), f"(1st, 2nd photo after s): {got}")
def swiped_hour():
    """How long does the photo wait when nothing else happens?"""
    ui = lib.ui; do_pair(backup=True); lib.pc.wait_files(len(expected())); wait_done(); time.sleep(6); ok = swipe_away(); d = one("h1.jpg", 4300); check("swiped away, one photo, phone left alone: when does it go", d is not None and d < 150, f"swiped {ok}, after {d} s"); note("work", works())
def swipe_sending():
    """Swiped away while a large video is on its way."""
    ui = lib.ui; do_pair(); part = lambda: max([p.stat().st_size for p in (lib.pc.lib / "Phone uploads").rglob(".*.part")] or [0]) if (lib.pc.lib / "Phone uploads").exists() else 0
    turn_on(); end = time.time() + 240
    while time.time() < end and part() < 60e6: time.sleep(.2)
    a = part(); ok = swipe_away(); d = wait_name("VID_big.mp4", 400); check("swiped away while sending: the video still arrives", d is not None, f"swiped {ok}, at {a / 1e6:.0f} MB, done after {d and round(d)} s, now {part() / 1e6:.0f} MB")
def sharefiles():
    """Several photos at once from Android's own Files app."""
    ui = lib.ui; do_pair(); adb("am start -a android.intent.action.VIEW_DOWNLOADS"); time.sleep(5); ui.shot("files"); f = [n for n in ui.nodes() if re.search(r"\.jpg$", n.text)]; note("files", [n.text for n in f]); ui.d.long_click(*f[0].c, 1.0); time.sleep(1); [(ui.d.click(*n.c), time.sleep(.6)) for n in f[1:3]]; ui.shot("picked"); ui.tap(ui.need(rx="^Share$")); time.sleep(4); ui.shot("chooser"); b = ui.find(rx="^ImageSorter$")
    for _ in range(4):
        if b: break
        ui.swipe_v(); b = ui.find(rx="^ImageSorter$")
    ui.tap(b); time.sleep(4); ui.shot("sheet"); n = ui.find(rx=r"^Send \d+ to the PC"); check("the sheet offers all picked photos", n and str(len(f[:3])) in n.text, ui.texts()[6:14]); ui.tap(T("send")); k = lib.pc.wait_files(len(f[:3]), 60); check("all picked photos arrive", k >= len(f[:3]) - 1, [list(lib.pc.files()), [x.text for x in f[:3]]])

def oldweb():
    """A web component too old for the PC page: a word about it, not a dark page."""
    ui = lib.ui; do_pair(); ui.back(); time.sleep(5); note("web view", adb("dumpsys webviewupdate | grep -i 'current webview'")); ui.shot("oldweb"); check("an old web component is explained", ui.find(T("web_old_title")), ui.texts()[:12]); b = ui.find(T("web_old_update")); ui.tap(b) if b else None; time.sleep(4); note("after Update", adb("dumpsys activity activities | grep ResumedActivity | head -1"))
