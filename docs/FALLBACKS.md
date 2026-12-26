# What happens when something outside ImageSorter fails

ImageSorter keeps working when a part it does not control breaks: a download link, the graphics
card, a helper program, a web service. This is the list of every such part, what happens when it
fails, and what you can do by hand.

| Outside part | When it fails | Built-in fallback | By hand |
|---|---|---|---|
| **AI model downloads** (smart search, faces, speech, sounds, descriptions) from Hugging Face | Link gone, site down, blocked network | Tries a mirror you set, then ImageSorter's own copy in the GitHub release `models`. Every file is checked with SHA-256, so no source can change a model. Resumes after interruptions, also after a restart. A source that does not answer is left after 20 seconds. | Settings → Downloads and space → **Mirror** (a Hugging Face mirror) or **Add from a folder…** (files you downloaded yourself, any names) |
| **A downloaded model that does not load** (damaged, or does not fit) | The step would fail every file | Files are checked; damaged ones are offered for download again. The step uses a smaller model that is already downloaded (Best → Standard search, Whisper GPU → CPU → small, the other description model), or it is skipped with a note. Files wait instead of failing. | Download it again, or update ImageSorter |
| **Graphics card** (DirectML) | Driver update, card reset, out of memory | Switches to the processor: no graphics driver needed, only slower, at half the cores. The progress card says "Running on the processor, slower". The card is tried again after 15 minutes (longer after each new failure) and used again by itself when it works. The batch that hit the error is redone on the processor, not counted as failed. | Settings → Smart search → turn "Use the graphics card" off and on to try it at once |
| **ExifTool** (dates, GPS, cameras) | Not installed, removed, blocked by antivirus | Basic reading: photo EXIF with Pillow, video tags with FFmpeg (date, zone, GPS, camera, size, length). Those files are read again with ExifTool once it is there. | Install it (button in the banner) or choose `exiftool.exe` |
| **FFmpeg** (video previews and frames) | Missing | The copy in the app, then the one from the Python package (imageio-ffmpeg). Photos are not affected. | Put FFmpeg on PATH |
| **Place names** | — | Offline: 162,000 towns ship with the app; nothing is looked up online | — |
| **Online map close up** (OpenTopoMap) | No internet, service down | The globe uses the map that ships with the app. A map service of your own that never answers gives way to OpenTopoMap. | Settings → Globe → Map service, or turn the online map off |
| **Update check** (GitHub API) | Rate limit, API down or blocked | Reads the newest version from the release page instead. A setup is still installed only when the release key's signature vouches for it. | The release page |
| **Windows text recognition** | Not Windows 10/11, no language pack | The step is skipped; everything else runs | Add a Windows language with OCR |
| **Drives and the NAS share** | Unplugged, share gone | Files wait (not failed) and are done when the drive is back; the app watches for it | — |
| **Phone page / Tailscale** | Tailscale off, not installed | The PC app keeps working; the Android app has a phone-only mode | Start Tailscale |
| **Anything else that failed a file** | A tool or model broken at the time | Every failed file gets another round a week later (3 more tries) | Retry in the app or `imagesorter run --retry-failed` |

The project's copy of the models is made by the workflow **models mirror** (Actions → models mirror
→ Run workflow). Run it once after a release that adds or changes a model.
