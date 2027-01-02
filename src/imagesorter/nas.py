"""Server mode: ImageSorter on a NAS (or any always-on Linux box), used from a browser.

    imagesorter-server --data-dir /data --folders /photos --port 8642

The app is the same as on a PC. What changes:

- It listens on every address of the machine (the LAN; Tailscale too, if the NAS has it),
  so it is protected by a password. A browser logs in once and stays logged in with a
  cookie of its own (HttpOnly, SameSite=Strict); Settings lists those browsers and logs one out.
- The password comes from IMAGESORTER_PASSWORD, or is chosen in the browser on first use with
  a set-up code that is printed in the server's log (so only someone who can read the log,
  i.e. the NAS's owner, can choose it).
- Folders are added by clicking through the folders under --folders (the photo shares mounted
  into the container); nothing outside them can be added or served.
- There is no "Open" or "Show in folder" on a NAS: files are downloaded instead. The phone page
  is the same server at /m, with the same login.
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import http.cookies
import ipaddress
import logging
import os
import secrets
import signal
import sqlite3
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from imagesorter.db import get_setting, now, set_setting, transaction

log = logging.getLogger("imagesorter.nas")

COOKIE = "imagesorter_login"
LOGIN_DAYS = 365
MAX_FAILS = 10            # wrong passwords from one address in FAIL_WINDOW before it must wait
FAIL_WINDOW = 600.0
MIN_PASSWORD = 8
DEFAULT_PORT = 8642


@dataclass
class ServerMode:
    folders: list[Path]
    password: str | None = None                 # from the environment; else the one chosen in the browser
    proxies: list = field(default_factory=list)  # IMAGESORTER_TRUSTED_PROXIES: reverse proxies in front of it
    setup_code: str = field(default_factory=lambda: "-".join(secrets.token_hex(2).upper() for _ in range(3)))
    _fails: dict[str, list[float]] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    # -- the password ------------------------------------------------------------------------
    def needs_setup(self, conn: sqlite3.Connection) -> bool:
        return not self.password and not get_setting(conn, "server_password")

    def check_password(self, conn: sqlite3.Connection, password: str) -> bool:
        if self.password:
            return hmac.compare_digest(password.encode(), self.password.encode())
        stored = get_setting(conn, "server_password")
        return bool(stored) and verify_password(password, stored)

    def set_password(self, conn: sqlite3.Connection, password: str) -> None:
        if self.password:
            raise ValueError("The password is set with IMAGESORTER_PASSWORD on the server; change it there.")
        if len(password) < MIN_PASSWORD:
            raise ValueError(f"Use at least {MIN_PASSWORD} characters.")
        with transaction(conn):
            set_setting(conn, "server_password", hash_password(password))

    def client(self, peer: str, forwarded_for: str | None) -> str:
        """Who is logging in: the connecting address, or, when that is a trusted reverse proxy, the address
        the proxy says it got the request from (the last one in X-Forwarded-For that is not a proxy itself).
        Without this, everyone coming through the proxy would share one count of wrong passwords."""
        if not self.proxies or not self._is_proxy(peer):
            return peer
        for hop in reversed([a.strip() for a in (forwarded_for or "").split(",") if a.strip()]):
            if not self._is_proxy(hop):
                return hop
        return peer

    def _is_proxy(self, address: str) -> bool:
        try:
            ip = ipaddress.ip_address(address.split("%", 1)[0])
        except ValueError:
            return False
        if ip.version == 6 and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        return any(ip in net for net in self.proxies)

    def too_many_fails(self, who: str) -> bool:
        with self._lock:
            recent = [t for t in self._fails.get(who, []) if time.time() - t < FAIL_WINDOW]
            self._fails[who] = recent
            return len(recent) >= MAX_FAILS

    def failed(self, who: str) -> None:
        with self._lock:
            self._fails.setdefault(who, []).append(time.time())

    # -- folders ---------------------------------------------------------------------------
    def allowed(self, path: str | Path) -> bool:
        p = Path(os.path.realpath(path))
        return any(p == base or base in p.parents for base in self._bases())

    def _bases(self) -> list[Path]:
        return [Path(os.path.realpath(f)) for f in self.folders]

    def browse(self, path: str | None) -> dict:
        """The folders inside `path` (or the shared folders themselves), for the folder picker."""
        if not path:
            return {"path": None, "parent": None,
                    "folders": [{"name": str(b), "path": str(b)} for b in self._bases() if b.is_dir()]}
        if not self.allowed(path) or not os.path.isdir(path):
            raise PermissionError("This folder is not one of the folders shared with ImageSorter.")
        from imagesorter.scanner import storable

        real = Path(os.path.realpath(path))
        try:
            names = sorted((e.name for e in os.scandir(real) if e.is_dir() and not e.name.startswith(".") and storable(e.name)),
                           key=str.lower)
        except OSError as e:
            raise PermissionError(f"Cannot open this folder: {e.strerror or e}") from e
        parent = None if real in self._bases() else str(real.parent)
        return {"path": str(real), "parent": parent,
                "folders": [{"name": n, "path": str(real / n)} for n in names[:2000]]}


# -- passwords and logins ------------------------------------------------------------------------
def parse_proxies(text: str) -> list:
    """'172.17.0.1, 10.0.0.0/8' → the networks; a ValueError names the one that is not an address."""
    out = []
    for part in text.replace(";", ",").split(","):
        part = part.strip()
        if part:
            try:
                out.append(ipaddress.ip_network(part, strict=False))
            except ValueError:
                raise ValueError(f"{part!r} is not an address or a network like 172.17.0.0/16") from None
    return out


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return f"scrypt$16384$8$1${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        kind, n, r, p, salt, digest = stored.split("$")
        if kind != "scrypt":
            return False
        got = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p), dklen=32)
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(got.hex(), digest)


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def new_login(conn: sqlite3.Connection, name: str) -> str:
    key = secrets.token_urlsafe(32)
    with transaction(conn):
        conn.execute("INSERT INTO web_logins(name, key_hash, created_at, last_seen) VALUES (?,?,?,?)",
                     (name[:80] or "A browser", _hash(key), now(), now()))
    return key


def login_for(conn: sqlite3.Connection, key: str | None) -> dict | None:
    if not key:
        return None
    r = conn.execute("SELECT login_id, name, created_at, last_seen FROM web_logins WHERE key_hash=?",
                     (_hash(key),)).fetchone()
    if r is None or now() - r["created_at"] > LOGIN_DAYS * 86400:
        return None
    if now() - (r["last_seen"] or 0) > 300:
        conn.execute("UPDATE web_logins SET last_seen=? WHERE login_id=?", (now(), r["login_id"]))
    return {"id": r["login_id"], "name": r["name"]}


def logins(conn: sqlite3.Connection) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT login_id AS id, name, created_at, last_seen FROM web_logins ORDER BY last_seen DESC")]


def remove_login(conn: sqlite3.Connection, login_id: int) -> bool:
    with transaction(conn):
        return conn.execute("DELETE FROM web_logins WHERE login_id=?", (login_id,)).rowcount > 0


def cookie_key(header: str | None) -> str | None:
    if not header:
        return None
    jar = http.cookies.SimpleCookie()
    try:
        jar.load(header)
    except http.cookies.CookieError:
        return None
    return jar[COOKIE].value if COOKIE in jar else None


def set_cookie(key: str, secure: bool) -> str:
    return (f"{COOKIE}={key}; Path=/; Max-Age={LOGIN_DAYS * 86400}; HttpOnly; SameSite=Strict"
            + ("; Secure" if secure else ""))


def clear_cookie() -> str:
    return f"{COOKIE}=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict"


def browser_name(user_agent: str) -> str:
    ua = user_agent or ""
    device = next((d for d, k in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"),
                                   ("Windows", "Windows"), ("Mac", "Mac OS"), ("Linux", "Linux")) if k in ua), "")
    browser = next((b for b, k in (("Edge", "Edg/"), ("Firefox", "Firefox/"), ("Chrome", "Chrome/"),
                                    ("Safari", "Safari/")) if k in ua), "A browser")
    return f"{browser} on {device}" if device else browser


# -- running it ----------------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="imagesorter-server", description="ImageSorter on a NAS: use it from a browser.")
    p.add_argument("--data-dir", default=os.environ.get("IMAGESORTER_DATA", "/data"),
                   help="where the index, previews and models are kept (default /data)")
    p.add_argument("--folders", default=os.environ.get("IMAGESORTER_FOLDERS", "/photos"),
                   help="the folders that may be added, separated by ':' (default /photos)")
    p.add_argument("--host", default=os.environ.get("IMAGESORTER_HOST", "0.0.0.0"))  # noqa: S104 - a server
    p.add_argument("--port", type=int, default=int(os.environ.get("IMAGESORTER_PORT", DEFAULT_PORT)))
    args = p.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s", stream=sys.stdout)
    data = Path(args.data_dir)
    data.mkdir(parents=True, exist_ok=True)
    from imagesorter.app import SingleInstance
    from imagesorter.server import AppServer

    lock = SingleInstance(data)
    if not lock.acquire():
        print(f"ImageSorter is already running with the index in {data}.", file=sys.stderr)
        return 1
    folders = [Path(f) for f in args.folders.split(":") if f.strip()]
    for f in folders:
        if not f.is_dir():
            log.warning("The folder %s does not exist (is it mounted?)", f)
    try:
        proxies = parse_proxies(os.environ.get("IMAGESORTER_TRUSTED_PROXIES") or "")
    except ValueError as e:
        print(f"IMAGESORTER_TRUSTED_PROXIES: {e}", file=sys.stderr)
        return 1
    mode = ServerMode(folders=folders, password=os.environ.get("IMAGESORTER_PASSWORD") or None, proxies=proxies)
    srv = AppServer(data, host=args.host, port=args.port, server=mode)
    srv.start()
    with srv.db() as conn:
        setup = mode.needs_setup(conn)
    print(f"ImageSorter is running on port {srv.port}. Open http://<this NAS>:{srv.port}/ in a browser.", flush=True)
    if setup:
        print(f"First time: choose a password there with this set-up code: {mode.setup_code}", flush=True)
    srv.indexer.start()

    done = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: done.set())
    while not done.wait(3600):
        srv.indexer.start()          # look for new files once an hour
    print("Stopping…", flush=True)
    srv.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
