"""Screens in every language and text size, updates, thousands of photos, random taps."""
import json, os, re, time
from pathlib import Path
import lib
from lib import *
from pcsc import *
import pcsc

def set_language(l):
    lib.set_lang(l)
    tag = {"en": "en-US", "de": "de-DE", "fr": "fr-FR", "es": "es-ES", "it": "it-IT", "nl": "nl-NL"}.get(l, l)
    if lib.sdk() >= 33: adb(f"cmd locale set-app-locales {PKG} --user 0 --locales {tag}")
    else: adb(f"settings put system system_locales {tag}"); adb(f"setprop persist.sys.locale {tag}; stop; start"); time.sleep(40); lib.ui.connect()
    time.sleep(1)
def cut(where):
    """Words that end in … or run out of the screen, as far as the accessibility tree shows it."""
    W, H = lib.ui.size()
    for n in lib.ui.nodes():
        if n.pkg == PKG and n.text and (n.b[0] < 0 or n.b[2] > W + 1): check(f"{where}: text inside the screen", False, n)
def layouts(lang="en", scale="1.0", paired="pc"):
    """One picture of every screen."""
    ui = lib.ui; M = pcsc.R(); tag = f"{lang}_{scale}"; clear(); grant(); set_language(lang); adb(f"settings put system font_scale {scale}"); time.sleep(3)
    def snap(n): ui.shot(f"L_{tag}_{n}"); cut(n)
    def home(): launch(); ui.tap(pred=lambda n: n.text in (T("this_phone"), T("phone_short")) and n.c[1] < 500) if ui.find(T("settings")) else None
    launch(); ui.need(T("start_title")); snap("01start"); ui.swipe_v(); ui.swipe_v(); snap("01start_b"); b = ui.scroll_to(T("start_phone"), up=True); ui.tap(b); ui.need(T("nav_cleanup"), t=15); time.sleep(3); snap("02library")
    M.nav("nav_places"); time.sleep(5); snap("03places"); M.nav("nav_albums"); time.sleep(1); snap("04albums"); ui.tap(rx=f"^{re.escape(T('album_new'))}$"); ui.tap(pred=EDIT); ui.type("Lindau"); snap("05dialog"); ui.tap(T("ok")); M.nav("nav_cleanup"); time.sleep(5); snap("06cleanup"); ui.swipe_v(); ui.swipe_v(); snap("06cleanup_b")
    b = ui.scroll_to(T("review"), up=True)
    if b: ui.tap(b); time.sleep(1); ui.tap(T("pick_all")) if ui.find(T("pick_all")) else None; snap("07review"); ui.back()
    M.nav("nav_library"); time.sleep(1); t = ui.tiles()
    if not t: ui.swipe_v(part=.2); t = ui.tiles()
    ui.tap(t[0]); time.sleep(2); snap("08viewer"); ui.tap(pred=lambda n: n.text == T("album") and n.c[1] > ui.size()[1] * .5) if ui.find(T("album")) else None; time.sleep(1); snap("09albumdialog"); ui.tap(T("done")) if ui.find(T("done")) else None; ui.back()
    ui.tap(T("settings")); time.sleep(1); snap("10settings"); ui.swipe_v(); ui.swipe_v(); snap("10settings_b"); b = ui.scroll_to(T("open"), up=True); ui.tap(b) if b else None; time.sleep(1); snap("11how"); ui.swipe_v(); ui.swipe_v(); snap("11how_b"); ui.back(); ui.back()
    if paired != "pc": return
    ui.tap(pred=lambda n: n.text in (T("pc_short"), T("pc_name")) and n.c[1] < 500); ui.need(T("pair_title"), t=8); snap("12pair"); ui.swipe_v(); ui.swipe_v(); snap("12pair_b")
    lib.pc.setup(); ui.scroll_to(pred=EDIT); type_pair(ADDR, lib.pc.code()); ui.need(T("backup_title"), t=20); snap("13backup_off"); turn_on(); time.sleep(20); top(); snap("14backup"); ui.swipe_v(); snap("14backup_b"); ui.swipe_v(); ui.swipe_v(); snap("14backup_c"); ui.back(); time.sleep(6); snap("15page"); 
    ui.tap(T("settings")); time.sleep(1); snap("16settings_paired"); ui.back(); ui.tap(pred=lambda n: n.text in (T("this_phone"), T("phone_short")) and n.c[1] < 500); time.sleep(2); M.nav("nav_cleanup"); time.sleep(4); snap("17cleanup_paired"); M.nav("nav_library"); time.sleep(1); t = ui.tiles(); 
    if t: ui.tap(t[0]); time.sleep(2); snap("18viewer_paired"); ui.back()
    r = media_rows()[0]; adb(f"am start -a android.intent.action.SEND -t image/jpeg --eu android.intent.extra.STREAM content://media/external/images/media/{r['id']} --grant-read-uri-permission -n {PKG}/.ShareActivity"); time.sleep(4); snap("19share"); ui.back(); check("every screen opened", True)
