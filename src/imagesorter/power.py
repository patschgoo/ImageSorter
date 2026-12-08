"""The PC while ImageSorter works: kept awake, out of the way of games, and wakeable from the phone.

- keep_awake (Settings, on at first): while indexing or sorting folders runs, Windows is asked not to go
  to sleep (SetThreadExecutionState). The screen may still turn off. On battery, a laptop sleeps as usual.
- pause_for_games (Settings, on at first): before each batch of an AI step (smart search, faces, speech,
  descriptions), ImageSorter looks whether a game is running: a full-screen Direct3D program
  (SHQueryUserNotificationState), or the NVIDIA graphics card busy with something else. Then the step
  waits and gives the graphics card's memory back until the game is closed.
- Wake from the phone: the PC tells its paired phones the network card's address (MAC), so the Android
  app can send a "magic packet" on the home Wi-Fi to switch the PC on (Wake-on-LAN). This works only at
  home: a sleeping PC is not on Tailscale.
"""

from __future__ import annotations

import ctypes
import ipaddress
import json
import logging
import os
import shutil
import subprocess
import sys
import threading
import time
from contextlib import contextmanager

from imagesorter import tools

log = logging.getLogger(__name__)

IS_WINDOWS = sys.platform == "win32"
ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
GPU_BUSY_PERCENT = 60
GAME_CHECK_EVERY_S = 20.0
QUNS_BUSY = 2                      # a full-screen program (not only games)
QUNS_RUNNING_D3D_FULL_SCREEN = 3   # a full-screen Direct3D program: a game
QUNS_PRESENTATION_MODE = 4

# -- keep awake ---------------------------------------------------------------------------------------

_awake_lock = threading.Lock()
_awake_count = 0


def on_battery() -> bool:
    if not IS_WINDOWS:
        return False

    class Status(ctypes.Structure):
        _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte),
                    ("BatteryLifePercent", ctypes.c_ubyte), ("SystemStatusFlag", ctypes.c_ubyte),
                    ("BatteryLifeTime", ctypes.c_ulong), ("BatteryFullLifeTime", ctypes.c_ulong)]

    s = Status()
    try:
        if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(s)):
            return False
    except (AttributeError, OSError):
        return False
    return s.ACLineStatus == 0


def _set_state(flags: int) -> bool:
    if not IS_WINDOWS:
        return False
    try:
        return bool(ctypes.windll.kernel32.SetThreadExecutionState(ctypes.c_uint(flags)))
    except (AttributeError, OSError):
        return False


@contextmanager
def awake(enabled: bool = True):
    """While inside: Windows does not go to sleep by itself (when plugged in). Works across threads:
    the request is held by a small thread of its own as long as anyone is inside."""
    global _awake_count
    if not enabled or not IS_WINDOWS:
        yield
        return
    with _awake_lock:
        _awake_count += 1
        first = _awake_count == 1
    if first:
        threading.Thread(target=_hold_awake, name="keep-awake", daemon=True).start()
    try:
        yield
    finally:
        with _awake_lock:
            _awake_count -= 1


def _hold_awake() -> None:
    """Renews the request every minute (it belongs to this thread) and drops it when nobody needs it."""
    held = False
    while True:
        with _awake_lock:
            needed = _awake_count > 0
        want = needed and not on_battery()
        if want and not held:
            held = _set_state(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)
        elif not want and held:
            _set_state(ES_CONTINUOUS)
            held = False
        if not needed:
            return
        time.sleep(60 if held else 30)


def awake_now() -> bool:
    with _awake_lock:
        return _awake_count > 0


# -- games ----------------------------------------------------------------------------------------------

_game_cache: tuple[float, str | None] = (0.0, None)
_game_lock = threading.Lock()


def _fullscreen() -> int | None:
    if not IS_WINDOWS:
        return None
    state = ctypes.c_int(0)
    try:
        if ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(state)) != 0:
            return None
    except (AttributeError, OSError):
        return None
    return state.value


def _nvidia_smi() -> str | None:
    exe = shutil.which("nvidia-smi")
    if exe is None and IS_WINDOWS:
        for cand in (r"C:\Windows\System32\nvidia-smi.exe", r"C:\Program Files\NVIDIA Corporation\NVSMI\nvidia-smi.exe"):
            if os.path.isfile(cand):
                return cand
    return exe


def gpu_busy_percent() -> int | None:
    """How busy the NVIDIA graphics card is now (the lowest of three looks a moment apart), or None."""
    exe = _nvidia_smi()
    if not exe:
        return None
    lows = []
    for i in range(3):
        try:
            out = subprocess.run([exe, "--query-gpu=utilization.gpu", "--format=csv,noheader,nounits"],
                                 capture_output=True, timeout=10, check=False, creationflags=tools.CREATE_NO_WINDOW)
            lows.append(max(int(x) for x in out.stdout.decode().split()))
        except (OSError, ValueError, subprocess.SubprocessError):
            return None
        if i < 2:
            time.sleep(0.7)
    return min(lows)


