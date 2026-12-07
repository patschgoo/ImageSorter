"""Check a running ImageSorter container the way a browser uses it (CI and by hand).

    python packaging/docker_smoke.py http://127.0.0.1:8642 <password> <folder inside the container>

Logs in, checks that nothing works without the login, adds the folder through the folder
picker's API, waits for the indexing and downloads one file. Exits 0 when all is well.
"""

from __future__ import annotations

import http.cookiejar
import json
import sys
import time
import urllib.error
import urllib.request


def main(base: str, password: str, folder: str) -> int:
    jar = http.cookiejar.CookieJar()
    web = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    bare = urllib.request.build_opener()

    def call(method, path, body=None, opener=web):
        req = urllib.request.Request(base + path, method=method, headers={"Content-Type": "application/json"},
                                     data=json.dumps(body).encode() if body is not None else None)
        try:
            with opener.open(req, timeout=30) as r:
                raw = r.read()
                return r.status, (json.loads(raw) if r.headers.get_content_type() == "application/json" else raw)
        except urllib.error.HTTPError as e:
            return e.code, None

    for _ in range(60):                                   # the container is starting
        try:
            if call("GET", "/api/server")[0] == 200:
                break
        except OSError:
            pass
        time.sleep(1)
    status, info = call("GET", "/api/server")
    check(status == 200 and info["setup"] is False, f"server info: {status} {info}")
    check(call("GET", "/api/state", opener=bare)[0] == 401, "the API needs a login")
    check(call("POST", "/api/login", {"password": "wrong password"})[0] == 403, "a wrong password is refused")
    check(call("POST", "/api/login", {"password": password})[0] == 200, "logging in works")
    status, st = call("GET", "/api/state")
    check(status == 200 and st["server"] and st["setup"]["exiftool"] and st["setup"]["ffmpeg"],
          f"state with ExifTool and FFmpeg: {st and st['setup']}")
    status, top = call("GET", "/api/server/browse")
    check(status == 200 and top["folders"], f"shared folders: {top}")
    check(call("POST", "/api/roots", {"path": "/etc"})[0] == 403, "folders outside the shared ones are refused")
    check(call("POST", "/api/roots", {"path": folder})[0] == 200, "adding the folder works")
    end = time.time() + 600
    while time.time() < end:
        st = call("GET", "/api/state")[1]
        if not st["indexer"]["running"] and st["library"]["media"]:
            break
        time.sleep(2)
    items = call("GET", "/api/media")[1]["items"]
    check(len(items) >= 2, f"indexed: {len(items)} items")
    check(all(i["thumb"] for i in items), "every item has a preview")
    status, raw = call("GET", f"/file/{items[0]['id']}?download=1")
    check(status == 200 and len(raw) > 100, "downloading a file works")
    status, page = call("GET", "/m")
    check(status == 200 and b"m.js" in page, "the phone page is served at /m")
    print(f"OK: {len(items)} items indexed and served")
    return 0


def check(ok: bool, what: str) -> None:
    print(("ok    " if ok else "FAILED ") + what, flush=True)
    if not ok:
        raise SystemExit(1)


if __name__ == "__main__":
    raise SystemExit(main(*sys.argv[1:4]))