def why_empty():
    """Android 10 shows no photos: what does the media store answer to the app?"""
    M = pcsc.R(); clear(); launch(); lib.ui.tap(T("start_phone")); M.permission("all"); time.sleep(5); lib.ui.shot("empty"); uid = adb(f"dumpsys package {PKG} | grep userId= | head -1").split("=")[1].split()[0]
    note("permissions", adb(f"dumpsys package {PKG} | grep -A12 'runtime permissions'")); note("appops", adb(f"cmd appops get {PKG}"))
    for who in (uid, "2000"):
        for w in ("", "--where \"is_pending=0\""): note(f"query as {who} {w}", adb(f"su {who} content query --uri content://media/external/images/media --projection _id:_display_name:is_pending:relative_path {w}")[-500:])
    note("as the app, its columns", adb(f"su {uid} content query --uri content://media/external/images/media --projection _id:_display_name:_size:datetaken:date_modified:bucket_display_name:relative_path:width:height:mime_type --where \"is_pending=0\"")[-600:]); note("log", adb("logcat -d | grep -iE 'MediaProvider|MediaStore|imagesorter' | tail -25")[-3000:]); note("volumes", adb("sm list-volumes all; ls -la /storage"))
    time.sleep(10); stop(); launch(); time.sleep(5); check("photos after starting the app again", M.chips(), M.chips()); adb("reboot"); time.sleep(20); sh("wait-for-device", timeout=300); time.sleep(50); sh("root"); time.sleep(4); lib.ui.connect(); launch(); time.sleep(6); check("photos after restarting the phone", M.chips(), M.chips()); lib.ui.shot("after_reboot")
def reset_look():
    adb("settings put system font_scale 1.0"); set_language("en")

def settings():
    ui = lib.ui; pcsc.R().start_phone(); ui.tap(T("settings")); ui.need(T("set_updates")); ui.shot("settings"); check("version shown is 0.17.1", ui.scroll_to("0.17.1")); ui.scroll_to(T("set_check_now")); ui.tap(T("set_check_now")); ok = ui.wait(T("upd_latest"), t=30); check("Check for updates: newest version", ok, ui.texts()[-8:]); ui.shot("latest")
    a = ui.scroll_to(T("set_auto_update"), up=True); y = a.b[1]; toggle("set_auto_update"); b = ui.find(T("set_auto_update")); check("flipping 'Update by itself' leaves the list where it is", b and abs(b.b[1] - y) < 60, f"{y} → {b}"); toggle("set_auto_update")
    al = ui.scroll_to(T("set_allow_installs"), up=True) or ui.scroll_to(T("set_allow_installs")); check("offers to allow app updates", al); adb("svc wifi disable; svc data disable"); time.sleep(6); ui.tap(ui.scroll_to(T("set_check_now"))); time.sleep(8); ui.shot("offline"); note("update check offline", ui.texts()[-7:]); time.sleep(50); check("update check without internet says so within a minute", not ui.find(T("upd_checking")), f"still: {T('upd_checking')}"); adb("svc wifi enable; svc data enable"); time.sleep(8)
    top(); b = ui.scroll_to(T("open")); ui.tap(b); check("How it works opens", ui.wait(T("how_lead"))); ui.back(); check("Back from How it works goes to Settings", ui.find(T("set_updates")) or ui.find(T("settings")))
    ui.back(); adb(f"am start -n {PKG}/.MainActivity --ez settings true"); check("the notification's link opens Settings", ui.wait(T("how_title"), t=6))
