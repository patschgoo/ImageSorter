ImageSorter
===========

Start:   from the Start menu, or double-click ImageSorter.exe
         (keep the whole folder together: the exe needs the files next to it)
Update:  Settings > About > "Check for updates", then run the new setup.
         Your index, people and models are kept.

First time: click "Add a folder" and pick where your photos and videos are
(phone backups, WhatsApp/Telegram folders, external drives). ImageSorter
finds new files on every start and makes the previews in the background.

Smart search: when indexing is done, click "Turn on" in the banner (or
Settings > Smart search). It downloads the search model once (504 MB) and
then lets you describe what you are looking for, like "dog in the snow".
Text in screenshots and receipts becomes searchable too (Windows' own text
recognition, no download).

Ask Claude: in Settings > Ask Claude you can let Claude Desktop search your
library ("Add to Claude Desktop"). It is off until you turn it on; Settings
lists everything that was shared.

Ask on this PC: once the description model is downloaded, the "Ask" button
in the search box answers a question with the model on this PC.

Phone: Settings > Phone shows your library in your phone's browser, at home
and away, through Tailscale (tailscale.com; install it on the PC and the
phone). Pair the phone by scanning the QR code. If Windows asks whether
ImageSorter may use the network, allow it. New phone photos arrive by
themselves through a Syncthing folder (Settings > Phone explains how).
With HTTPS turned on in your Tailscale network, the phone page can be
installed as an app ("Add to Home screen").

USB sticks and memory cards have no Recycle Bin: what you put away there
goes into a folder named "bin" on that drive. Clean up > Bin on drives puts
it back or deletes it for good.

Light theme and German: Settings > Appearance.

Your files are never changed, moved or uploaded. Everything stays on this PC
(unless you turn on Ask Claude; the phone page only reaches your own phone).
The index and previews are kept in %LOCALAPPDATA%\ImageSorter
(delete that folder to start over; uninstalling asks whether to delete it).

If Windows shows "Windows protected your PC": click "More info", then
"Run anyway". This appears because the app is not signed yet.

Needs Windows 10 or 11 with Microsoft Edge WebView2 (part of Windows 11;
on Windows 10 it comes with Microsoft Edge). Included helper programs:
ExifTool (folder "exiftool") and FFmpeg (folder "ffmpeg", GPL-3.0; see
ffmpeg\SOURCE.txt). See THIRD-PARTY-NOTICES.txt and the folder "licenses".

ImageSorter is free software under the GNU General Public License,
version 3 or later (LICENSE.txt), without any warranty. Source code:
https://github.com/patschgoo/ImageSorter
