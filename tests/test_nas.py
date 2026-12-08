"""Server mode (ImageSorter on a NAS): the password, logins, the shared folders, /m, and downloads."""

from __future__ import annotations

import http.client
import json

import pytest

from imagesorter import jobs, nas
from imagesorter.server import AppServer

from test_app import make_photo, server, wait_idle  # noqa: F401 - the server fixture


class Browser:
    """Requests as a browser on another computer makes them: any host name, a cookie, no token."""

    def __init__(self, srv):
        self.srv, self.cookie = srv, None

    def go(self, method, path, body=None, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.srv.port, timeout=10)
        h = {"Host": f"nas.local:{self.srv.port}", "User-Agent": "Mozilla/5.0 (Windows NT 10.0) Firefox/133.0",
             **(headers or {})}
        if body is not None:
            h["Content-Type"] = "application/json"
        if self.cookie:
            h["Cookie"] = f"{nas.COOKIE}={self.cookie}"
        c.request(method, path, body=json.dumps(body) if body is not None else None, headers=h)
        r = c.getresponse()
        raw = r.read()
        if (set_cookie := r.getheader("Set-Cookie")) and set_cookie.startswith(nas.COOKIE + "="):
            self.cookie = set_cookie.split(";", 1)[0].split("=", 1)[1] or None
        data = json.loads(raw) if r.getheader("Content-Type", "").startswith("application/json") else raw
        c.close()
        return r.status, data, r


@pytest.fixture
def nas_server(tmp_path, resolver, monkeypatch):
    jobs.set_stages([])
    photos = tmp_path / "photos"
    make_photo(photos / "Holiday" / "IMG_0001.jpg")
    (photos / "Holiday" / "Beach").mkdir()
    (photos / ".hidden").mkdir()
    (tmp_path / "elsewhere").mkdir()
    resolver.plug("vol-nas", tmp_path)
    mode = nas.ServerMode(folders=[photos], setup_code="ABCD-1234-EF56")
    s = AppServer(tmp_path / "data", resolver_factory=lambda: resolver, server=mode)
    s.start()
    yield s
    s.stop()


def test_first_visit_chooses_the_password_with_the_code_from_the_log(nas_server):
    b = Browser(nas_server)
    status, _, r = b.go("GET", "/")
    assert status == 303 and r.getheader("Location") == "/login"
    assert b.go("GET", "/login")[0] == 200 and b.go("GET", "/ui/login.js")[0] == 200
    assert b.go("GET", "/api/state")[0] == 401
    assert b.go("GET", "/api/server")[1]["setup"] is True

    assert b.go("POST", "/api/login", {"password": "long enough", "code": "WRONG"})[0] == 403
    assert b.go("POST", "/api/login", {"password": "short", "code": "abcd-1234-ef56"})[0] == 400
    assert b.cookie is None
    status, _, r = b.go("POST", "/api/login", {"password": "long enough", "code": "abcd-1234-ef56"})
    assert status == 200 and b.cookie and "HttpOnly" in r.getheader("Set-Cookie") and "SameSite=Strict" in r.getheader("Set-Cookie")
    assert b.go("GET", "/api/server")[1]["setup"] is False

    status, st, _ = b.go("GET", "/api/state")
    assert status == 200 and st["server"]["folders"][0].endswith("photos") and st["server"]["login"]["name"] == "Firefox on Windows"
    assert b.go("GET", "/")[0] == 200
    status, page, _ = b.go("GET", "/m")
    assert status == 200 and b"m.js" in page
    assert b.go("GET", "/api/phone/me")[0] == 200            # the phone page's routes work with the login

    other = Browser(nas_server)                               # the code works only once
    assert other.go("POST", "/api/login", {"password": "another one", "code": "ABCD-1234-EF56"})[0] == 403
    assert other.go("POST", "/api/login", {"password": "long enough"})[0] == 200
    logins = b.go("GET", "/api/server/logins")[1]
    assert len(logins["logins"]) == 2
    mine = logins["me"]
    theirs = next(x["id"] for x in logins["logins"] if x["id"] != mine)
    assert b.go("DELETE", f"/api/server/logins/{theirs}")[0] == 200
    assert other.go("GET", "/api/state")[0] == 401

    assert b.go("POST", "/api/server/password", {"old": "nope", "new": "something new"})[0] == 403
    assert b.go("POST", "/api/server/password", {"old": "long enough", "new": "something new"})[0] == 200
    assert b.go("POST", "/api/server/logout", {})[0] == 200
    assert b.cookie is None
    assert b.go("POST", "/api/login", {"password": "long enough"})[0] == 403
    assert b.go("POST", "/api/login", {"password": "something new"})[0] == 200


