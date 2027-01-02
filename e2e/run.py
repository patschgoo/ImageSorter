"""Runs scenarios against the app on the emulator. Usage: run.py <media dir> <scenario> [...]"""
import json, os, re, sys, time, traceback
from datetime import datetime
from pathlib import Path
import lib
from lib import *

MEDIA = Path(sys.argv[1]); MAN = json.loads((MEDIA / "manifest.json").read_text())
API = sdk()
def T(k, *a): return lib.S(k, *a)
def grid_of(folder): return [i for i in MAN if i["folder"] == folder]

# ---- permission dialogs --------------------------------------------------------------------
def permission(what="all", t=8):
    """Answers Android's permission dialogs until there are none. Returns how many there were."""
    ids = {"all": r"permission_allow_all_button|permission_allow_foreground_only_button|permission_allow_button", "deny": r"permission_deny_button|permission_deny_and_dont_ask_again_button",
           "some": r"permission_allow_selected_button"}[what]
    n = 0; end = time.time() + t
    while time.time() < end:
        b = lib.ui.find(id=ids) or (lib.ui.find(id=r"permission_allow_button") if what == "some" else None)
        if b: 
            if n == 0: lib.ui.shot(f"{lib.scenario}_permission_{what}")
            lib.ui.tap(b); n += 1; end = time.time() + 3
            if what == "some": return n
        time.sleep(0.4)
    return n

def start_phone(lang=None):
    """A fresh app, straight into the phone-only mode with access to everything."""
    clear(); grant(); launch(); lib.ui.tap(T("start_phone")); lib.ui.need(T("nav_cleanup")); time.sleep(2)
def nav(key): lib.ui.tap(pred=lambda n: n.text == T(key) and n.c[1] > lib.ui.size()[1] * 0.8)
def chips(ns=None):
    """{kind: count} from the kind chips."""
    out = {}
    ns = ns or lib.ui.nodes(); names = {T(k): k for k in ("kind_camera", "kind_screenshots", "kind_whatsapp", "kind_downloads", "kind_other")}
    for i, n in enumerate(ns):
        if n.text in names:
            num = next((m.text for m in ns[i + 1:i + 3] if re.fullmatch(r"[\d.,\u00a0\u202f ’]+", m.text)), None)
            if num: out[names[n.text]] = int(re.sub(r"\D", "", num))
    return out
def heads(ns=None):
    """Sum of the counts next to the day headings on screen."""
    ns = ns or lib.ui.nodes(); return [n.text for n in ns if n.text and n.b[0] < 60 and n.h > 20 and not n.click]
def caption(ns=None):
    n = lib.ui.find(rx=r" · .*\n?.* · ", ns=ns) ; return n.text if n else ""
def viewer_name():
    n = lib.ui.wait(rx=r"\n.+ · .+", t=8); return n.text.split("\n")[1].rsplit(" · ", 1)[0] if n else None
def search(q):
    ui = lib.ui; n = ui.need(pred=lambda n: n.cls.endswith("EditText")); ui.tap(n); ui.type(q); time.sleep(1.2)
def clear_search():
    n = lib.ui.find("✕"); 
    if n: lib.ui.tap(n)
def count_all():
    """How many photos the list holds, by its headings (scrolls to the end and back)."""
    got = {}; same = 0
    for _ in range(14):
        ns = [n for n in lib.ui.nodes() if n.pkg == PKG and n.text]; n0 = len(got)
        for a, b in zip(ns, ns[1:]):
            if re.fullmatch(r"\d+", b.text) and not a.click and a.b[0] < 80 and a.b[1] > 250 and not b.anc and abs(a.c[1] - b.c[1]) < 30 and a.text not in KINDS(): got[a.text] = int(b.text)
        same = same + 1 if len(got) == n0 else 0
        if same >= 2: break
        lib.ui.swipe_v(part=.35)
    for _ in range(7): lib.ui.swipe_v(True)
    return sum(got.values())
def KINDS(): return {T(k) for k in ("kind_camera", "kind_screenshots", "kind_whatsapp", "kind_downloads", "kind_other")}
def LIB(t=15): return lib.ui.wait(pred=lambda n: n.cls.endswith("EditText") and n.pkg == PKG, t=t)

