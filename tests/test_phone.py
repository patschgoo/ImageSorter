"""The phone page: its own listener, pairing a phone, a phone's key, what a phone may do (look; stars and
albums when allowed), HTTPS with a Tailscale certificate, Syncthing folders."""

import json
import shutil
import socket
import ssl
import subprocess
import time
import urllib.error
import urllib.request

import pytest

from imagesorter import edits, jobs, phone, tailscale
from imagesorter.server import AppServer
from imagesorter.stages import thumbs

from test_app import call, make_photo, wait_idle


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def ask(srv, method, path, body=None, key=None, query_key=False):
    """A request to the phone listener, as the phone page makes it."""
    host, port = srv.phone_address
    headers = {"Content-Type": "application/json", "Host": f"my-pc.tail1234.ts.net:{port}"}
    if key and not query_key:
        headers["X-Token"] = key
    if key and query_key:
        path += ("&" if "?" in path else "?") + "t=" + key
    req = urllib.request.Request(f"http://{host}:{port}{path}", method=method, headers=headers,
                                 data=json.dumps(body).encode() if body is not None else None)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if r.headers.get_content_type() == "application/json" else raw)
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


@pytest.fixture
def srv(tmp_path, resolver):
    jobs.set_stages([thumbs.STAGE])
    lib = tmp_path / "phone"
    make_photo(lib / "DCIM" / "Camera" / "IMG_20240501_123045.jpg")
    resolver.plug("vol", lib)
    s = AppServer(tmp_path / "data", resolver_factory=lambda: resolver, phone_host="127.0.0.1")
    s.start()
    s.lib = lib
    call(s, "POST", "/api/phone/settings", {"port": free_port()})
    yield s
    s.stop()


def pair(srv, name="Pixel 8"):
    status, p, _ = call(srv, "POST", "/api/phone/pair", {})
    assert status == 200, p
    status, got = ask(srv, "POST", "/api/phone/pair", {"code": p["code"], "name": name})
    assert status == 200, got
    return got["key"]


def test_apk_link_has_the_version_in_its_name():
    # The QR code leads to the app of this PC's version; releases up to 0.16.1 named it without one.
    assert phone.apk_url("0.17.0") == \
        "https://github.com/patschgoo/ImageSorter/releases/download/v0.17.0/ImageSorter-0.17.0-android.apk"
    assert phone.apk_url("0.16.1") == \
        "https://github.com/patschgoo/ImageSorter/releases/download/v0.16.1/ImageSorter-android.apk"
    assert phone.apk_url().startswith(phone.APK_DOWNLOADS + "v")


def test_phone_page_is_off_until_turned_on(srv):
    status, st, _ = call(srv, "GET", "/api/phone")
    assert status == 200 and not st["enabled"] and st["url"] is None and srv.phone_address is None
    assert call(srv, "POST", "/api/phone/pair", {})[0] == 409

    status, st, _ = call(srv, "POST", "/api/phone/settings", {"enabled": True})
    assert st["enabled"] and st["url"] == f"http://127.0.0.1:{st['port']}/" and st["error"] is None
    status, page = ask(srv, "GET", "/")
    assert status == 200 and b"m.js" in page          # the phone page, whatever the host name

    call(srv, "POST", "/api/phone/settings", {"enabled": False})
    assert srv.phone_address is None
    assert call(srv, "POST", "/api/phone/settings", {"port": 80})[0] == 400


