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

**Milestone 1 (skeleton) is built**, as a command-line tool:

- Scanner that recognises drives by volume GUID, not drive letter, so unplugged USB drives stay
  in the index and a drive that comes back as F: instead of E: is still the same drive
- Content IDs: moved, renamed and copied files are recognised and not indexed twice
- One SQLite index file with a resumable job queue (versioned steps, retries, Ctrl+C safe)
- Metadata step (ExifTool): date with time zone, GPS, camera, size, duration
- Dates and sources from file names for WhatsApp, Telegram, Signal, Messenger, screenshots and
  phone cameras

Next: milestone 2, visual search (frame sampling, SigLIP 2, tags, OCR, hybrid search, first UI).

```powershell
uv run imagesorter add-root "D:\Photos"
uv run imagesorter run
uv run imagesorter status
```

Development: `uv run pytest` (tests run on Windows and Linux in GitHub Actions).
