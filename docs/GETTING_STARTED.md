# Getting started on Windows (milestone 1)

Milestone 1 is a command-line tool. It finds your photos and videos, recognises drives and
copies, and reads dates, GPS and cameras into one index file. Search, the app window and the AI
steps come in the next milestones.

Nothing is written to your photo folders. The index lives in `%LOCALAPPDATA%\ImageSorter\index.sqlite`.

## 1. Install the tools (once)

Open **Windows Terminal** and run:

```powershell
winget install --id Git.Git -e
winget install --id astral-sh.uv -e
winget install --id OliverBetz.ExifTool -e
```

Then close and reopen the terminal so the new commands are found. `uv` downloads a matching Python
by itself; you don't need to install Python separately.

## 2. Get the code

```powershell
cd $HOME
git clone https://github.com/patschgoo/ImageSorter.git
cd ImageSorter
git checkout claude/media-indexing-windows-nas-17d4jn
```

The repository is private, so Git asks you to sign in to GitHub the first time.

## 3. Index a sample folder first

Start with a small folder (around 10 GB) to see how it behaves:

```powershell
uv run imagesorter add-root "D:\Photos\2024"
uv run imagesorter run
uv run imagesorter status
```

- `add-root` remembers the folder and scans it. Add as many folders or whole drives as you like.
- `run` does the waiting work. In milestone 1 that is the metadata step (ExifTool).
- `status` shows how many files there are, where they came from (camera, WhatsApp, Telegram,
  screenshots...), where each date came from, and how many have GPS.

Look at a single file:

```powershell
uv run imagesorter inspect "D:\Photos\2024\WhatsApp Images\IMG-20240501-WA0003.jpg"
```

## 4. Everyday use

```powershell
uv run imagesorter scan        # find new, changed, moved and deleted files
uv run imagesorter run         # index what is new
uv run imagesorter roots       # list folders and whether their drives are connected
uv run imagesorter remove-root 3
```

- **USB drives:** unplugged drives are skipped and stay in the index. A drive that comes back with
  a different letter (E: becomes F:) is recognised; nothing is indexed again.
- **Moving or renaming** files is free: the index recognises them by content.
- **OneDrive / Dropbox** files that are only in the cloud are skipped, so a scan never downloads
  your whole cloud. Settings: `uv run imagesorter config`.
- **Android backups:** folders with a `.nomedia` file (app caches, WhatsApp "Private") are
  skipped, like the phone gallery does. Turn it off with
  `uv run imagesorter config honor_nomedia no`.
- **Index on another drive** (for example the fast M.2 SSD): add `--data-dir "E:\ImageSorterIndex"`
  to every command, or set the environment variable `IMAGESORTER_HOME`.
- **Ctrl+C** stops at any time. Finished work is kept; the rest continues next time.

## 5. Where dates come from

WhatsApp, Telegram and most messaging apps remove the date from photos. ImageSorter takes the most
trustworthy date that exists, and `status` / `inspect` show which one it used:

| `time_source` | Meaning |
|---|---|
| `exif` | The camera wrote the capture time (with time zone if the phone saved one) |
| `quicktime` | Phone video creation time, with time zone |
| `xmp` | Written by an editing or photo-management app |
| `quicktime_utc` | Video time in UTC; local time is a guess using this PC's time zone |
| `filename` | Time from the file name (screenshots, Telegram, Signal, WhatsApp Desktop, `IMG_20240501_123045`) |
| `filename_utc` | Pixel phones (`PXL_...`) name files in UTC |
| `filename_date+mtime` | WhatsApp-style name with only the day; the time of day comes from the file's modified time on that same day |
| `filename_date` | Only the day is known (sorted as noon) |
| `other_tag` | A creation date in a PNG, AVI or MKV file |
| `mtime` | Nothing better was found: the file's modified time. Least reliable, because copying can change it |

## 6. Run the tests (optional)

```powershell
uv run pytest
```

This also runs the Windows-only checks (drive identity, long paths), which can't run on other
systems. If a test fails, the output helps fix it: send it over.