def test_pairing_a_phone(srv):
    call(srv, "POST", "/api/phone/settings", {"enabled": True})
    status, p, _ = call(srv, "POST", "/api/phone/pair", {})
    assert len(p["code"]) == 8 and p["url"].endswith("#pair=" + p["code"]) and p["qr"].startswith("<svg")
    assert call(srv, "GET", "/api/phone")[1]["pairing"]["code"] == p["code"]

    assert ask(srv, "GET", "/api/phone/me")[0] == 401
    assert ask(srv, "POST", "/api/phone/pair", {"code": "WRONGONE"})[0] == 403
    status, got = ask(srv, "POST", "/api/phone/pair", {"code": p["code"].lower(), "name": "Pixel 8"})
    assert status == 200 and got["name"] == "Pixel 8" and len(got["key"]) > 30
    assert ask(srv, "POST", "/api/phone/pair", {"code": p["code"]})[0] == 403      # used up

    status, me = ask(srv, "GET", "/api/phone/me", key=got["key"])
    assert status == 200 and me["device"]["name"] == "Pixel 8" and me["total"] == 0
    devices = call(srv, "GET", "/api/phone")[1]["devices"]
    assert [d["name"] for d in devices] == ["Pixel 8"] and devices[0]["last_seen"]
    with srv.db() as conn:          # only a hash of the key is kept
        assert got["key"] not in json.dumps([tuple(r) for r in conn.execute("SELECT * FROM phone_devices")])

    assert call(srv, "DELETE", f"/api/phone/devices/{devices[0]['id']}")[0] == 200
    assert ask(srv, "GET", "/api/phone/me", key=got["key"])[0] == 401


def test_pairing_codes_expire_and_stop_after_many_wrong_tries(monkeypatch):
    p = phone.Pairing()
    code, _ = p.new()
    for _ in range(phone.MAX_WRONG_CODES):
        assert not p.use("AAAAAAAA")
    assert not p.use(code)                  # too many wrong tries: this code no longer works
    code, _ = p.new()
    monkeypatch.setattr(phone.time, "time", lambda: time.time_ns() / 1e9 + 11 * 60)
    assert not p.use(code)


def test_a_phone_can_look_but_not_change(srv):
    call(srv, "POST", "/api/phone/settings", {"enabled": True})
    call(srv, "POST", "/api/roots", {"path": str(srv.lib)})
    wait_idle(srv.indexer)
    key = pair(srv)

    status, data = ask(srv, "GET", "/api/media?limit=5", key=key)
    assert status == 200 and data["total"] == 1
    hexid = data["items"][0]["id"]
    assert ask(srv, "GET", f"/api/media/{hexid}", key=key)[1]["kind"] == "photo"
    status, raw = ask(srv, "GET", f"/thumb/{hexid}", key=key, query_key=True)     # <img src=...?t=key>
    assert status == 200 and raw[:4] == b"RIFF"
    assert ask(srv, "GET", f"/file/{hexid}", key=key, query_key=True)[0] == 200
    for path in ("/api/facets", "/api/people", "/api/places"):
        assert ask(srv, "GET", path, key=key)[0] == 200, path

    # Nothing that changes anything, nor the PC's own settings, is reachable from the phone.
    for method, path in (("GET", "/api/state"), ("GET", "/api/roots"), ("POST", "/api/roots"),
                         ("GET", "/api/settings"), ("GET", "/api/claude"), ("GET", "/api/phone"),
                         ("POST", "/api/phone/settings"), ("POST", f"/api/media/{hexid}/open"),
                         ("POST", "/api/people/1"), ("POST", "/api/index/start")):
        assert ask(srv, method, path, {}, key=key)[0] == 404, path
    # The window's token is no phone key, and the phone's key does not open the PC's API.
    assert ask(srv, "GET", "/api/media", key=srv.token)[0] == 401
    assert call(srv, "GET", "/api/media", token=False)[0] == 403