def update():
    """0.17.0 finds, downloads and installs 0.17.1 from the real release page."""
    ui = lib.ui; sh("uninstall", PKG); print(sh("install", "/tmp/app-old.apk")); v = lambda: re.search(r"versionName=(\S+)", adb(f"dumpsys package {PKG}"))[1]; check("0.17.0 is installed", v() == "0.17.0", v()); pcsc.R().start_phone(); ui.tap(ui.tiles()[0]); pcsc.R().viewer_name(); ui.tap(pred=lambda n: n.text == T("star")); ui.back()
    b = ui.wait(T("update_ready", "0.17.1"), t=20); check("the old app offers 0.17.1", b); ui.shot("banner"); ui.tap(T("update_install")) if b else None; time.sleep(5); ui.shot("needs_permission"); note("after Install", ui.texts()[-8:])
    al = ui.scroll_to(T("allow")); check("asks for the permission to install", al); ui.tap(al) if al else None; time.sleep(3); ui.shot("android_setting"); sw = ui.find(pred=lambda n: n.cls.endswith("Switch")) or ui.find(rx="Allow from this source"); ui.tap(sw); time.sleep(1); ui.back(); time.sleep(1); ui.shot("back_in_settings"); 
    c = ui.scroll_to(T("set_check_now")); ui.tap(c); end = time.time() + 90
    while time.time() < end and v() != "0.17.1":
        b = ui.find(pred=lambda n: n.pkg != PKG and re.fullmatch("Install|Update|INSTALL|UPDATE", n.text) and n.click)
        if b: ui.shot("android_install"); ui.tap(b)
        time.sleep(1.5)
    check("0.17.1 is installed", v() == "0.17.1", f"{v()}; {ui.texts()[-6:]}"); time.sleep(3); ui.shot("after_update"); note("after the update", ui.texts()[:12]); launch(); time.sleep(3); ui.tap(rx=rf"^(★ )?{re.escape(T('f_starred'))}$"); check("stars are still there after the update", len(ui.tiles()) == 1); ui.tap(T("settings")); ui.scroll_to(T("set_check_now")); time.sleep(1); note("update state after the update", ui.texts()[-6:]); ui.shot("state_after")
    sh("install", "-r", "/tmp/app.apk")

def many():
    """Thousands of photos: speed, and moving them to the trash in one go."""
    ui = lib.ui; M = pcsc.R(); N = len(media_rows()); clear(); grant(); adb("logcat -c"); launch(); t0 = time.time(); ui.tap(T("start_phone"), settle=0); ui.wait(pred=lambda n: n.text == T("kind_camera"), t=60); check("the library shows within 10 s", time.time() - t0 < 10, f"{time.time() - t0:.1f} s with {N} photos"); ui.shot("many")
    adb(f"dumpsys gfxinfo {PKG} reset"); W, H = ui.size()
    for _ in range(12): ui.d.swipe(W / 2, H * .8, W / 2, H * .2, .08); time.sleep(.3)
    g = adb(f"dumpsys gfxinfo {PKG}"); note("scrolling", re.findall(r"(Total frames rendered.*|Janky frames.*|\d+th percentile.*)", g)[:7]); check("scrolling works", ui.tiles()); note("memory", adb(f"dumpsys meminfo {PKG} | grep -E 'TOTAL( PSS)?:?' | head -2"))
    M.nav("nav_places"); time.sleep(4); ui.shot("places"); note("places", ui.texts()[:8]); M.nav("nav_library"); search = M.search; search("many_00012"); check("search in thousands", len(ui.tiles()) == 1, len(ui.tiles())); M.clear_search(); hide_keyboard()