def game_running(*, ours_idle: bool = True) -> str | None:
    """What keeps the graphics card busy, in words, or None. ours_idle: ImageSorter itself is between two
    batches, so a busy card means someone else uses it. Looked at no more than every 20 seconds."""
    global _game_cache
    with _game_lock:
        at, why = _game_cache
        if time.time() - at < GAME_CHECK_EVERY_S:
            return why
        why = None
        if _fullscreen() == QUNS_RUNNING_D3D_FULL_SCREEN:
            why = "fullscreen"
        elif ours_idle and IS_WINDOWS:
            busy = gpu_busy_percent()
            if busy is not None and busy >= GPU_BUSY_PERCENT:
                why = "gpu"
        _game_cache = (time.time(), why)
        return why


def forget_game_check() -> None:
    global _game_cache
    with _game_lock:
        _game_cache = (0.0, None)


# -- Wake-on-LAN --------------------------------------------------------------------------------------

# Get-NetAdapter -Physical leaves out Tailscale, Hyper-V, VPNs and other adapters that are not a real card.
_PS_ADAPTERS = (
    "Get-NetAdapter -Physical | Where-Object Status -eq 'Up' | ForEach-Object { $a = $_; "
    "Get-NetIPAddress -InterfaceIndex $a.ifIndex -AddressFamily IPv4 -ErrorAction SilentlyContinue | "
    "ForEach-Object { [pscustomobject]@{ name = $a.Name; mac = $a.MacAddress; ip = $_.IPAddress; "
    "prefix = $_.PrefixLength; media = [string]$a.PhysicalMediaType } } } | ConvertTo-Json -Compress"
)
_LINUX_SKIP = ("lo", "tailscale", "docker", "veth", "br-", "virbr", "tun", "tap", "wg", "zt")


def _adapters_raw() -> list[dict]:
    """[{name, mac, ip, prefix, media}] of the network cards that are up."""
    if IS_WINDOWS:
        try:
            out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", _PS_ADAPTERS],
                                 capture_output=True, timeout=30, check=False, creationflags=tools.CREATE_NO_WINDOW)
            data = json.loads(out.stdout.decode("utf-8", "replace") or "[]")
        except (OSError, ValueError, subprocess.SubprocessError):
            return []
        return [data] if isinstance(data, dict) else [d for d in data if isinstance(d, dict)]
    exe = shutil.which("ip")
    if not exe:
        return []
    try:
        out = subprocess.run([exe, "-j", "addr"], capture_output=True, timeout=10, check=False)
        data = json.loads(out.stdout.decode() or "[]")
    except (OSError, ValueError, subprocess.SubprocessError):
        return []
    rows = []
    for d in data:
        name = d.get("ifname", "")
        if name.startswith(_LINUX_SKIP) or "UP" not in d.get("flags", []):
            continue
        for a in d.get("addr_info", []):
            if a.get("family") == "inet":
                rows.append({"name": name, "mac": d.get("address"), "ip": a.get("local"), "prefix": a.get("prefixlen"),
                             "media": "802.11" if name.startswith("wl") else ""})
    return rows


def lan_adapters() -> list[dict]:
    """The PC's own network cards on a home network: [{name, mac, ip, broadcast, wifi}], cable first."""
    out = []
    seen = set()
    for a in _adapters_raw():
        mac = str(a.get("mac") or "").replace("-", ":").upper()
        try:
            net = ipaddress.IPv4Network(f"{a.get('ip')}/{int(a.get('prefix') or 24)}", strict=False)
            ip = ipaddress.IPv4Address(str(a.get("ip")))
        except ValueError:
            continue
        if (len(mac) != 17 or mac == "00:00:00:00:00:00" or mac in seen or not ip.is_private or ip.is_loopback
                or ip.is_link_local or ip in ipaddress.IPv4Network("100.64.0.0/10")):
            continue
        seen.add(mac)
        wifi = "802.11" in str(a.get("media") or "") or "wi" in str(a.get("name") or "").lower()[:2]
        out.append({"name": str(a.get("name") or ""), "mac": mac, "ip": str(ip), "broadcast": str(net.broadcast_address),
                    "wifi": bool(wifi)})
    out.sort(key=lambda a: (a["wifi"], a["name"]))
    return out


_adapters_cache: tuple[float, list[dict]] = (0.0, [])


def lan_adapters_cached(max_age: float = 3600) -> list[dict]:
    global _adapters_cache
    at, value = _adapters_cache
    if time.time() - at > max_age:
        value = lan_adapters()
        _adapters_cache = (time.time(), value)
    return value


def wake_armed() -> list[str] | None:
    """The devices Windows lets wake the PC (powercfg), or None where that cannot be asked."""
    if not IS_WINDOWS:
        return None
    try:
        out = subprocess.run(["powercfg", "/devicequery", "wake_armed"], capture_output=True, timeout=15,
                             check=False, creationflags=tools.CREATE_NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return None
    names = [ln.strip() for ln in out.stdout.decode("utf-8", "replace").splitlines() if ln.strip()]
    return [n for n in names if n.upper() != "NONE"]


def magic_packet(mac: str) -> bytes:
    raw = bytes.fromhex(mac.replace(":", "").replace("-", ""))
    if len(raw) != 6:
        raise ValueError("A MAC address has 6 bytes.")
    return b"\xff" * 6 + raw * 16
