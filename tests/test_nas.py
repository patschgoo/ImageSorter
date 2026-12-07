"""Server mode (ImageSorter on a NAS): the password, logins, the shared folders, /m, and downloads."""

from __future__ import annotations

import http.client
import json

import pytest

from imagesorter import jobs, nas
from imagesorter.server import AppServer

from test_app import make_photo, wait_idle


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
