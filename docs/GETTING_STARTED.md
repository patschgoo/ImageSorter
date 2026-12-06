# Getting started on Windows

ImageSorter is a Windows app. It finds the photos and videos in the folders you give it, reads
their dates, places and cameras, makes previews and shows everything as one timeline. Search by
what is *in* a photo or video comes in the next milestone.

Your files are never changed, moved or uploaded. Everything stays on your PC.

## 1. Get the app

There is no installer yet. The app is a folder you unzip:

1. Sign in to GitHub and open the
   [windows-app builds](https://github.com/patschgoo/ImageSorter/actions/workflows/windows-app.yml).
2. Click the newest run with a green tick on the branch `claude/media-indexing-windows-nas-17d4jn`.
3. Scroll down to **Artifacts** and click **ImageSorter-windows-x64**. A zip file downloads.
4. Right-click the zip, choose **Extract All…**, and pick a folder that stays put, for example
   `C:\Users\<you>\Apps\ImageSorter`.
5. Open that folder and double-click **ImageSorter.exe**.

If Windows says **"Windows protected your PC"**: click **More info**, then **Run anyway**. This
warning shows for every app that is not signed yet.

To start it from the Start menu next time: right-click `ImageSorter.exe` → **Pin to Start**
(on Windows 11 it may be under **Show more options**). Keep the whole folder together: the exe
needs the files next to it.

Needs Windows 10 or 11 (64-bit). The window uses Microsoft Edge WebView2, which is part of
Windows 11 and comes with Microsoft Edge on Windows 10. ExifTool and FFmpeg are included.

## 2. Using it

**Add a folder.** Click **Add a folder** and choose where your photos and videos are: the phone
backup folder, `WhatsApp Images`, Telegram downloads, an external drive, or a whole drive like
`D:\`. Add as many as you like. Start with a smaller folder (around 10 GB) to see how it behaves.

**Indexing runs by itself.** The card at the bottom left shows what it is doing: *Looking for new
files*, *Reading dates and places*, *Making previews*. You can browse while it works. **Pause**
stops it; finished work is kept and it carries on where it stopped. Every time the app starts it
quickly checks your folders for new files.

**Library.** Newest first, grouped by month. Use the buttons and chips at the top to show only
photos or videos, one year, or one source (camera, WhatsApp, Telegram, screenshots, ...). The
search box matches file and folder names, cameras, apps and dates such as `2023-07`.

**Viewer.** Click a picture or video. On the right you see the date and *where the date came from*
(the camera, the file name, ...), the camera, the size and length, the place with **Show on map**,
and every copy of the file. **Open** opens it in your usual photo app, **Show in Explorer** shows
the file. Keys: ← and → for previous and next, Esc to close.

**Show on map** opens OpenStreetMap in your browser with the photo's coordinates. That is the only
time anything leaves your PC, and only when you click it.

**Folders** lists your folders, how many files each has, and whether its drive is connected.
Removing a folder only removes it from ImageSorter; your files are not touched.

**Settings:** skip folders with a `.nomedia` file (app caches, WhatsApp "Private"), skip
OneDrive/Dropbox files that are only in the cloud (on by default, so nothing gets downloaded),
and where ExifTool is.

## 3. Good to know

- **USB drives:** pictures on an unplugged drive stay in your library, marked as offline. When the
  drive is back, even with another letter (E: becomes F:), it is recognised and nothing is
  indexed again.
- **Moving or renaming** files costs nothing: ImageSorter recognises them by their content. The
  same photo in two folders shows once, with both places listed.
- **WhatsApp and Telegram** remove the date from photos. ImageSorter takes the best date it can
  find (the table below) and tells you in the viewer where it came from.
- **Where the index lives:** `%LOCALAPPDATA%\ImageSorter` (paste that into the Explorer address
  bar). Previews take roughly 20–40 KB per photo or video. To start over, close the app and delete
  that folder.
- **Index on another drive** (for example a fast SSD): set the environment variable
  `IMAGESORTER_HOME` to a folder there, or start the app with
  `ImageSorter.exe --data-dir "E:\ImageSorterIndex"` (you can put that in a shortcut's target).
- **Something went wrong?** The log is in `%LOCALAPPDATA%\ImageSorter\logs\app.log`. Send it over
  along with what you did.

### Where dates come from

| In the index | Shown in the viewer as | Meaning |
|---|---|---|
| `exif` | Date from the camera | The camera wrote the capture time (with time zone if the phone saved one) |
| `quicktime` | Date from the video file | Phone video creation time, with time zone |
| `xmp` | Date saved by an editing app | Written by an editing or photo-management app |
| `quicktime_utc` | Date from the video file (time zone guessed) | Video time in UTC; local time uses this PC's time zone |
| `filename` | Date from the file name | Screenshots, Telegram, Signal, WhatsApp Desktop, `IMG_20240501_123045` |
| `filename_utc` | Date from the file name (UTC, converted) | Pixel phones (`PXL_...`) name files in UTC |
| `filename_date+mtime` | Day from the file name, time from the file date | WhatsApp-style name with only the day; the time of day comes from the file's modified time on that day |
| `filename_date` | Only the day is known (from the file name) | Sorted as noon |
| `other_tag` | Date from the file | A creation date in a PNG, AVI or MKV file |
| `mtime` | File date only (may be when it was copied) | Nothing better was found; copying can change it |

## 4. Run from source (for developers)

```powershell
winget install --id Git.Git -e
winget install --id astral-sh.uv -e
# close and reopen the terminal, then:
cd $HOME
git clone https://github.com/patschgoo/ImageSorter.git
cd ImageSorter
git checkout claude/media-indexing-windows-nas-17d4jn
uv run imagesorter-app
```

`uv` downloads a matching Python by itself. From source, FFmpeg comes with the Python packages;
if ExifTool is missing the app offers to install it with winget (or run
`winget install --id OliverBetz.ExifTool -e`).

Build `ImageSorter.exe` yourself (downloads ExifTool from exiftool.org):

```powershell
powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1
dist\ImageSorter\ImageSorter.exe --check    # self-test: indexes a sample photo and video, opens the window
```

The self-test uses a temporary folder, writes `check.json` there and exits with 0 when everything
works. The packaged exe has no console, so read `check.json` or the exit code.

## 5. Command line (optional)

Everything the app does is also available as commands, which is handy for scripts:

```powershell
uv run imagesorter add-root "D:\Photos\2024"   # remember a folder and scan it
uv run imagesorter run                         # do the waiting work (dates, places, previews)
uv run imagesorter status                      # counts, sources, where dates came from, GPS
uv run imagesorter inspect "D:\Photos\2024\WhatsApp Images\IMG-20240501-WA0003.jpg"
uv run imagesorter scan                        # find new, changed, moved and deleted files
uv run imagesorter roots                       # folders and whether their drives are connected
uv run imagesorter remove-root 3
uv run imagesorter config honor_nomedia no     # settings
```

The app and the commands share the same index. Don't run both at the same time; the app refuses
to start twice for the same index.

## 6. Run the tests (optional)

```powershell
uv run pytest
```

This also runs the Windows-only checks (drive identity, long paths), which can't run on other
systems. If a test fails, send the output over.
