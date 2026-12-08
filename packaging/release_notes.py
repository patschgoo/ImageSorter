"""Print the release notes for one version: its section of CHANGELOG.md plus how to install.

    python packaging/release_notes.py 0.3.0 > notes.md
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

INSTALL = """
## Install

1. Download **ImageSorter-{v}-setup.exe** below and open it.
2. Windows may warn that the app is from an unknown publisher, because it is not
   signed yet: click **More info**, then **Run anyway**.
3. No administrator rights are needed. ImageSorter installs for you alone and
   appears in the Start menu.

Installing a newer version keeps your library index, the people you named and the
downloaded models. To try it without installing, use the zip: unpack it anywhere
and open `ImageSorter.exe`.

On an Android phone, download **ImageSorter-{v}-android.apk** below (or scan the QR code in
ImageSorter, Settings → Phone) and open it; Android asks once whether your browser may
install apps. Then pair it with the PC like the phone page. iPhones use the phone page.

Needs 64-bit Windows 10 (version 1903 or newer) or Windows 11. A graphics card that
supports DirectX 12 makes smart search, faces and speech faster; without one,
everything runs on the processor.
"""


def notes(version: str, changelog: str) -> str:
    m = re.search(rf"^## {re.escape(version)}\b[^\n]*\n(.*?)(?=^## |\Z)", changelog, re.S | re.M)
    if not m:
        raise SystemExit(f"CHANGELOG.md has no section for {version}")
    return m.group(1).strip() + "\n" + INSTALL.format(v=version)


if __name__ == "__main__":
    root = Path(__file__).resolve().parent.parent
    sys.stdout.write(notes(sys.argv[1], (root / "CHANGELOG.md").read_text(encoding="utf-8")))