def many_freeup(n="2500"):
    """Free up space with everything on the PC."""
    ui = lib.ui; M = pcsc.R(); do_pair(backup=True); w = len(expected()); t0 = time.time(); k = lib.pc.wait_files(w, 1500); check(f"{w} files arrive", k == w, f"{k} in {time.time() - t0:.0f} s"); st = wait_done(60); check("Up to date", st == T("st_done"), st); until(lambda: lib.pc.media()["total"] >= w - 1, 300); ui.back(); ui.tap(pred=lambda n: n.text in (T("this_phone"), T("phone_short")) and n.c[1] < 500); time.sleep(3); M.nav("nav_cleanup"); time.sleep(4); n0 = len(media_rows()); ui.tap(T("clean_free_up")); time.sleep(3); ui.shot("freeup"); ui.tap(rx=f"^{lib.S.rx('move_to_trash' if M.API >= 30 else 'delete_n')}$"); time.sleep(14); ui.shot("question"); q = ui.texts()[:8]; k = M.confirm_trash(); time.sleep(60); ui.shot("after"); left = len(media_rows()); check("all go to the trash in one go", left < n0 - 2000, f"{n0} → {left} photos, {k} questions by Android; on screen after the tap {q}; afterwards {ui.texts()[:6]}")
def monkey(seed="1", events="6000"):
    ui = lib.ui; do_pair(backup=True); lib.pc.wait_files(len(expected()), 60); adb("logcat -c"); o = adb(f"monkey -p {PKG} -s {seed} --throttle 40 --pct-syskeys 0 --pct-appswitch 2 --pct-rotation 3 --ignore-security-exceptions -v {events} > /data/local/tmp/monkey.txt 2>&1; tail -25 /data/local/tmp/monkey.txt", timeout=900); note("who stopped it", adb("grep -nE 'CRASH|NOT RESPONDING|ANR in|Reason|Short Msg|Load:' /data/local/tmp/monkey.txt | head -12; dumpsys activity exit-info | grep -B1 -A6 ANR | head -20")); bad = [l for l in o.splitlines() if re.search("CRASH|ANR|aborted|NOT RESPONDING", l)]; note("end of the output", o.splitlines()[-14:]); note("log", adb("logcat -d -b crash | tail -30")[-1800:]); check(f"{events} random taps (seed {seed})", "Monkey finished" in o and not bad, (bad or o.splitlines())[-4:]); adb("settings put system user_rotation 0"); adb("settings put system accelerometer_rotation 0"); adb("svc wifi enable"); launch()

def keys():
    """Hardware keys an attached keyboard can send: does one of them end the app?"""
    pcsc.R().start_phone()
    for k in (84, 82, 5, 6, 79, 85, 219, 231, 61, 62, 66, 111, 122, 123, 168, 169, 207, 208, 209, 210):
        p0 = adb(f"pidof {PKG}"); adb("logcat -c"); adb(f"input keyevent {k}"); time.sleep(2.5); e = adb(f"logcat -d -b crash | grep -vi systemui | head -45"); dead = adb(f"pidof {PKG}") != p0
        if dead: note(f"key {k}", e)
        check(f"key {k} leaves the app running", not dead); adb("input keyevent 4") if k in (84, 5, 219, 207, 208, 209, 210) and not dead else None; launch()

def bganr(after="wait"):
    """Android 12 noted the app as not responding in the background: when, and why?"""
    pcsc.R().start_phone(); adb("logcat -c"); p0 = adb(f"pidof {PKG}"); t0 = time.time()
    def look(what):
        a = adb(f"logcat -d | grep -A12 'ANR in' | head -30"); p = adb(f"pidof {PKG}"); note(f"{what}, {time.time() - t0:.0f} s", {"process": [p0, p], "anr": a[:1800], "exit": adb(f"dumpsys activity exit-info {PKG} | grep -E 'timestamp|reason=|description' | head -6")})
    for k in (79, 85): adb(f"input keyevent {k}"); time.sleep(15); look(f"key {k}, screen on")
    adb("input keyevent 6"); time.sleep(3); look("after key 6")
    if after == "wait": time.sleep(90); look("screen off, 90 s")
    else:
        for k in (79, 85): adb(f"input keyevent {k}"); time.sleep(20); look(f"key {k}, screen off")
    adb("input keyevent 224; input keyevent 82"); launch(); check("the app is not reported as frozen", "ANR" not in adb(f"dumpsys activity exit-info {PKG}"))