def test_a_phone_can_star_and_use_albums_when_allowed(srv):
    call(srv, "POST", "/api/phone/settings", {"enabled": True})
    call(srv, "POST", "/api/roots", {"path": str(srv.lib)})
    wait_idle(srv.indexer)
    key = pair(srv)
    assert ask(srv, "GET", "/api/phone/me", key=key)[1]["edit"] is True       # on by default
    hexid = ask(srv, "GET", "/api/media?limit=5", key=key)[1]["items"][0]["id"]

    assert ask(srv, "POST", "/api/favorite", {"ids": [hexid], "on": True}, key=key)[0] == 200
    assert ask(srv, "GET", f"/api/media/{hexid}", key=key)[1]["favorite"] is True
    status, made = ask(srv, "POST", "/api/albums", {"name": "Holiday", "ids": [hexid]}, key=key)
    assert status == 200 and made["added"] == 1
    aid = made["id"]
    assert ask(srv, "POST", f"/api/albums/{aid}", {"remove": [hexid]}, key=key)[1]["removed"] == 1
    assert ask(srv, "POST", f"/api/albums/{aid}", {"add": [hexid]}, key=key)[1]["added"] == 1
    # Renaming and deleting albums stays on the PC.
    assert ask(srv, "POST", f"/api/albums/{aid}", {"name": "x"}, key=key)[0] == 403
    assert ask(srv, "POST", f"/api/albums/{aid}", {"delete": True}, key=key)[0] == 403
    assert [a["name"] for a in call(srv, "GET", "/api/albums")[1]["albums"]] == ["Holiday"]

    # Turned off on the PC: the phone can only look again.
    st = call(srv, "POST", "/api/phone/settings", {"edit": False})[1]
    assert st["edit"] is False
    assert ask(srv, "GET", "/api/phone/me", key=key)[1]["edit"] is False
    assert ask(srv, "POST", "/api/favorite", {"ids": [hexid], "on": False}, key=key)[0] == 403
    assert ask(srv, "POST", f"/api/albums/{aid}", {"remove": [hexid]}, key=key)[0] == 403
    assert ask(srv, "GET", f"/api/media/{hexid}", key=key)[1]["favorite"] is True


@pytest.mark.skipif(not shutil.which("openssl"), reason="needs openssl to make a test certificate")
def test_https_with_a_tailscale_certificate(srv, monkeypatch, tmp_path):
    name = "my-pc.tail1234.ts.net"

    def fake_cert(n, folder):
        assert n == name
        folder.mkdir(parents=True, exist_ok=True)
        crt, keyf = folder / "phone.crt", folder / "phone.key"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", f"/CN={n}",
                        "-keyout", str(keyf), "-out", str(crt)], check=True, capture_output=True)
        return str(crt), str(keyf)

    monkeypatch.setattr(tailscale, "cert", fake_cert)
    srv.phone_name = name
    call(srv, "POST", "/api/phone/settings", {"enabled": True})
    for _ in range(100):
        st = call(srv, "GET", "/api/phone")[1]
        if st["https"]["ready"]:
            break
        time.sleep(0.1)
    port = srv.phone_address[1]
    assert st["https"]["ready"] and st["url"] == f"https://{name}:{port}/" and st["name_url"] is None
    key = pair(srv)
    assert ask(srv, "GET", "/api/phone/me", key=key)[1]["https_url"] == f"https://{name}:{port}/"

    # The same port answers plain HTTP (shown above) and HTTPS.
    ctx = ssl.create_default_context()
    ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
    req = urllib.request.Request(f"https://127.0.0.1:{port}/api/phone/me", headers={"X-Token": key})
    with urllib.request.urlopen(req, timeout=10, context=ctx) as r:
        assert r.status == 200 and json.loads(r.read())["device"]["name"] == "Pixel 8"
    with urllib.request.urlopen(f"https://127.0.0.1:{port}/", timeout=10, context=ctx) as r:
        assert b"m.js" in r.read()
    # A handshake that goes wrong does not stop the listener.
    with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
        s.sendall(b"\x16\x03\x01garbage")
    assert ask(srv, "GET", "/api/phone/me", key=key)[0] == 200

    # Off: plain HTTP only, and the address goes back to the Tailscale IP.
    st = call(srv, "POST", "/api/phone/settings", {"https": False})[1]
    assert st["url"].startswith("http://127.0.0.1") and not st["https"]["on"]


def test_tailscale_cert_errors(monkeypatch, tmp_path):
    monkeypatch.setattr(tailscale, "cli", lambda: "/usr/bin/tailscale")

    class R:
        returncode, stdout = 1, ""
        stderr = "500 Internal Server Error: your Tailscale account does not support getting TLS certs; enable HTTPS"
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: R())
    with pytest.raises(tailscale.CertError, match="Enable HTTPS"):
        tailscale.cert("my-pc.tail1234.ts.net", tmp_path)
    with pytest.raises(tailscale.CertError, match="MagicDNS"):
        tailscale.cert("", tmp_path)


