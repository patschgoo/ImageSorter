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
- A new indexing step, "Understanding pictures", runs in the background with the others and can be
  paused and resumed like them

Next: milestone 3, audio (search what is said and heard in videos); see
[docs/RESEARCH.md](docs/RESEARCH.md), section 10.

Development:

```powershell
uv run imagesorter-app            # the app, from source
uv run imagesorter --help         # the command-line tool
uv run pytest                     # tests (run on Windows and Linux in GitHub Actions)
powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1   # build ImageSorter.exe
```

Every push builds `ImageSorter.exe` on Windows in GitHub Actions, runs its self-test
(`ImageSorter.exe --check --smart`: indexes a sample photo, video and screenshot, reads the text in
the screenshot, runs smart search with the real model and opens the window) and offers the app as
a download.
