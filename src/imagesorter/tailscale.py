"""Finding this PC's Tailscale address, so the phone page can be offered there only.

Tailscale (tailscale.com) puts the PC and the phone in one private network, at
home and away, encrypted end to end (WireGuard). ImageSorter does not talk to
Tailscale's servers; it only asks the Tailscale program on this PC for its
address and name.
"""

from __future__ import annotations

import ipaddress
import json
import logging
import os
import shutil
import socket
import subprocess
from dataclasses import dataclass, field

from imagesorter.paths import IS_WINDOWS

log = logging.getLogger(__name__)

CGNAT = ipaddress.ip_network("100.64.0.0/10")      # where Tailscale's IPv4 addresses are
MAGIC_DNS = "100.100.100.100"                       # Tailscale's own resolver, only reachable through it


@dataclass
class Status:
    installed: bool = False
    running: bool = False
    ip: str | None = None
    name: str | None = None          # MagicDNS name, e.g. "my-pc.tail1234.ts.net"
    other_ips: list[str] = field(default_factory=list)
    error: str | None = None

    def as_dict(self) -> dict:
        return {"installed": self.installed, "running": self.running, "ip": self.ip, "name": self.name,
                "error": self.error}


def cli() -> str | None:
    found = shutil.which("tailscale")
    if found:
        return found
    if IS_WINDOWS:
        for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
            if base and os.path.isfile(os.path.join(base, "Tailscale", "tailscale.exe")):
                return os.path.join(base, "Tailscale", "tailscale.exe")
    return None


def is_tailscale_ip(ip: str) -> bool:
    try:
        return ipaddress.ip_address(ip) in CGNAT
    except ValueError:
        return False


def _routed_ip() -> str | None:
    """The address this PC would use to reach Tailscale's resolver: its Tailscale address,
    if Tailscale is up (nothing is sent: a UDP socket only picks a route)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect((MAGIC_DNS, 53))
            ip = s.getsockname()[0]
    except OSError:
        return None
    return ip if is_tailscale_ip(ip) else None


def status(timeout: float = 5) -> Status:
    st = Status()
    exe = cli()
    st.installed = exe is not None
    if exe:
        try:
            from imagesorter.tools import CREATE_NO_WINDOW

            r = subprocess.run([exe, "status", "--json"], capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=timeout, creationflags=CREATE_NO_WINDOW)
            data = json.loads(r.stdout or "{}")
            me = data.get("Self") or {}
            st.running = data.get("BackendState") == "Running"
            ips = [ip for ip in me.get("TailscaleIPs") or [] if is_tailscale_ip(ip)]
            if ips:
                st.ip, st.other_ips = ips[0], ips[1:]
            name = (me.get("DNSName") or "").rstrip(".")
            st.name = name or None
            if not st.running:
                st.error = f"Tailscale is {data.get('BackendState') or 'not running'}: open it and sign in."
        except (OSError, ValueError, subprocess.SubprocessError) as e:
            st.error = f"Could not ask Tailscale: {e}"
            log.warning("tailscale status failed", exc_info=True)
    if st.ip is None:
        st.ip = _routed_ip()
        if st.ip:
            st.running, st.error = True, None
    return st