def test_synced_folders_are_scanned_when_they_change(srv):
    (srv.lib / ".stfolder").mkdir()
    call(srv, "POST", "/api/roots", {"path": str(srv.lib)})
    wait_idle(srv.indexer)
    assert [r["path"] for r in call(srv, "GET", "/api/phone")[1]["synced"]] == [str(srv.lib)]

    assert srv.check_synced_folders() == []                 # the first look only notes the folder
    (srv.lib / "DCIM" / "Camera" / ".syncthing.IMG_2.jpg.tmp").write_bytes(b"half")
    assert srv.check_synced_folders() == []                 # Syncthing is still copying
    make_photo(srv.lib / "DCIM" / "Camera" / "IMG_20240502_101010.jpg", color=(1, 2, 3))
    assert srv.check_synced_folders() != []
    wait_idle(srv.indexer)
    assert call(srv, "GET", "/api/media")[1]["total"] == 2


def test_indexer_can_scan_only_some_folders(tmp_path, resolver, conn):
    from imagesorter.indexer import Indexer
    from imagesorter.scanner import add_root

    jobs.set_stages([])
    a, b = tmp_path / "a", tmp_path / "b"
    make_photo(a / "1.jpg")
    make_photo(b / "2.jpg")
    resolver.plug("vol", tmp_path)
    ra, _ = add_root(conn, resolver, str(a))
    add_root(conn, resolver, str(b))
    idx = Indexer(tmp_path / "data" / "index.sqlite", lambda: resolver)
    idx.start([ra])
    wait_idle(idx)
    names = [r[0] for r in conn.execute("SELECT name FROM files")]
    assert names == ["1.jpg"]
    idx.start()
    wait_idle(idx)
    assert sorted(r[0] for r in conn.execute("SELECT name FROM files")) == ["1.jpg", "2.jpg"]


def test_tailscale_addresses():
    assert tailscale.is_tailscale_ip("100.101.102.103") and tailscale.is_tailscale_ip("100.64.0.1")
    assert not tailscale.is_tailscale_ip("192.168.1.10") and not tailscale.is_tailscale_ip("100.128.0.1")
    assert not tailscale.is_tailscale_ip("nonsense")


def test_tailscale_status_from_the_cli(monkeypatch):
    out = {"BackendState": "Running", "Self": {"TailscaleIPs": ["100.90.1.2", "fd7a:115c:a1e0::1"],
                                               "DNSName": "my-pc.tail1234.ts.net."}}

    class R:
        def __init__(self, *a, **k):
            self.stdout = json.dumps(out)

    monkeypatch.setattr(tailscale, "cli", lambda: "/usr/bin/tailscale")
    monkeypatch.setattr(tailscale.subprocess, "run", R)
    st = tailscale.status()
    assert st.running and st.ip == "100.90.1.2" and st.name == "my-pc.tail1234.ts.net"

    out["BackendState"] = "NeedsLogin"
    out["Self"]["TailscaleIPs"] = []
    monkeypatch.setattr(tailscale, "_routed_ip", lambda: None)
    st = tailscale.status()
    assert not st.running and st.ip is None and "NeedsLogin" in st.error


def test_a_body_nobody_reads_does_not_spoil_the_next_request(srv):
    import http.client

    c = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=10)
    headers = {"X-Token": srv.token, "Content-Type": "application/json"}
    c.request("POST", "/api/phone/pair/cancel", body=b'{"x": 1}', headers=headers)   # reads no body
    assert c.getresponse().read() and True
    c.request("GET", "/api/phone", headers=headers)                                  # same connection
    r = c.getresponse()
    assert r.status == 200 and json.loads(r.read())["enabled"] is False
    c.close()