# ---- scenarios -----------------------------------------------------------------------------
def first_start():
    ui = lib.ui; clear(); launch()
    for k in ("start_title", "start_phone", "start_pc", "start_later"): check(f"start screen shows {k}", ui.wait(T(k), t=10))
    ui.shot("start")
    ui.tap(T("start_phone")); n = permission("all")
    check("Android asks for access to photos", n >= 1, f"{n} dialogs")
    check("library opens after Allow", LIB(10)); time.sleep(3); ui.shot("library")
    got = chips(); want = {}
    for i in MAN:
        k = {"DCIM/Camera": "kind_camera", "Pictures/Screenshots": "kind_screenshots", "Pictures/WhatsApp Images": "kind_whatsapp", "Download": "kind_downloads"}.get(i["folder"], "kind_other")
        want[k] = want.get(k, 0) + 1
    check("kinds and counts match the phone", all(got.get(k) == v for k, v in want.items()), f"app {got}, files {want}")
    stop(); launch(); check("restart goes straight to the library", LIB(10) and not ui.find(T("start_title")))

def deny():
    ui = lib.ui; clear(); adb(f"pm reset-permissions"); 
    for p in PERMS: adb(f"pm revoke {PKG} android.permission.{p} 2>/dev/null"); adb(f"pm clear-permission-flags {PKG} android.permission.{p} user-set user-fixed 2>/dev/null")
    launch(); ui.tap(T("start_phone")); n = permission("deny")
    check("after Don't allow the app explains why it needs access", ui.wait(T("lib_access"), t=8), ui.texts()[:12]); ui.shot("denied")
    for tab in ("nav_places", "nav_albums", "nav_cleanup"): nav(tab); ui.shot("denied_" + tab); note("denied " + tab, ui.texts()[:14])
    nav("nav_library"); ui.tap(T("allow")); n2 = permission("deny"); check("Allow asks a second time", n2 >= 1, n2)
    before = ui.texts(); ui.tap(T("allow")); time.sleep(3); top = adb("dumpsys activity activities | grep -E 'ResumedActivity' | head -2")
    after = ui.find(id="permission_.*button")
    check("Allow still leads somewhere after two refusals", bool(after) or PKG + "/.MainActivity" not in top, f"a third tap on Allow shows nothing new; on screen: {ui.texts()[:12]}"); ui.shot("denied_twice")
    grant(); launch(); check("access given in Android's settings is picked up", ui.wait(pred=lambda n: n in [] , t=0.1) or (time.sleep(4) or chips()), chips())

def some_photos():
    if API < 34: return note("skipped", "needs Android 14")
    ui = lib.ui; clear(); adb("pm reset-permissions")
    for p in PERMS: adb(f"pm revoke {PKG} android.permission.{p} 2>/dev/null"); adb(f"pm clear-permission-flags {PKG} android.permission.{p} user-set user-fixed 2>/dev/null")
    launch(); ui.tap(T("start_phone")); permission("some"); time.sleep(4); ui.shot("some_picker"); note("picker", [(n.desc or n.text, n.id.split("/")[-1]) for n in ui.nodes() if n.text or n.desc][:25])
    picks = [n for n in ui.nodes() if re.search(r"(Photo|Video) taken", n.desc)][:3]
    for p in picks: ui.tap(p)
    b = ui.find(rx=r"^(Allow|Add|Done)( \(\d+\))?$"); note("button", b)
    if b: ui.tap(b)
    time.sleep(4); permission("all", 2); ui.shot("some_library")
    check("only the chosen photos are shown", len(ui.tiles()) == len(picks) and picks, f"{len(picks)} chosen, {len(ui.tiles())} shown")
    check("a note says only some photos are allowed", ui.wait(T("lib_only_some"), t=5), ui.texts()[:12])

