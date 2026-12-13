# ImageSorter

A semantic photo and video indexer for personal libraries on Windows: describe a moment in plain
words and jump to the exact second. All analysis runs locally (first target: an RTX 3060 Ti with
8 GB; other GPUs and CPU-only PCs get smaller models). Originals stay on local and USB drives. An
Android phone gets its own app: it backs up new photos to the PC and searches the library (over
Tailscale), or sorts the phone's own photos without a PC; an iPhone uses a page in its browser.
It can also run on a NAS, in Docker, and be used from any browser: [docs/NAS.md](docs/NAS.md).

It is meant to work for anyone's library, including the photos and videos that arrive through
WhatsApp, Telegram and other messaging apps, which have no EXIF dates.

- Install: [below](#install), per device; using it: [docs/GETTING_STARTED.md](docs/GETTING_STARTED.md); on a NAS: [docs/NAS.md](docs/NAS.md)
- Research, component choices and build plan: [docs/RESEARCH.md](docs/RESEARCH.md)
- Feature map (what is built, what comes next): https://claude.ai/artifact/W6PYxkQqXWZkRTiV7pyeJo
- Screen by screen (screenshots of the app in use): https://claude.ai/artifact/Ex9hTPaVeS2A9EG7jVYL31

## Install

Pick the line that fits your device. Everything ImageSorter needs (ExifTool, FFmpeg, the list of
towns) comes with it; the AI models are downloaded once, inside the app, when you turn a feature on.

| Device | What to install | Guide |
|---|---|---|
| Windows 10 or 11 PC or laptop | `ImageSorter-<version>-setup.exe` | below |
| Windows PC, photos on a NAS | the same setup on the PC; nothing on the NAS | below |
| NAS (Synology, QNAP, TrueNAS, Unraid, any Docker) | the Docker container | [docs/NAS.md](docs/NAS.md) |
| Android phone | `ImageSorter-<version>-android.apk` from the release (or the QR code in Settings → Phone) | below |
| iPhone (or any phone) | nothing to install: a page in the browser | below |
| Linux or macOS | from the source code (for the technically minded) | below |

### Windows PC or laptop

1. Open the [newest release](https://github.com/patschgoo/ImageSorter/releases/latest) and
   download **ImageSorter-&lt;version&gt;-setup.exe**.
2. Open it. Windows may say it protected your PC, because the app is not signed yet: click
   **More info**, then **Run anyway**.
3. No administrator rights are needed: it installs for you alone and appears in the Start menu.
4. Open ImageSorter, click **Add folder** and choose the folders with your photos and videos.

Needs 64-bit Windows 10 (1903 or newer) or Windows 11. The index needs about 25 KB of previews
per photo or video (250 MB per 10,000), plus 0.5 to 3 GB for the AI models you turn on. A graphics
card with DirectX 12 (NVIDIA, AMD or Intel) makes the AI features faster; without one they run on
the processor.

- **Updates:** Settings → About → **Check for updates**, then **Update now**: one click, your index
  and everything you did are kept. It installs only a setup whose checksum is in the release's
  list signed with ImageSorter's release key. **Check once a week** is a switch there (off at first).
- **Start with Windows** (Settings → Starting and running, off at first): ImageSorter waits in
  the tray and picks up new photos by itself.
- **Without installing:** the release also has `ImageSorter-<version>-windows-x64.zip`. Unpack it to a
  folder that stays put and open `ImageSorter.exe` (this one updates by downloading the new zip).
- **Uninstall:** Windows Settings → Apps. Your photos are never touched; it asks whether to delete
  the index too.

More in [docs/GETTING_STARTED.md](docs/GETTING_STARTED.md).

### Windows PC with the photos on a NAS

Install ImageSorter on the PC as above. Make sure Explorer can open the share (for example
`\\nas\photos`, with *Remember my credentials* ticked), then **Add folder** and pick the share
or its mapped drive. The index and the AI stay on the PC, which is usually much faster than a NAS;
the photos stay where they are. Details: [docs/NAS.md](docs/NAS.md), last section.

### NAS in Docker

ImageSorter runs on the NAS itself and is used from any browser at home, also when the PC is off.
It needs Docker; 8 GB of memory is comfortable with the AI features on. NAS models with Intel or
AMD processors and 64-bit ARM ones work. The AI is much slower on a NAS than on a PC.

- **Synology** (DSM 7.2 or newer): Container Manager → Project → Create, with this repository's
  `docker-compose.yml`
- **QNAP:** Container Station → Applications → Create, paste `docker-compose.yml`
- **TrueNAS SCALE:** Apps → Install via YAML
- **Unraid, OpenMediaVault or any Linux with Docker:** `docker compose up -d --build` in the folder with the files

Then open `http://<your NAS>:8642` and set a password with the set-up code from the container's
log. Step by step, with the paths to change: [docs/NAS.md](docs/NAS.md).

### Phone (Android or iPhone)

**Android:** install `ImageSorter-<version>-android.apk` from the
[newest release](https://github.com/patschgoo/ImageSorter/releases/latest) (Settings → Phone on
the PC shows a QR code for it; Android asks once to allow apps from this source). It works on its
own (**On this phone**: your photos sorted by kind, stars, albums, places, Clean up) or paired
with the PC, where it also backs up new photos by itself and opens the phone page. It updates
itself from the release page. Not tested on a real phone yet: please report what does not work.

**iPhone, or any phone:** the phone uses a page in its browser, served by ImageSorter on your PC
(or NAS). It can search, scroll the timeline, play videos, show your places on a globe and a map,
open albums, star photos or add them to albums, upload photos and set pins (each can be switched
off on the PC).

1. Install **Tailscale** (free) on the PC and on the phone, signed in with the same account. It
   connects only your own devices, at home and away. Settings → Phone → **Install** installs it on
   the PC; **For the phone…** shows QR codes to the app stores.
2. In ImageSorter: Settings → **Phone** → turn it on and scan the QR code with the phone.
3. To install it as an app, turn on HTTPS for your Tailscale network once: at
   [login.tailscale.com](https://login.tailscale.com) → **DNS** → **HTTPS Certificates** → *Enable
   HTTPS*. ImageSorter then gets a certificate from Tailscale and the phone page moves to a secure
   `https://` address by itself. In the phone's browser: **Add to Home screen** (Chrome: ⋮ menu;
   Safari: the Share button), and it opens like an app.

On a NAS, open `http://<your NAS>:8642/m` instead (the same password).

**Getting new phone photos onto the PC without cables:**

- **Any phone, from the phone page:** turn on Settings → Phone → **Upload from the phone** and
  choose a library folder. The upload button at the top of the phone page sends photos and videos
  in full quality (HEIC and HEVC as they are) into `Phone uploads/<phone>` there; photos the
  library already has are skipped. iPhone: in the photo picker, **Options** → **Current** keeps
  HEIC. Android: the gallery picker leaves out the location, so pick from **Choose files** →
  `DCIM/Camera` when the place matters.
- **Android:** the ImageSorter app's **Backup to PC** sends new photos and videos by itself
  (chosen folders, Wi-Fi only or while charging if you like). Syncthing still works instead:
  install **Syncthing** on the PC (Settings → Phone → **Install** does it with
  winget) and **Syncthing-Fork** from F-Droid on the phone (the original Android app was
  discontinued), let it copy the camera folder to a folder on the PC and add that folder to
  ImageSorter. It is checked every 2 minutes. Settings → Phone explains the steps.
- **iPhone:** there is no official Syncthing for iOS. Use **iCloud for Windows** (Photos, with
  *Download originals*) and add its iCloud Photos folder, or import with the cable (Windows Photos
  app → Import) into a folder that ImageSorter watches.

### Linux or macOS, from source

There is no ready package. With [uv](https://docs.astral.sh/uv/), Python 3.11 or newer,
ExifTool and FFmpeg installed (`apt install libimage-exiftool-perl ffmpeg`, or
`brew install exiftool ffmpeg`):

```sh
git clone https://github.com/patschgoo/ImageSorter && cd ImageSorter
uv run imagesorter-app --browser     # the app, in your web browser
uv run imagesorter-server --data-dir ~/imagesorter-data --folders ~/Pictures   # NAS-style, with a password
```

Everything works except text in pictures (it uses the OCR built into Windows) and the graphics card
(DirectML is Windows only; the AI runs on the processor). Start with Windows, the tray and the
installer are Windows only too.

## Status

**There is a Windows app with an installer**:
[download the newest release](https://github.com/patschgoo/ImageSorter/releases/latest)
(`ImageSorter-<version>-setup.exe`, no administrator rights needed). It opens its own window. Add your folders; it indexes
them in the background, makes previews, and shows everything as a timeline you can filter by
photo or video, source (camera, WhatsApp, Telegram, screenshots...) and date: a calendar with
a picture on each day, a year at a glance, and a date rail to jump through the years. ExifTool and FFmpeg
are included, so there is nothing else to install. More in
[docs/GETTING_STARTED.md](docs/GETTING_STARTED.md); what changed in each version:
[CHANGELOG.md](CHANGELOG.md).

Under it, **milestone 1 (skeleton)**:

- Scanner that recognises drives by volume GUID, not drive letter, so unplugged USB drives stay
  in the index and a drive that comes back as F: instead of E: is still the same drive
- Content IDs: moved, renamed and copied files are recognised and not indexed twice
- One SQLite index file with a resumable job queue (versioned steps, retries, Ctrl+C safe)
- Metadata step (ExifTool): date with time zone, GPS, camera, size, duration
- Dates and sources from file names for WhatsApp, Telegram, Signal, Messenger, screenshots and
  phone cameras

**Milestone 2 (smart search)** is built into the app:

- Describe what you are looking for ("dog in the snow", "ein Zug am Bahnhof", "receipt") and get the
  best matches first, in English, German and many other languages (SigLIP 2, run locally with ONNX
  Runtime; DirectML uses any graphics card on Windows, otherwise the processor)
- Videos are looked at every 2 seconds, so a search opens a video at the matching moment
- "Find similar" for any photo or video moment
- Text in pictures (screenshots, receipts, signs) is read with the OCR built into Windows and is
  searchable; words in file and folder names count too
- The model is a one-time download (504 MB, or 1.6 GB for the "Best" model), pinned and checked,
  and resumes after an interrupted connection; nothing is uploaded
- A new indexing step, "Making pictures searchable", runs in the background with the others and can be
  paused and resumed like them

**Milestone 5 (people and places)** came next, ahead of audio:

- **People** (turn on once; downloads 39 MB of face models): faces in photos and videos are found
  and grouped into people on this PC (YuNet and SFace via ONNX Runtime, on the processor). Give a
  person a name, merge two groups that are the same person, or remove a wrong face in the viewer;
  corrections are kept when new photos arrive. Search by name: `Anna`, `Anna beach`
- **Places** without the internet: every photo with GPS gets its town and country from a list of
  162,000 towns that ships with the app (GeoNames). Camera photos without GPS get their place from
  the phone photos taken around them (within two hours, or before and after them in the same town
  or country), from their folder's name (`2019 Mallorca`), from their folder mates, or from you
  (**Set place…**). Camera clocks that were off are found with photos of the same moment from the
  phone, and corrected. Search `Lisbon`, `Lissabon`, `Mallorca` or `Portugal`, or browse the
  **Places** screen: a world map with photo clusters (Natural Earth, drawn offline) and a list of
  countries and towns
- Names and places combine with the rest of a search: `Anna in Lisbon`, `dog Munich`

**Milestone 3 (speech and sounds)** completes search in videos:

- **What is said** (turn on once): every video's speech is written down with the second it was said,
  in about 100 languages (Whisper large-v3-turbo; Silero VAD skips the quiet parts). Search
  `happy birthday` or `wo ist der Schlüssel` and the video opens where it is said; the viewer shows
  the whole transcript, click a line to jump there. A smaller "Fast" model is a choice in Settings
- **What is heard**: every 10 seconds of sound get a CLAP vector, so `dog barking`, `applause` or
  `waves` find the moment. A clip must fit the search better than 61 everyday sounds, and only
  searches that name something audible are compared, so names and places do not find random videos
- Runs on the graphics card with DirectML when there is one, otherwise on the processor (about twice
  as fast as the video plays). One download of about 1.4 GB, checked and resumable; nothing is uploaded

**Milestone 4 (understanding)** describes what happens:

- **What happens in videos** (turn on once): a local vision-language model (Qwen3-VL 2B with a
  graphics card, Qwen3.5 2B on the processor; 4-bit on ONNX Runtime, one download of 1.5 to
  1.8 GB) writes a sentence or two for every part of a video (cut where the picture changes,
  using the smart-search vectors) and a summary of the whole
- **Tags** from the same answers ("beach", "birthday", "bowling"): filter the library by tag, or
  click one in the viewer
- Search finds the descriptions (`kids opening presents`) and opens the video at the matching part;
  photos can be described too (Settings)

**Milestone 6 (ask Claude)** lets Claude Desktop search the library:

- **ImageSorter-mcp.exe**, an MCP server Claude Desktop starts on its own. It reads the index
  directly, so it works while ImageSorter is closed. Seven read-only tools: library overview,
  search (with dates, people, places, tags and kind as filters), details of one item (descriptions
  with times, transcript, people, place, camera), find similar, people, places, and look at a
  picture. Ask "find the video where Mia blows out the candles" or "which towns did we visit in
  summer 2023?"
- **Off until you turn it on** in Settings → Ask Claude, with two more switches, both off at first:
  **Pictures** (Claude may look at a small JPEG of a photo or video moment, 384 to 1024 pixels) and
  **Folders** (full paths instead of file names). People you hid are never shared. Every request
  and what it sent is listed there
- **Add to Claude Desktop** writes ImageSorter into Claude Desktop's settings (including the
  Microsoft Store version), keeping a backup; the uninstaller takes it out again. Other MCP apps
  can use the same entry, shown in Settings
- Whatever Claude gets goes to Anthropic with the chat; ImageSorter itself still uploads nothing

**Milestone 7 (the phone)** and the rest of milestone 6:

- **Phone page** (Settings → Phone; off until you turn it on): search and browse the library in
  the phone's browser, at home and away, through **Tailscale**. ImageSorter listens for it only
  on the PC's Tailscale address, never on the home network or the internet. A phone is paired
  once with a QR code (a one-time code, valid for 10 minutes); it then keeps a key of its own,
  of which the PC stores only a hash. The phone can search, scroll the timeline, open photos,
  play videos, see what happens and what is said, and browse people and places (from 0.7.0 it
  can also star photos and add them to albums). "Add to Home screen" keeps it like an app
- **Syncthing folders**: a folder that Syncthing keeps in step with the phone's camera (it has a
  `.stfolder`) is checked for new files every 2 minutes, so new phone photos arrive in the
  library without cables
- **Ask on this PC**: an **Ask** button in the search box. The description model turns the
  question into one search (words, a person, a place, dates), ImageSorter runs it, and the model
  writes a short answer with numbered references to what it found. Nothing leaves the PC; it is
  slower and less sharp than Claude. Also on the phone
- **Descriptions in German** (Settings → What happens in videos → Language), and descriptions
  that **use what is said** in a video where it fits what is seen
- **Blur faces of people without a name** in pictures sent to Claude (on with *Pictures*)
- **Keep video frames on this PC** (an option): Claude can look at videos on an unplugged USB
  drive too, for about 0.2 MB per minute of video

**Keeping and tidying the library** (0.6.0):

- **Favourites and albums**, also for many photos at once (**Select**), and on the phone. Albums
  remember photos by their content, so moving or renaming files does not break them
- **Copy out** what you see (after a search, a day, a person, a place or an album) to a folder,
  sorted by date, by place or all in one; on a NAS as a zip
- **Clean up**: bursts and series of almost the same shot, photos that look the same (a smaller
  WhatsApp copy) and the same file in several places, with the best one marked. What you do not
  want goes to the **Recycle Bin** (never deleted for good), also from the viewer and Select
- **Kind**: camera photos, screenshots, screen recordings and downloaded pictures told apart,
  with an **Only camera photos** filter; downloads and screenshots no longer put photos on the map
- **Downloads and space** in Settings: sizes, download times, speed and time left, room the index
  takes, and **Install** buttons for Tailscale and Syncthing
- **Update now** in one click, and an optional weekly check (off at first)
- **Start with Windows** in the tray (off at first) and a look for new files every hour
- **Backup of your work** (names, places you set, albums, settings) in one small file, saved weekly
  too, and **Move…** the index to another drive
- **Help** inside the app, screen by screen

**Phone, GPS logs and German** (0.7.0):

- On the phone: a **map** of your places, **stars and albums**, and **install as an app** over
  HTTPS from Tailscale
- **Places from a GPS log** (GPX, or Google location history from Takeout or the phone) for
  cameras without GPS, matched in the local time of each place
- **Kinds for messenger pictures**, from a look-alike original or judged from the picture with
  smart search; and set by hand with **Kind…**
- **Clean up**: old screenshots and downloads, copies on drives that are not connected, and a
  **bin folder** on USB sticks and memory cards (they have no Recycle Bin), with Put back and
  Delete for good
- **Ask Claude** with a library on a NAS, with a key made on the NAS
- **Light theme** and **German** (Settings → Appearance)

**Edited photos** (0.8.0):

- **Edits are paired with their originals**: iPhone's `IMG_E…`, Google Photos' `-edited` and `~2`,
  Lightroom's `-Edit`, and exports that keep the camera and the second they were taken
- **Stacked** in the library: the edit is shown, with an **Edited / Original** switch in the viewer,
  on the PC and on the phone
- **Clean up** never offers one of the two as a duplicate of the other, and has an **Edited** tab:
  keep both, only the edit or only the original
- **Stars, albums and a kind or place set by hand** move to the edit, and stay when a photo is
  edited and saved over itself
- **Videos**: a trimmed copy is stacked with the full video; the same video re-encoded (sent on,
  made smaller) is in **Look the same**. Both need smart search

**Phone upload, languages and Travel** (0.9.0):

- **Upload from any phone** on the phone page (see above)
- **Français, Español, Italiano and Nederlands** besides English and Deutsch (Settings →
  Appearance → Language), on the PC, the phone page and the NAS login page
- **Travel**: your trips by year, worked out from where and when photos were taken, with the home
  town they start from
- **Originals next to their edits** in the library, if you want them (Settings → Edited photos)

**The photo globe and the fullscreen calendar** (0.10.0):

- **Places opens on a globe** with terrain and place names: spin it, zoom down to the exact GPS
  spots, click a point for its photos. **Globe / Map** switches to the flat map. Also on the phone
- **Pins** for places you want to go, with a note and your photos from nearby, listed on Travel
- **Streets and terrain close up** from OpenTopoMap when there is internet (Settings → Globe turns
  it off); without it the globe uses only the map that comes with ImageSorter
- **The calendar in fullscreen**, with several pictures on each day, the day by the hour and a
  whole year at a glance (the button at the top right of the calendar, or F). Also on the phone

**ImageSorter for Android** (0.10.0, 0.11.0):

- **Backup to PC** of new photos and videos (over Tailscale, in pieces that resume), **Share →
  ImageSorter** to send any photo to the PC, and the phone page inside the app
- **On this phone**, without a PC: the phone's photos by kind, stars, albums, places and Clean up,
  including freeing up space for what the PC already has
- **Updates itself** from the release page (Settings in the app); six languages

**Travel on the phone, Download and Share** (0.12.0, 0.13.0):

- **Travel on the phone page**, with trips day by day and the places you want to visit
- **Download and Share** under each photo on the phone page (HEIC and RAW as the original or a JPEG)
- **Unplugged drives** in the middle of a run wait instead of failing; a lighter globe on phones

**Events, best shots and Sort folders** (0.14.0):

- **Events**: the library sorted by itself into trips, days out, celebrations and times at home
  (Albums → Events), each with its **best shots** first; bursts show as one photo
- **Best-shot score** from 0 to 100 for sharpness, light, faces in focus and eyes open
- **Sort folders** (Clean up): tidies the real folders on the drive, by date with events or by
  place, with a preview first, history and undo, and **Keep it sorted** for new photos

**XMP sidecars and This PC** (0.15.0):

- **XMP sidecars** with stars, albums, people and places, for Lightroom, digiKam and darktable
- **Keep the PC awake** while indexing, **Pause for games**, and **Wake the PC** from the Android app

**Video moments and fallbacks** (0.16.0):

- **Save a video moment** as its own MP4, and a **clip bin** that joins moments into one video;
  optional timelines for DaVinci Resolve, Premiere Pro and Final Cut Pro
- **Fallbacks** for everything outside ImageSorter: a models mirror and ImageSorter's own copy,
  graphics card → processor, reading without ExifTool, and more
  ([docs/FALLBACKS.md](docs/FALLBACKS.md))

**New icon and help everywhere** (0.16.1): a new icon, the **?** on each PC screen opens its help
beside it, the Help page covers every feature, the phone page has its own help, and the Android app
has **Settings → How it works**.

**Finishing touches** (0.16.2 to 0.16.4):

- **Made by patschgo** in Settings → About, on the phone page and in the Android app; the setup,
  the exe, the package and the NAS image name patschgo as author
- **The Android app's top switch** shows "This phone" and "On PC", with a gear for Settings; the
  app on the release page carries its version in the name
- **Words stay whole at the biggest system text** on the phone, in the Android app and on the PC,
  and Settings on the PC has a gear icon too

Next: checks on real devices (the globe's online map, the Android app, Sort folders on Windows,
best shots on real photos) and measuring all of this on a graphics card (see
[docs/RESEARCH.md](docs/RESEARCH.md), section 10).

Development:

```powershell
uv run imagesorter-app            # the app, from source
uv run imagesorter --help         # the command-line tool
uv run imagesorter-mcp            # the MCP server for Claude Desktop (stdin/stdout)
uv run pytest                     # tests (run on Windows and Linux in GitHub Actions)
powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1   # build ImageSorter.exe, the zip and the setup
```

Every push builds `ImageSorter.exe` on Windows in GitHub Actions, runs its self-test
(`ImageSorter.exe --check --smart`: indexes a sample photo, video and screenshot, reads the text in
the screenshot, looks up a town, runs smart search, face finding, speech and sound search and
describes the sample videos with the real models, answers Claude's tools through
`ImageSorter-mcp.exe`, pairs a phone with the phone page and stars a photo from it, reads a GPS
log with its time zone, checks the translations and opens the window), then installs the setup, starts the installed app, installs
again over it (an update) and uninstalls it, and offers the app and the setup as downloads.

**Releasing a version:** set the version in `pyproject.toml` and `src/imagesorter/__init__.py`
(then `uv lock`), add its section to [CHANGELOG.md](CHANGELOG.md) and push. Then either push a tag
like `v0.3.0`, or open [windows-app](https://github.com/patschgoo/ImageSorter/actions/workflows/windows-app.yml)
→ **Run workflow**, pick the branch and tick **Publish a release**. After the build and its tests
pass, the release with the setup, the zip, the Android app and the notes appears on the
[releases page](https://github.com/patschgoo/ImageSorter/releases). The Android app is signed with
the release key from the repository secrets `ANDROID_KEYSTORE_B64`, `ANDROID_KEYSTORE_PASSWORD`,
`ANDROID_KEY_ALIAS` and `ANDROID_KEY_PASSWORD`. The same key signs `ImageSorter-<version>-SHA256SUMS.txt`
(the `.sig` next to it), which the Windows app checks before it installs an update. The Android app
is `ImageSorter-<version>-android.apk`; the release also gets a copy named `ImageSorter-android.apk`,
because apps and PCs up to 0.16.1 look for that name to update and for the QR code. The NAS image is published separately: **docker** → Run
workflow → *Publish the image*.

## Licence

Copyright (C) 2026 patschgo

ImageSorter is free software: you can redistribute it and/or modify it under the terms of the
GNU General Public License as published by the Free Software Foundation, either version 3 of the
License, or (at your option) any later version. It is distributed in the hope that it will be
useful, but WITHOUT ANY WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS
FOR A PARTICULAR PURPOSE. See [LICENSE](LICENSE) for the full text (GPL-3.0-or-later).

The programs and models it ships or downloads keep their own licences: see
[packaging/THIRD-PARTY-NOTICES.txt](packaging/THIRD-PARTY-NOTICES.txt).
