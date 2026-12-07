"""The tray icon while ImageSorter runs in the background (Start with Windows).

Open shows the window, Check for new files starts a scan, Quit closes ImageSorter.
Needs pystray (Windows only); without it there is no tray icon and closing the window quits.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path

log = logging.getLogger(__name__)

ICON = Path(__file__).resolve().parent / "ui" / "icon-192.png"


class Tray:
    def __init__(self, on_open: Callable[[], None], on_check: Callable[[], None], on_quit: Callable[[], None]):
        self._icon = None
        self.on_open, self.on_check, self.on_quit = on_open, on_check, on_quit

    def start(self) -> bool:
        try:
            import pystray
            from PIL import Image
        except ImportError:
            return False
        menu = pystray.Menu(
            pystray.MenuItem("Open ImageSorter", lambda: self.on_open(), default=True),
            pystray.MenuItem("Check for new files", lambda: self.on_check()),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit ImageSorter", lambda: self.on_quit()),
        )
        try:
            self._icon = pystray.Icon("ImageSorter", Image.open(ICON), "ImageSorter", menu)
            self._icon.run_detached()
        except Exception:  # noqa: BLE001 - no tray on this system: the window works as before
            log.warning("no tray icon", exc_info=True)
            self._icon = None
            return False
        return True

    @property
    def running(self) -> bool:
        return self._icon is not None

    def stop(self) -> None:
        if self._icon is not None:
            try:
                self._icon.stop()
            except Exception:  # noqa: BLE001
                pass
            self._icon = None