def library():
    ui = lib.ui; start_phone(); base = chips(); note("chips", base)
    ui.shot("top")
    for i, k in enumerate(("f_photos", "f_videos", "f_starred", "f_all")):
        ui.tap(rx=rf"^(★ )?{re.escape(T(k))}$"); tl = ui.tiles(); vids = [n for n in tl if n.text]
        if k == "f_videos": check("Videos shows only videos", len(tl) == sum(x["video"] for x in MAN) == len(ui.tiles()), f"{len(tl)}")
        if k == "f_photos": check("Photos shows no videos", tl and not vids)
        if k == "f_starred": check("Starred is empty at first", ui.wait(T("lib_empty"), t=4))
    ui.tap(pred=lambda n: n.text == T("kind_screenshots")); n = count_all(); check("Screenshots filter", n == len(grid_of("Pictures/Screenshots")), n); ui.shot("screenshots")
    ui.tap(pred=lambda n: n.text == T("kind_screenshots"))
    for q, want in (("panorama", 1), ("insta", 1), ("whatsapp", 4), ("100%", 1), ("zzzz", 0)):
        search(q); n = count_all() if want else len(ui.tiles()); check(f"search '{q}'", n == want, f"{n} shown, {want} expected"); 
        if q == "panorama": ui.shot("search")
        clear_search()
    d = datetime.fromisoformat(MAN[12]["when"]); q = d.strftime("%B %Y") if lib.S.lang == "en" else None
    if q:
        search(d.strftime("%B")); note(f"search month {d:%B}", len(ui.tiles())); check("search by month", len(ui.tiles()) >= 1, len(ui.tiles())); clear_search()
        search(q); note(f"search '{q}'", len(ui.tiles())); check(f"search by month and year ('{q}')", len(ui.tiles()) >= 1, f"{len(ui.tiles())} found; the app compares with texts like 'Thursday, August 20, 2026'"); ui.shot("search_month_year"); clear_search()
        search("2026"); check("search by year", len(ui.tiles()) >= 1, len(ui.tiles())); clear_search()
    hide_keyboard(); time.sleep(0.5)

