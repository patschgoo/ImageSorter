"""The phone page: its own listener, pairing a phone, a phone's key, read-only access, Syncthing folders."""

import json
import socket
import time
import urllib.error
import urllib.request

import pytest

from imagesorter import jobs, phone, tailscale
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