def test_a_phone_switches_between_an_edit_and_its_original(srv):
    from PIL import Image
    camera = srv.lib / "DCIM" / "Camera"
    make_photo(camera / "IMG_1234.JPG", color=(120, 80, 40))
    Image.open(camera / "IMG_1234.JPG").crop((0, 0, 700, 500)).save(camera / "IMG_E1234.JPG")
    call(srv, "POST", "/api/phone/settings", {"enabled": True})
    call(srv, "POST", "/api/roots", {"path": str(srv.lib)})
    wait_idle(srv.indexer)
    with srv.db() as c:
        edits.update(c, force=True)
    key = pair(srv)

    items = ask(srv, "GET", "/api/media?limit=50", key=key)[1]["items"]
    stacked = [it for it in items if it.get("stacked")]
    assert len(items) == 2 and len(stacked) == 1     # the fixture's photo, and the edit with the original behind it
    edit = stacked[0]["id"]
    d = ask(srv, "GET", f"/api/media/{edit}", key=key)[1]
    assert [(v["role"], v["label"]) for v in d["versions"]] == [("edited", "Edited"), ("original", "Original")]
    orig = d["versions"][1]["id"]
    # Edited / Original on the phone shows the original: its details, picture and star.
    assert ask(srv, "GET", f"/api/media/{orig}", key=key)[1]["versions"] == d["versions"]
    assert ask(srv, "GET", f"/preview/{orig}", key=key, query_key=True)[0] == 200
    assert ask(srv, "POST", "/api/favorite", {"ids": [orig], "on": True}, key=key)[0] == 200
    assert ask(srv, "GET", f"/api/media/{orig}", key=key)[1]["favorite"] is True
    assert ask(srv, "GET", f"/api/media/{edit}", key=key)[1]["favorite"] is False


def test_the_phone_page_has_the_version_switch():
    """m.js shows Edited / Original from the viewer's versions, and its texts are in German."""
    from test_i18n import UI, _dictionary
    js = (UI / "m.js").read_text(encoding="utf-8")
    assert "d.versions" in js and "fillViewer(v.id)" in js and "stacked" in js
    d = _dictionary()
    for text in ("Edited", "Edited {0}", "Original", "Versions",
                 "The original, before it was edited. The library shows the edit.",
                 "Edited: the original is behind it (open it to switch)"):
        assert text in d, text