def viewer():
    ui = lib.ui; start_phone()
    # Where the list was before a photo was opened.
    for _ in range(3): ui.swipe_v()
    before = heads(); ui.shot("scrolled"); t = ui.tiles()[len(ui.tiles()) // 2]; ui.tap(t); first = viewer_name(); check("a photo opens", first, first); ui.shot("viewer"); ui.back(); time.sleep(1)
    after = heads(); ui.shot("after_back"); check("Back returns to the same place in the library", before[:3] == after[:3], f"before {before[:6]}, after {after[:6]}")
    ui.swipe_v(True); ui.swipe_v(True); ui.swipe_v(True); ui.swipe_v(True)
    ui.tap(pred=lambda n: n.text == T("kind_screenshots")); n = len(ui.tiles()); ui.tap(ui.tiles()[0]); viewer_name(); ui.back(); time.sleep(1)
    check("Back keeps the chosen filter", len(ui.tiles()) == n, f"{n} tiles with the filter, {len(ui.tiles())} after Back"); ui.shot("filter_after_back")
    stop(); launch(); LIB(); time.sleep(2); search("insta"); ui.tap(ui.tiles()[0]); viewer_name(); ui.back(); time.sleep(1)
    check("Back keeps the search", ui.find(pred=lambda n: n.text == "insta"), f"{len(ui.tiles())} tiles, texts {ui.texts()[:8]}")
    clear_search(); stop(); launch(); LIB(); time.sleep(2)
    ui.tap(ui.tiles()[0]); a = viewer_name(); W, H = ui.size(); ui.d.swipe(W * .85, H * .3, W * .1, H * .3, .15); time.sleep(1.5); b = viewer_name(); check("swipe goes to the next photo", a != b, f"{a} → {b}")
    ui.d.swipe(W * .1, H * .3, W * .85, H * .3, .15); time.sleep(1.5); check("swipe back", viewer_name() == a)
    # turning the phone
    adb("settings put system accelerometer_rotation 0"); adb("settings put system user_rotation 1"); time.sleep(4); ui.shot("landscape"); nm = ui.find(rx=r"\n.+ · .+")
    check("turning the phone keeps the photo open", nm is not None, f"on screen after turning: {ui.texts()[:10]}")
    adb("settings put system user_rotation 0"); time.sleep(3)
    if not ui.find(rx=r"\n.+ · .+"): ui.tap(ui.tiles()[0])
    adb("settings put system user_rotation 0")
    # star
    nm = viewer_name(); ui.tap(pred=lambda n: n.text == T("star")); time.sleep(.5); ui.shot("starred"); ui.back(); ui.tap(rx=rf"^(★ )?{re.escape(T('f_starred'))}$"); check("a starred photo is under Starred", len(ui.tiles()) == 1, len(ui.tiles()))
    ui.tap(ui.tiles()[0]); check("it is the same photo", viewer_name() == nm); stop(); launch(); LIB(); time.sleep(2); ui.tap(rx=rf"^(★ )?{re.escape(T('f_starred'))}$"); check("stars are kept after a restart", len(ui.tiles()) == 1)
    ui.tap(ui.tiles()[0]); viewer_name(); ui.tap(pred=lambda n: n.text == T("star")); ui.back(); ui.tap(rx=rf"^(★ )?{re.escape(T('f_starred'))}$"); check("unstar", ui.find(T("lib_empty")))
    ui.tap(T("f_all"))
    # special files
    for q, what in (("broken", "a damaged photo"), ("panorama", "a panorama"), ("turned", "a turned photo"), ("iphone", "a HEIC photo"), ("anim", "a GIF"), ("over8mb", "a 12 MP photo")):
        search(q); 
        if not ui.tiles(): check(f"{what} is in the library", False); clear_search(); continue
        ui.tap(ui.tiles()[0]); ok = viewer_name(); time.sleep(1.5); ui.shot("file_" + q); check(f"{what} opens", ok and q in ok, ok); ui.back(); time.sleep(.5); clear_search()
    # video and share
    search("VID_lindau"); ui.tap(ui.tiles()[0]); viewer_name(); ui.tap(T("play")); time.sleep(3); top = adb("dumpsys activity activities | grep -E 'ResumedActivity' | head -1"); ui.shot("play"); check("Play opens a video player", "imagesorter" not in top or ui.find(rx="Open with|Complete action"), top)
    ui.back(); launch(); 
    if not ui.find(rx=r"\n.+ · .+"): search("VID_lindau"); ui.tap(ui.tiles()[0])
    viewer_name(); ui.tap(pred=lambda n: n.text == T("share")); time.sleep(3); top = adb("dumpsys activity activities | grep -E 'ResumedActivity' | head -1"); ui.shot("share"); check("Share opens Android's share menu", "hooser" in top or "esolver" in top, top); ui.back(); time.sleep(1)

def keep_state():
    """Turning the phone and coming back after Android closed the app in the background."""
    ui = lib.ui; start_phone()
    def turn(r): adb("settings put system accelerometer_rotation 0"); adb(f"settings put system user_rotation {r}"); time.sleep(3.5)
    nav("nav_albums"); ui.tap(rx=f"^{re.escape(T('album_new'))}$"); ui.need(T("album_name")); ui.tap(pred=lambda n: n.cls.endswith("EditText")); ui.type("Lake"); turn(1); ui.shot("dialog_landscape"); check("turning keeps the half-typed album name", ui.find("Lake"), ui.texts()[:10]); turn(0)
    if ui.find(T("cancel")): ui.tap(T("cancel"))
    nav("nav_places"); time.sleep(3); ui.tap(pred=lambda n: n.click and n.h > 150 and n.b[1] > 200 and n.w > ui.size()[0] * .7); time.sleep(1); t0 = ui.texts()[:4]; turn(1); t1 = ui.texts()[:6]; ui.shot("place_landscape"); check("turning keeps the opened place", any(x in t1 for x in t0 if "," in x or "°" in x), f"{t0} → {t1}"); turn(0)
    nav("nav_library") if ui.find(T("nav_library")) else ui.back()
    clear(); grant(); launch(); ui.tap(T("start_pc")); ui.need(T("pair_title")); f = ui.scroll_to(pred=lambda n: n.cls.endswith("EditText")); ui.tap(f); ui.type("100.64.1.2"); turn(1); time.sleep(1); n = ui.scroll_to("100.64.1.2", tries=5); check("turning keeps the typed PC address", n, ui.texts()[:12]); turn(0)
    start_phone(); nav("nav_cleanup"); time.sleep(3); b = ui.scroll_to(T("review"))
    if b:
        ui.tap(b); ui.need(T("pick_all")); ui.tap(T("pick_all")); t0 = ui.find(rx=lib.S.rx("review_picked")); turn(1); t1 = ui.find(rx=lib.S.rx("review_picked")); check("turning keeps the photos picked in Clean up", t0 and t1 and t0.text == t1.text, f"{t0} → {t1}, now {ui.texts()[:6]}"); turn(0)
    start_phone(); ui.tap(ui.tiles()[0]); nm = viewer_name(); adb("input keyevent 3"); time.sleep(2); adb(f"am kill {PKG}"); time.sleep(1); pid = adb(f"pidof {PKG}"); adb(f"am start -a android.intent.action.MAIN -c android.intent.category.LAUNCHER -n {PKG}/.MainActivity"); time.sleep(4); check("the open photo is still there when Android closed the app in the background", ui.find(rx=r"\n.+ · .+"), f"pid after kill '{pid}', now {ui.texts()[:6]}")

def places():
    ui = lib.ui; start_phone(); nav("nav_places"); ui.need(T("nav_places")); time.sleep(8); ui.shot("places"); note("places", ui.texts()[:30])
    want = {}
    for i in MAN:
        if i["gps"]: want[tuple(i["gps"])] = want.get(tuple(i["gps"]), 0) + 1
    note("without a position", sorted(set(i["name"] for i in MAN if i["gps"]) - {r["name"] for r in media_rows() + media_rows(True) if ("i:" + r["id"]) in db("library", "select item from points where lat is not null").split() or (r["name"].endswith("mp4") and "v:" + r["id"] in db("library", "select item from points where lat is not null").split())})); pts = db("library", "select count(*) from points where lat is not null"); check("every photo and video with a position is found", str(sum(want.values())) == pts, f"{pts} found, {sum(want.values())} expected {want}")
    got = db("library", "select printf('%.2f,%.2f',lat,lon),count(*) from points where lat is not null group by 1"); note("points", got); note("cells", db("library", "select * from cells"))
    exp = {"%.2f,%.2f" % k: v for k, v in want.items()}; g = dict((a.split("|")[0], int(a.split("|")[1])) for a in got.splitlines() if "|" in a); check("positions are right, south and west too", g == exp, f"{g} vs {exp}")
    card = ui.find(pred=lambda n: n.click and n.h > 150 and n.b[1] > 150 and n.w > ui.size()[0] * .7); ui.tap(card); time.sleep(1); ui.shot("place"); c = ui.find(rx=f"^{lib.S.rx('count_items')}$"); n = int(re.sub(r"\D", "", c.text)) if c else -1; check("a place opens with its photos", n == len(ui.tiles()) and n > 0, f"says {n}, shows {len(ui.tiles())}")
    ui.tap(ui.tiles()[0]); viewer_name(); ui.shot("photo_with_place"); ui.back(); ui.back(); check("Back goes back to Places", ui.find(T("places_note")) or ui.find(T("nav_places")))

def albums():
    ui = lib.ui; start_phone(); nav("nav_albums"); check("empty albums explain themselves", ui.wait(T("albums_none"))); 
    ui.tap(rx=f"^{re.escape(T('album_new'))}$"); ui.tap(pred=lambda n: n.cls.endswith("EditText")); ui.type("Lake trip"); ui.shot("new_dialog"); ui.tap(T("ok")); check("a new album is there", ui.wait("Lake trip"))
    ui.tap("Lake trip"); check("an empty album explains itself", ui.wait(T("album_empty"))); ui.back()
    nav("nav_library"); names = []
    for i in range(3):
        ui.tap(ui.tiles()[i]); names.append(viewer_name()); ui.tap(pred=lambda n: n.text == T("album") and n.c[1] > ui.size()[1] * .7); ui.need(T("album_add")); ui.tap("Lake trip"); time.sleep(.5)
        if i == 0: ui.shot("add_dialog")
        ui.tap(T("done")); ui.back(); time.sleep(.5)
    nav("nav_albums"); ui.tap("Lake trip"); time.sleep(1); ui.shot("album"); check("the album has the three photos", len(ui.tiles()) == 3, len(ui.tiles()))
    ui.tap(ui.tiles()[0]); viewer_name(); check("the photo says which album it is in", ui.find("Lake trip")); ui.tap(pred=lambda n: n.text == T("album") and n.c[1] > ui.size()[1] * .7); ui.tap("Lake trip"); ui.tap(T("done")); ui.back(); time.sleep(1); check("removing one from the album", len(ui.tiles()) == 2, len(ui.tiles()))
    more = ui.find(pred=lambda n: n.click and n.c[0] > ui.size()[0] * .85 and n.c[1] < ui.size()[1] * .3 and not n.text and n.b[1] > 150); note("menu button", f"{more} label '{more.desc if more else None}'")
    def menu(): ui.tap(max((n for n in ui.nodes() if n.click and n.c[1] < ui.size()[1] * .32 and n.c[0] > ui.size()[0] * .8), key=lambda n: n.c[1]))
    menu(); ui.tap(T("album_rename")); e = ui.need(pred=lambda n: n.cls.endswith("EditText")); ui.tap(e); adb("input keyevent 123"); [adb("input keyevent 67") for _ in range(12)]; ui.type("Sommer 2026"); ui.shot("rename"); ui.tap(T("ok")); check("rename", ui.wait("Sommer 2026", t=5), ui.texts()[:5])
    menu(); ui.tap(T("album_delete")); ui.need(T("album_delete_sub")); ui.shot("delete_dialog"); ui.tap(T("cancel")); check("Cancel keeps the album", ui.find("Sommer 2026"))
    menu(); ui.tap(T("album_delete")); ui.need(T("album_delete_sub")); ui.tap(pred=lambda n: n.text == T("album_delete") and n.c[1] > ui.need(T("album_delete_sub")).c[1]); time.sleep(1); check("delete album", ui.wait(T("albums_none"), t=5), ui.texts()[:6])
    check("its photos stay", len(media_rows()) == sum(not i["video"] for i in MAN), len(media_rows()))
    for nme in ("Same", "Same"): ui.tap(rx=f"^{re.escape(T('album_new'))}$"); ui.tap(pred=lambda n: n.cls.endswith("EditText")); ui.type(nme); ui.tap(T("ok")); time.sleep(.5)
    note("two albums with one name", ui.texts()[:10])

def confirm_trash(yes=True):
    """Android's own question. Returns how many were answered."""
    ui = lib.ui; n = 0; end = time.time() + 6
    while time.time() < end:
        b = ui.find(pred=lambda n: n.pkg != PKG and re.search(r"(android:id/button1|positive|allow)", n.id) if yes else n.pkg != PKG and re.search(r"(button2|negative|deny)", n.id)) or ui.find(pred=lambda x: x.pkg != PKG and x.click and re.fullmatch("Allow|OK|Move to trash" if yes else "Deny|Don.t allow|Cancel", x.text, re.I))
        if b:
            if n == 0: ui.shot("android_question")
            ui.tap(b); n += 1; end = time.time() + 3
            if not yes: return n
        time.sleep(.3)
    return n
def cleanup():
    ui = lib.ui; start_phone(); n0 = len(media_rows()); nav("nav_cleanup"); ui.need(T("clean_old_shots"), t=30); time.sleep(3); ui.shot("cleanup"); note("cleanup", ui.texts())
    old = [i for i in grid_of("Pictures/Screenshots") if (datetime.now() - datetime.fromisoformat(i["when"])).days >= 90]
    t = ui.find(rx=f"^{lib.S.rx('clean_old_shots_sub')}$"); check("old screenshots counted", t and t.text.startswith(str(len(old))), t)
    t = ui.scroll_to(rx=f"^{lib.S.rx('clean_doubles_sub')}$"); check("exact copies found", t and t.text.startswith("2"), t); ui.shot("cleanup2")
    def open_review(title):
        ui.scroll_to(T(title)); h = ui.find(T(title)); b = next((x for x in ui.nodes() if x.text == T("review") and x.b[1] > h.b[1]), None)
        if not b: ui.swipe_v(part=.25); h = ui.find(T(title)); b = next(x for x in ui.nodes() if x.text == T("review") and x.b[1] > h.b[1])
        ui.tap(b); ui.need(T("pick_all")); time.sleep(1)
    open_review("clean_old_shots"); ui.shot("review"); go = ui.need(rx=f"^{lib.S.rx('move_to_trash' if API >= 30 else 'delete_n')}$"); check("nothing is picked at first", go.text.find("0") >= 0, go.text)
    ui.tap(ui.tiles()[0]); go = ui.need(rx=f"^{lib.S.rx('move_to_trash' if API >= 30 else 'delete_n')}$"); check("one picked", "1" in go.text, go.text); ui.tap(go)
    if API >= 29:
        k = confirm_trash(False); check("Android asks before deleting", k == 1); time.sleep(1); check("No keeps it", len(media_rows()) == n0, len(media_rows())); check("after No the review is still open", ui.find(T("pick_all")), ui.texts()[:5])
        ui.tap(rx=f"^{lib.S.rx('move_to_trash' if API >= 30 else 'delete_n')}$"); confirm_trash()
    time.sleep(2); check("the picked one is gone, the others are there", len(media_rows()) == n0 - 1, f"{n0} → {len(media_rows())}"); ui.shot("after_delete")
    t = ui.wait(rx=f"^{lib.S.rx('clean_old_shots_sub')}$", t=6); check("the count goes down", t and t.text.startswith(str(len(old) - 1)), t)
    open_review("clean_doubles"); ui.tap(T("pick_all")); ui.shot("doubles"); ui.tap(rx=f"^{lib.S.rx('move_to_trash' if API >= 30 else 'delete_n')}$"); k = confirm_trash(); time.sleep(2); left = {r["name"] for r in media_rows()}
    check("both copies deleted, the camera's own ones kept", not any(x.startswith("copy of") for x in left) and all(i["name"] in left for i in MAN[:2]), f"{k} questions; left copies {[x for x in left if x.startswith('copy')]}")
    check("the card for copies is gone", ui.gone(T("clean_doubles"), t=10)); ui.shot("end")
    # delete from the photo view
    nav("nav_library"); time.sleep(1); ui.tap(ui.tiles()[0]); nm = viewer_name(); ui.tap(pred=lambda n: n.text == T("delete")); confirm_trash(); time.sleep(2); check("Delete in the photo view", nm not in {r["name"] for r in media_rows()}, nm); nm2 = viewer_name(); check("the next photo is shown", nm2 and nm2 != nm, nm2); ui.shot("viewer_after_delete")

import pcsc, pcmore
SC = {k: v for k, v in list(globals().items()) + list(vars(pcsc).items()) + list(vars(pcmore).items()) if callable(v) and getattr(v, "__module__", "") in ("__main__", "pcsc", "pcmore")}
def restore_media():
    push_media(MEDIA)
def main():
    lib.ui = UI(); adb("logcat -G 16M"); adb("logcat -c")
    for s in ("window_animation_scale", "transition_animation_scale", "animator_duration_scale"): adb(f"settings put global {s} 0")
    adb("settings put global heads_up_notifications_enabled 0"); adb("svc power stayon true"); adb("settings put system screen_off_timeout 1800000")
    adb("settings put secure show_ime_with_hard_keyboard 0")
    for i in adb("ime list -s").split(): adb(f"ime disable {i}")
    if API >= 35: adb("pm disable-user --user 0 com.google.android.inputmethod.latin")
    print("device", adb("getprop ro.build.fingerprint"), "size", adb("wm size"), adb("wm density"), "app", adb(f"dumpsys package {PKG} | grep -E 'versionName|versionCode'"))
    for name in sys.argv[2:]:
        fn, _, rest = name.partition(":"); lib.scenario = name.replace(":", "_").replace("/", "_"); t0 = time.time(); print(f"=== {name}", flush=True)
        try: SC[fn](*[x for x in rest.split("/") if x])
        except Exception as e:
            check("scenario ran to its end", False, f"{type(e).__name__}: {e}"); traceback.print_exc()
            try: adb("settings put system user_rotation 0")
            except Exception: pass
        for c in crashes(): check("no crash or freeze", False, c)
        print(f"=== {name} took {time.time() - t0:.0f}s", flush=True)
    bad = [r for r in results if not r["ok"]]
    print(f"SUMMARY {TAG}: {len(results)} checks, {len(bad)} failed"); [print("FAILED", r["scenario"], "|", r["check"], "|", r["detail"][:300]) for r in bad]
    lib.pc.stop()
if __name__ == "__main__": main()