def test_a_password_from_the_environment(tmp_path, resolver):
    mode = nas.ServerMode(folders=[tmp_path], password="from the env")
    s = AppServer(tmp_path / "data", resolver_factory=lambda: resolver, server=mode)
    s.start()
    try:
        b = Browser(s)
        assert b.go("GET", "/api/server")[1]["setup"] is False
        assert b.go("POST", "/api/login", {"password": "wrong"})[0] == 403
        assert b.go("POST", "/api/login", {"password": "from the env"})[0] == 200
        assert b.go("POST", "/api/server/password", {"old": "from the env", "new": "changed here"})[0] == 400
        assert b.go("GET", "/api/state")[1]["server"]["password_from_env"] is True
    finally:
        s.stop()


def test_too_many_wrong_passwords_wait(tmp_path, resolver, monkeypatch):
    monkeypatch.setattr(nas, "MAX_FAILS", 2)
    monkeypatch.setattr("imagesorter.server.time.sleep", lambda s: None)
    s = AppServer(tmp_path / "data", resolver_factory=lambda: resolver,
                  server=nas.ServerMode(folders=[tmp_path], password="right one"))
    s.start()
    try:
        b = Browser(s)
        assert [b.go("POST", "/api/login", {"password": "x"})[0] for _ in range(3)] == [403, 403, 429]
        assert b.go("POST", "/api/login", {"password": "right one"})[0] == 429
    finally:
        s.stop()


def test_only_shared_folders_can_be_browsed_added_and_downloaded(nas_server, tmp_path):
    b = Browser(nas_server)
    b.go("POST", "/api/login", {"password": "long enough", "code": "ABCD-1234-EF56"})
    top = b.go("GET", "/api/server/browse")[1]
    assert top["path"] is None and [f["path"] for f in top["folders"]] == [str((tmp_path / "photos").resolve())]
    inside = b.go("GET", "/api/server/browse?path=" + top["folders"][0]["path"])[1]
    assert [f["name"] for f in inside["folders"]] == ["Holiday"] and inside["parent"] is None   # hidden folders left out
    deeper = b.go("GET", "/api/server/browse?path=" + inside["folders"][0]["path"])[1]
    assert [f["name"] for f in deeper["folders"]] == ["Beach"] and deeper["parent"] == inside["path"]
    assert b.go("GET", f"/api/server/browse?path={tmp_path / 'elsewhere'}")[0] == 403
    assert b.go("GET", f"/api/server/browse?path={tmp_path / 'photos' / '..' / 'elsewhere'}")[0] == 403

    assert b.go("POST", "/api/roots", {"path": str(tmp_path / "elsewhere")})[0] == 403
    status, r, _ = b.go("POST", "/api/roots", {"path": str(tmp_path / "photos" / "Holiday")})
    assert status == 200 and r["created"]
    wait_idle(nas_server.indexer)
    items = b.go("GET", "/api/media")[1]["items"]
    assert len(items) == 1
    hexid = items[0]["id"]
    status, raw, resp = b.go("GET", f"/file/{hexid}?download=1")
    assert status == 200 and raw[:2] == b"\xff\xd8"
    assert "attachment" in resp.getheader("Content-Disposition") and "IMG_0001.jpg" in resp.getheader("Content-Disposition")
    assert b.go("POST", f"/api/media/{hexid}/open", {})[0] == 400      # nothing opens on the NAS itself
    assert Browser(nas_server).go("GET", f"/file/{hexid}")[0] == 401    # not logged in

    # Copy out on a NAS: a zip to download, once, only when logged in.
    status, r, _ = b.go("POST", "/api/copyout", {"ids": [hexid], "layout": "date", "name": "Holiday"})
    assert status == 200 and r["count"] == 1 and r["zip"].startswith("/api/copyout/zip/")
    assert Browser(nas_server).go("GET", r["zip"])[0] == 401
    status, raw, resp = b.go("GET", r["zip"])
    assert status == 200 and "Holiday.zip" in resp.getheader("Content-Disposition")
    import io
    import zipfile

    names = zipfile.ZipFile(io.BytesIO(raw)).namelist()
    assert len(names) == 1 and names[0].endswith("/IMG_0001.jpg")
    assert b.go("GET", r["zip"])[0] == 404                               # used up
    assert b.go("POST", "/api/index/move", {"folder": str(tmp_path)})[0] == 400


