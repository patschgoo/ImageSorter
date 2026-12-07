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


# -- HTTPS for the phone page --------------------------------------------------------------
# Tailscale can get a real certificate (Let's Encrypt) for this PC's MagicDNS name, once HTTPS is
# turned on for the tailnet (admin console, DNS page, "Enable HTTPS"). With it the phone page is
# a secure page: phones offer to install it as an app. The certificate lasts 90 days; `tailscale
# cert` hands back the one it keeps until it is nearly used up, so asking once a day is cheap.

CERT_TIMEOUT_S = 180


class CertError(Exception):
    pass


def cert(name: str, folder) -> tuple[str, str]:
    """Ask Tailscale for a certificate for `name`; returns (cert file, key file) in `folder`."""
    from pathlib import Path

    exe = cli()
    if not exe:
        raise CertError("Tailscale is not installed on this PC.")
    if not name or not name.endswith(".ts.net"):
        raise CertError("This PC has no Tailscale name (MagicDNS is off): HTTPS needs one.")
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    crt, key = folder / "phone.crt", folder / "phone.key"
    from imagesorter.tools import CREATE_NO_WINDOW

    try:
        r = subprocess.run([exe, "cert", "--cert-file", str(crt), "--key-file", str(key), name],
                           capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=CERT_TIMEOUT_S, creationflags=CREATE_NO_WINDOW)
    except (OSError, subprocess.SubprocessError) as e:
        raise CertError(f"Could not ask Tailscale for a certificate: {e}") from e
    out = (r.stderr or "") + (r.stdout or "")
    if r.returncode != 0 or not crt.is_file() or not key.is_file():
        low = out.lower()
        if "https" in low and ("enable" in low or "not enabled" in low or "support" in low):
            raise CertError("HTTPS is not turned on for your Tailscale network. Turn it on once at "
                            "login.tailscale.com → DNS → HTTPS Certificates → Enable HTTPS, then try again.")
        if "access" in low and "denied" in low:
            raise CertError("Tailscale did not let ImageSorter ask for a certificate (access denied). "
                            "Sign in to Tailscale on this PC with your own Windows account.")
        raise CertError("Tailscale could not get a certificate: " + (out.strip().splitlines() or ["no answer"])[-1])
    return str(crt), str(key)