def send(srv, key, name, data, mtime_ms=None):
    """An upload as the phone page sends it: the file is the body, its name and date in the address."""
    from urllib.parse import urlencode
    host, port = srv.phone_address
    q = {"name": name, **({"mtime": str(mtime_ms)} if mtime_ms else {})}
    req = urllib.request.Request(f"http://{host}:{port}/api/phone/upload?{urlencode(q)}", method="POST", data=data,
                                 headers={"X-Token": key, "Content-Type": "application/octet-stream"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def test_a_phone_uploads_photos_into_the_library(srv, tmp_path):
    call(srv, "POST", "/api/phone/settings", {"enabled": True})
    call(srv, "POST", "/api/roots", {"path": str(srv.lib)})
    wait_idle(srv.indexer)
    key = pair(srv, "Anna’s iPhone")
    shot = tmp_path / "shot.jpg"
    make_photo(shot, color=(10, 160, 90))
    data = shot.read_bytes()

    # Off until turned on on the PC.
    assert ask(srv, "GET", "/api/phone/me", key=key)[1]["upload"] is False
    assert send(srv, key, "IMG_0001.JPG", data)[0] == 403
    st = call(srv, "POST", "/api/phone/settings", {"upload": True})[1]
    assert st["upload"]["on"] and st["upload"]["root"] and st["upload"]["path"].endswith("Phone uploads")
    assert ask(srv, "GET", "/api/phone/me", key=key)[1]["upload"] is True

    srv.UPLOAD_SCAN_DELAY_S = 0.1
    status, r = send(srv, key, "IMG_0001.JPG", data, mtime_ms=1714566645000)
    assert status == 200 and r == {"status": "saved", "name": "IMG_0001.JPG"}
    saved = srv.lib / "Phone uploads" / "Anna’s iPhone" / "IMG_0001.JPG"
    assert saved.read_bytes() == data and int(saved.stat().st_mtime) == 1714566645
    assert not [p for p in saved.parent.iterdir() if p.name.startswith(".")]     # no half-written file left

    # The folder is scanned a moment later; the photo is in the library, also on the phone.
    time.sleep(0.5)
    wait_idle(srv.indexer)
    items = ask(srv, "GET", "/api/media?limit=50", key=key)[1]["items"]
    assert len(items) == 2, items                                                # the fixture's photo and the upload

    # The same photo again (another name, too) is not saved twice; a different one with a taken name is.
    assert send(srv, key, "IMG_0001 copy.JPG", data)[1]["status"] == "known"
    other = tmp_path / "other.jpg"
    make_photo(other, color=(90, 10, 200))
    assert send(srv, key, "IMG_0001.JPG", other.read_bytes())[1] == {"status": "saved", "name": "IMG_0001 (2).JPG"}
    assert saved.read_bytes() == data                                            # never overwritten

    # Only photos and videos, only a name (no way out of the folder).
    assert send(srv, key, "notes.txt", b"hello")[0] == 415
    status, r = send(srv, key, "../../../evil.heic", b"\0\0\0\x18ftypheic" + b"x" * 100)
    assert status == 200 and r["name"] == "evil.heic"
    assert (srv.lib / "Phone uploads" / "Anna’s iPhone" / "evil.heic").exists()

    # The folder chosen must be in the library.
    assert call(srv, "POST", "/api/phone/settings", {"upload_root": 999})[0] == 400


def test_upload_names_are_safe_everywhere():
    assert phone.clean_name("a/b\\c:d*?.jpg") == "c_d__.jpg"
    assert phone.clean_name("CON.jpg") == "_CON.jpg"
    assert phone.clean_name("  ") == "Phone"
    assert phone.clean_name("x" * 300 + ".heic").endswith(".heic") and len(phone.clean_name("x" * 300 + ".heic")) <= 150


def test_the_phone_page_has_upload_in_german():
    from test_i18n import UI, _dictionary
    js = (UI / "m.js").read_text(encoding="utf-8")
    assert "/api/phone/upload" in js and "xhr.upload.onprogress" in js
    d = _dictionary()
    for text in ("Upload to your PC", "Choose photos and videos", "Upload from the phone", "Already there", "Upload done"):
        assert text in d, text


def send_piece(srv, key, name, data, upload_id, offset, total):
    """A piece of an upload, as the Android app sends it."""
    from urllib.parse import urlencode
    host, port = srv.phone_address
    q = {"name": name, "id": upload_id, "offset": str(offset), "total": str(total)}
    req = urllib.request.Request(f"http://{host}:{port}/api/phone/upload?{urlencode(q)}", method="POST", data=data,
                                 headers={"X-Token": key, "Content-Type": "application/octet-stream"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def test_the_app_uploads_in_pieces_and_skips_what_the_pc_has(srv, tmp_path):
    from imagesorter import content_id
    call(srv, "POST", "/api/phone/settings", {"enabled": True})
    call(srv, "POST", "/api/roots", {"path": str(srv.lib)})
    wait_idle(srv.indexer)
    key = pair(srv, "Pixel 8")
    call(srv, "POST", "/api/phone/settings", {"upload": True})
    srv.UPLOAD_SCAN_DELAY_S = 0.1

    # Which photos does the PC have? The fixture's photo, by the id the phone works out the same way.
    have = content_id.content_id(srv.lib / "DCIM" / "Camera" / "IMG_20240501_123045.jpg")
    status, r = ask(srv, "POST", "/api/phone/known", {"ids": [have, "c1:" + "0" * 32, 5]}, key=key)
    assert status == 200 and r == {"known": [have]}

    shot = tmp_path / "shot.jpg"
    make_photo(shot, color=(200, 40, 40))
    data = shot.read_bytes()
    uid = "a1b2c3d4e5f6"
    assert ask(srv, "GET", f"/api/phone/upload/have?id={uid}", key=key)[1] == {"have": 0}
    cut = len(data) // 2
    assert send_piece(srv, key, "PXL_1.jpg", data[:cut], uid, 0, len(data)) == (200, {"status": "partial", "have": cut})
    assert ask(srv, "GET", f"/api/phone/upload/have?id={uid}", key=key)[1] == {"have": cut}
    # The connection dropped and the app sends the second half again from the wrong place: told where to go on.
    status, r = send_piece(srv, key, "PXL_1.jpg", data[cut + 10:], uid, cut + 10, len(data))
    assert status == 409 and r["have"] == cut
    status, r = send_piece(srv, key, "PXL_1.jpg", data[cut:], uid, cut, len(data))
    assert status == 200 and r == {"status": "saved", "name": "PXL_1.jpg"}
    folder = srv.lib / "Phone uploads" / "Pixel 8"
    assert (folder / "PXL_1.jpg").read_bytes() == data
    assert not [p for p in folder.iterdir() if p.name.startswith(".")]
    assert send_piece(srv, key, "x.jpg", b"x", "../../bad", 0, 1)[0] == 400

    # The app says what it backs up; the PC lists it with the phone, and counts what arrived.
    assert ask(srv, "POST", "/api/phone/backup", {"app": "Android 0.10.0", "on": True,
                                                   "summary": "Camera, videos too, only on Wi-Fi"}, key=key)[0] == 200
    st = call(srv, "GET", "/api/phone")[1]
    d = st["devices"][0]
    assert d["app"] == "Android 0.10.0" and d["backup"] and d["summary"].startswith("Camera") and d["uploads"] == 1
    assert d["last_upload"] and st["android"]["url"].endswith(".apk") and st["android"]["qr"].startswith("<svg")
    assert call(srv, "DELETE", f"/api/phone/devices/{d['id']}")[0] == 200
    with srv.db() as conn:
        assert conn.execute("SELECT COUNT(*) FROM phone_backup").fetchone()[0] == 0


def test_a_phone_sees_travel_and_sets_home_only_when_allowed(srv):
    call(srv, "POST", "/api/phone/settings", {"enabled": True})
    key = pair(srv)
    status, r = ask(srv, "GET", "/api/travel", key=key)
    assert status == 200 and "trips" in r
    lisbon = {"lat": 38.7108, "lon": -9.1365, "name": "Lisbon", "cc": "PT"}
    status, r = ask(srv, "POST", "/api/travel/home", {"home": lisbon}, key=key)
    assert status == 200 and r["home"]["name"] == "Lisbon"
    call(srv, "POST", "/api/phone/settings", {"edit": False})
    assert ask(srv, "POST", "/api/travel/home", {"home": None}, key=key)[0] == 403
    assert ask(srv, "GET", "/api/travel")[0] == 401          # not paired


def test_the_app_sends_stars_and_albums_set_on_the_phone(srv):
    call(srv, "POST", "/api/phone/settings", {"enabled": True})
    call(srv, "POST", "/api/roots", {"path": str(srv.lib)})
    wait_idle(srv.indexer)
    key = pair(srv)
    hexid = ask(srv, "GET", "/api/media?limit=5", key=key)[1]["items"][0]["id"]
    later = "ab" * 16          # sent with the backup, not scanned on the PC yet: kept for when it is

    status, r = ask(srv, "POST", "/api/phone/marks", {"star": [hexid, later], "albums": [
        {"pc": None, "name": "Holiday", "was": None, "add": [hexid, later]},
        {"pc": None, "name": "Empty", "was": None}]}, key=key)
    assert status == 200 and r["albums"][1] == {"pc": None, "name": None}      # nothing in it: not made
    holiday = r["albums"][0]["pc"]
    assert r["albums"][0]["name"] == "Holiday"
    assert ask(srv, "GET", f"/api/media/{hexid}", key=key)[1]["favorite"] is True
    with srv.db() as conn:
        assert conn.execute("SELECT 1 FROM favorites WHERE content_id=?", ("c1:" + later,)).fetchone()
        assert conn.execute("SELECT COUNT(*) FROM album_items WHERE album_id=?", (holiday,)).fetchone()[0] == 2

    # Renamed on the phone: the PC's name stays (albums are renamed on the PC only, as on the phone page).
    r = ask(srv, "POST", "/api/phone/marks", {"albums": [{"pc": holiday, "name": "Lisbon", "was": "Holiday"}]}, key=key)[1]
    assert r["albums"] == [{"pc": holiday, "name": "Holiday"}]
    call(srv, "POST", f"/api/albums/{holiday}", {"name": "Lisbon 2024"})
    r = ask(srv, "POST", "/api/phone/marks", {"albums": [{"pc": holiday, "name": "Porto", "was": "Holiday",
                                                          "remove": [later]}]}, key=key)[1]
    assert r["albums"] == [{"pc": holiday, "name": "Lisbon 2024"}]
    # A phone album with the name of one on the PC goes into that one.
    r = ask(srv, "POST", "/api/phone/marks", {"albums": [{"pc": 999, "name": "lisbon 2024", "add": [hexid]}]}, key=key)[1]
    assert r["albums"][0]["pc"] == holiday
    assert ask(srv, "POST", "/api/phone/marks", {"unstar": [hexid]}, key=key)[0] == 200
    assert ask(srv, "GET", f"/api/media/{hexid}", key=key)[1]["favorite"] is False
    assert ask(srv, "POST", "/api/phone/marks", {"star": ["nope"]}, key=key)[0] == 400

    call(srv, "POST", "/api/phone/settings", {"edit": False})
    assert ask(srv, "POST", "/api/phone/marks", {"star": [hexid]}, key=key)[0] == 403


def test_download_and_share_a_jpeg_copy(srv):
    """Download / Share in the phone viewer: the file as it is, or a JPEG copy of one phones may not open."""
    make_photo(srv.lib / "Scans" / "scan.tif", size=(600, 800), exif_orientation=6)   # stored on its side
    call(srv, "POST", "/api/phone/settings", {"enabled": True})
    call(srv, "POST", "/api/roots", {"path": str(srv.lib)})
    wait_idle(srv.indexer)
    key = pair(srv)
    items = ask(srv, "GET", "/api/media?limit=5", key=key)[1]["items"]
    by_kind = {}
    for it in items:
        d = ask(srv, "GET", f"/api/media/{it['id']}", key=key)[1]
        by_kind[d["files"][0]["path"].rsplit(".", 1)[1]] = d
    assert by_kind["jpg"]["jpeg_copy"] is False and by_kind["tif"]["jpeg_copy"] is True

    tif = by_kind["tif"]["id"]
    host, port = srv.phone_address
    req = urllib.request.Request(f"http://{host}:{port}/jpeg/{tif}?download=1&t={key}",
                                 headers={"Host": f"my-pc.tail1234.ts.net:{port}"})
    with urllib.request.urlopen(req, timeout=30) as r:
        assert r.headers["Content-Type"] == "image/jpeg"
        assert r.headers["Content-Disposition"].endswith("scan.jpg")
        raw = r.read()
    from PIL import Image
    import io
    img = Image.open(io.BytesIO(raw))
    assert img.format == "JPEG" and img.size == (800, 600)         # turned upright
    assert 0x0112 not in img.getexif()
    assert (srv.data_dir / "jpeg" / f"{tif}.jpg").is_file()        # kept for a second tap
    assert ask(srv, "GET", f"/jpeg/{tif}")[0] == 401                # only with the phone's key
    jpg = by_kind["jpg"]["id"]
    status, raw = ask(srv, "GET", f"/file/{jpg}?download=1", key=key, query_key=True)
    assert status == 200 and raw[:2] == b"\xff\xd8"


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
def test_a_phone_marks_a_video_moment_for_the_clip_bin(srv):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=160x120:rate=10", "-t", "3",
                    "-c:v", "mpeg4", str(srv.lib / "clip.mp4")], check=True)
    call(srv, "POST", "/api/phone/settings", {"enabled": True})
    call(srv, "POST", "/api/roots", {"path": str(srv.lib)})
    wait_idle(srv.indexer)
    key = pair(srv)
    with srv.db() as c:
        hexid = c.execute("SELECT content_id FROM files WHERE name='clip.mp4'").fetchone()[0][3:]
    r = ask(srv, "POST", "/api/clips", {"id": hexid, "at": 1}, key=key)
    assert r[0] == 200 and r[1]["bin"] == 1
    assert call(srv, "GET", "/api/clips")[1]["bin"][0]["source"] == "phone"
    assert ask(srv, "POST", "/api/clips/export", {"bin": True}, key=key)[0] in (403, 404)     # saving stays on the PC
    call(srv, "POST", "/api/phone/settings", {"edit": False})
    assert ask(srv, "POST", "/api/clips", {"id": hexid, "at": 2}, key=key)[0] == 403