def test_password_hashes():
    stored = nas.hash_password("correct horse")
    assert stored.startswith("scrypt$") and "correct" not in stored
    assert nas.verify_password("correct horse", stored)
    assert not nas.verify_password("wrong", stored) and not nas.verify_password("x", "garbage")
    assert nas.browser_name("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0) AppleWebKit Version/17.0 Mobile Safari/604.1") == "Safari on iPhone"


def test_claude_desktop_on_a_pc_searches_the_library_on_the_nas(nas_server, tmp_path, monkeypatch):
    from imagesorter import claude, mcp

    b = Browser(nas_server)
    b.go("POST", "/api/login", {"password": "long enough", "code": "ABCD-1234-EF56"})
    b.go("POST", "/api/roots", {"path": str(tmp_path / "photos")})
    wait_idle(nas_server.indexer)
    st = b.go("GET", "/api/claude")[1]
    assert st["server"] is True and st["desktop"] is None and st["keys"] == []
    status, made, _ = b.go("POST", "/api/claude/keys", {"name": "Living room PC"})
    assert status == 200 and made["key"].startswith("isk_") and made["keys"][0]["name"] == "Living room PC"
    key = made["key"]
    url = f"http://127.0.0.1:{nas_server.port}"

    # The key opens the Claude tools, and nothing else; a wrong key nothing at all.
    bearer = Browser(nas_server)
    auth = {"Authorization": f"Bearer {key}"}
    assert bearer.go("POST", "/api/claude/tool", {"name": "library_overview"}, headers=auth)[1]["isError"]   # off on the NAS
    b.go("POST", "/api/claude/settings", {"enabled": True})
    r = bearer.go("POST", "/api/claude/tool", {"name": "library_overview", "arguments": {}}, headers=auth)[1]
    assert not r["isError"] and "1" in r["content"][0]["text"]
    for method, path in (("GET", "/api/state"), ("GET", "/api/claude"), ("POST", "/api/claude/keys"),
                         ("GET", "/api/media"), ("POST", "/api/claude/try")):
        assert bearer.go(method, path, {} if method == "POST" else None, headers=auth)[0] == 401, path
    assert bearer.go("POST", "/api/claude/tool", {"name": "library_overview"},
                     headers={"Authorization": "Bearer isk_wrong"})[0] == 401

    # The bridge on the PC, as Claude Desktop starts it with --nas.
    srv = mcp.Server(tmp_path / "pc-data", claude.Remote(url, key))
    tools = srv.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})["result"]["tools"]
    assert {t["name"] for t in tools} == claude.TOOL_NAMES
    r = srv.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                    "params": {"name": "search", "arguments": {"query": "IMG_0001"}}})["result"]
    assert not r["isError"] and "IMG_0001" in r["content"][0]["text"]
    assert b.go("GET", "/api/claude")[1]["log"][0]["tool"] == "search"            # listed on the NAS

    # Removed on the NAS: the bridge says so.
    b.go("DELETE", f"/api/claude/keys/{made['keys'][0]['id']}")
    r = srv.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "search", "arguments": {}}})
    assert r["result"]["isError"] and "did not accept the key" in r["result"]["content"][0]["text"]
    bad = mcp.Server(tmp_path / "pc-data", claude.Remote("http://127.0.0.1:9", "isk_x"))
    r = bad.handle({"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "search", "arguments": {}}})
    assert r["result"]["isError"] and "Could not reach" in r["result"]["content"][0]["text"]
    monkeypatch.delenv(claude.KEY_ENV, raising=False)
    assert mcp.main(["--nas", url, "--data-dir", str(tmp_path / "pc-data")]) == 2      # no key


def test_a_pc_connects_claude_desktop_to_the_nas(nas_server, server, tmp_path, monkeypatch):  # noqa: F811
    from imagesorter import claude

    for var in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "XDG_CONFIG_HOME"):    # not the real Claude Desktop
        monkeypatch.setenv(var, str(tmp_path / "home" / var.lower()))

    from test_app import call

    b = Browser(nas_server)
    b.go("POST", "/api/login", {"password": "long enough", "code": "ABCD-1234-EF56"})
    b.go("POST", "/api/claude/settings", {"enabled": True})
    key = b.go("POST", "/api/claude/keys", {"name": "PC"})[1]["key"]
    url = f"127.0.0.1:{nas_server.port}"

    st = call(server, "GET", "/api/claude")[1]["desktop"]
    path = __import__("pathlib").Path(st["configs"][0]["path"])
    path.parent.mkdir(parents=True)
    assert call(server, "POST", "/api/claude/desktop", {"nas": {"url": url, "key": "isk_wrong"}})[0] == 400
    assert not path.exists()
    status, r, _ = call(server, "POST", "/api/claude/desktop", {"nas": {"url": url, "key": key}})
    assert status == 200 and r["desktop"]["nas"] == f"http://{url}" and r["desktop"]["added"]
    entry = __import__("json").loads(path.read_text(encoding="utf-8"))["mcpServers"]["imagesorter"]
    assert entry["args"][-2:] == ["--nas", f"http://{url}"] and entry["env"] == {claude.KEY_ENV: key}
    # Back to the library on this PC.
    r = call(server, "POST", "/api/claude/desktop", {})[1]
    assert r["desktop"]["nas"] is None and r["desktop"]["added"]


def test_behind_a_trusted_proxy_wrong_passwords_count_per_visitor(tmp_path, resolver, monkeypatch):
    monkeypatch.setattr(nas, "MAX_FAILS", 2)
    monkeypatch.setattr("imagesorter.server.time.sleep", lambda s: None)
    mode = nas.ServerMode(folders=[tmp_path], password="right one", proxies=nas.parse_proxies("127.0.0.1"))
    s = AppServer(tmp_path / "data", resolver_factory=lambda: resolver, server=mode)
    s.start()
    try:
        b = Browser(s)
        stranger = {"X-Forwarded-For": "203.0.113.9"}
        assert [b.go("POST", "/api/login", {"password": "x"}, stranger)[0] for _ in range(3)] == [403, 403, 429]
        # The owner, through the same proxy from another address, is not locked out.
        assert b.go("POST", "/api/login", {"password": "right one"}, {"X-Forwarded-For": "198.51.100.4"})[0] == 200
        # A made-up address in front of the real one does not get the stranger more tries.
        assert b.go("POST", "/api/login", {"password": "x"}, {"X-Forwarded-For": "1.2.3.4, 203.0.113.9"})[0] == 429
    finally:
        s.stop()


def test_forwarded_for_is_believed_only_from_a_trusted_proxy():
    mode = nas.ServerMode(folders=[], proxies=nas.parse_proxies("172.16.0.0/12, 10.0.0.1"))
    assert mode.client("172.17.0.1", "203.0.113.9") == "203.0.113.9"
    assert mode.client("172.17.0.1", "203.0.113.9, 10.0.0.1") == "203.0.113.9"     # two proxies
    assert mode.client("192.168.1.5", "203.0.113.9") == "192.168.1.5"               # not a proxy: ignored
    assert mode.client("172.17.0.1", None) == "172.17.0.1"
    assert nas.ServerMode(folders=[]).client("172.17.0.1", "203.0.113.9") == "172.17.0.1"   # none set
    with pytest.raises(ValueError):
        nas.parse_proxies("my-proxy")
