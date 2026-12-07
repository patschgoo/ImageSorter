# ImageSorter

A semantic photo and video indexer for personal libraries on Windows: describe a moment in plain
words and jump to the exact second. All analysis runs locally (first target: an RTX 3060 Ti with
8 GB; other GPUs and CPU-only PCs get smaller models). Originals stay on local and USB drives. An
Android phone backs up (Syncthing) and searches (over Tailscale). It can also run on a NAS, in
Docker, and be used from any browser: [docs/NAS.md](docs/NAS.md).

It is meant to work for anyone's library, including the photos and videos that arrive through
WhatsApp, Telegram and other messaging apps, which have no EXIF dates.

- Try it: [docs/GETTING_STARTED.md](docs/GETTING_STARTED.md); on a NAS: [docs/NAS.md](docs/NAS.md)
- Research, component choices and build plan: [docs/RESEARCH.md](docs/RESEARCH.md)
- Feature map (what is built, what comes next): https://claude.ai/artifact/W6PYxkQqXWZkRTiV7pyeJo
- Screen by screen (screenshots of the app in use): https://claude.ai/artifact/Ex9hTPaVeS2A9EG7jVYL31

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
  play videos, see what happens and what is said, and browse people and places; it cannot
  change anything. "Add to Home screen" keeps it like an app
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

Next: a GPS log for cameras without GPS, and measuring all of this on a graphics card (see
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
`ImageSorter-mcp.exe`, pairs a phone with the phone page and opens the window), then installs the setup, starts the installed app, installs
again over it (an update) and uninstalls it, and offers the app and the setup as downloads.

**Releasing a version:** set the version in `pyproject.toml` and `src/imagesorter/__init__.py`
(then `uv lock`), add its section to [CHANGELOG.md](CHANGELOG.md) and push. Then either push a tag
like `v0.3.0`, or open [windows-app](https://github.com/patschgoo/ImageSorter/actions/workflows/windows-app.yml)
→ **Run workflow**, pick the branch and tick **Publish a release**. After the build and its tests
pass, the release with the setup, the zip and the notes appears on the
[releases page](https://github.com/patschgoo/ImageSorter/releases).

## Licence

ImageSorter is free software: you can redistribute it and/or modify it under the terms of the
GNU General Public License as published by the Free Software Foundation, either version 3 of the
License, or (at your option) any later version. It is distributed in the hope that it will be
useful, but WITHOUT ANY WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS
FOR A PARTICULAR PURPOSE. See [LICENSE](LICENSE) for the full text (GPL-3.0-or-later).

The programs and models it ships or downloads keep their own licences: see
[packaging/THIRD-PARTY-NOTICES.txt](packaging/THIRD-PARTY-NOTICES.txt).
