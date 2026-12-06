# ImageSorter

A semantic photo and video indexer for personal libraries on Windows: describe a moment in plain
words and jump to the exact second. All analysis runs locally (first target: an RTX 3060 Ti with
8 GB; other GPUs and CPU-only PCs get smaller models). Originals stay on local and USB drives. An
Android phone backs up, logs GPS and searches. A NAS can be added later.

It is meant to work for anyone's library, including the photos and videos that arrive through
WhatsApp, Telegram and other messaging apps, which have no EXIF dates.

- Try it: [docs/GETTING_STARTED.md](docs/GETTING_STARTED.md)
- Research, component choices and build plan: [docs/RESEARCH.md](docs/RESEARCH.md)
- Clickable mockups (private design canvas): https://claude.ai/artifact/Q8M95T2gH6GMjm1GJGBoXa

## Status

**There is a Windows app**: `ImageSorter.exe` opens its own window. Add your folders; it indexes
them in the background, makes previews, and shows everything as a timeline you can filter by
photo or video, year and source (camera, WhatsApp, Telegram, screenshots...). ExifTool and FFmpeg
are included, so there is nothing else to install. How to get it:
[docs/GETTING_STARTED.md](docs/GETTING_STARTED.md).

Under it, **milestone 1 (skeleton)**:

- Scanner that recognises drives by volume GUID, not drive letter, so unplugged USB drives stay
  in the index and a drive that comes back as F: instead of E: is still the same drive
- Content IDs: moved, renamed and copied files are recognised and not indexed twice
- One SQLite index file with a resumable job queue (versioned steps, retries, Ctrl+C safe)
- Metadata step (ExifTool): date with time zone, GPS, camera, size, duration
- Dates and sources from file names for WhatsApp, Telegram, Signal, Messenger, screenshots and
  phone cameras

Next: milestone 2, visual search (frame sampling, SigLIP 2, tags, OCR, hybrid search) inside the
app.

Development:

```powershell
uv run imagesorter-app            # the app, from source
uv run imagesorter --help         # the command-line tool
uv run pytest                     # tests (run on Windows and Linux in GitHub Actions)
powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1   # build ImageSorter.exe
```

Every push builds `ImageSorter.exe` on Windows in GitHub Actions, runs its self-test
(`ImageSorter.exe --check`: indexes a sample photo and video and opens the window) and offers the
app as a download.
