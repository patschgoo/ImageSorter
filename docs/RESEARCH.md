# ImageSorter: an AI media indexer for Windows

Research notes and a recommended design for a semantic photo and video indexer, like the Mac-based
pipeline in the reference video, built for **one Windows PC**. An **Android phone** is the
companion (since 0.10.0 with an app of its own), and a **NAS** can run it in Docker (since 0.6.0).

Status (December 2026, 0.17.0): **all milestones (1 to 7) are built**, plus the NAS version in
Docker (0.6.0), the GPS log (0.7.0), edited photos (0.8.0), phone upload, Travel and four more
languages (0.9.0), the photo globe and fullscreen calendar (0.10.0), the Android app (0.10.0 to
0.13.0), events, best shots and Sort folders (0.14.0), XMP sidecars and This PC (0.15.0), video
moments and fallbacks (0.16.0), help everywhere (0.16.1) and one set-up for all AI features (0.17.0). See [GETTING_STARTED.md](GETTING_STARTED.md), section 10 and [CHANGELOG.md](../CHANGELOG.md).
VRAM figures and throughput numbers are still estimates: nothing has been measured on the target
graphics card yet.

**Built for anyone, not one PC.** The target machine below is the first one it must run well on.
Section 1.1 covers what changes so the same app works on other hardware and can be shared.

---

## 0. Target machine

| Part | Value | What it means for the design |
|---|---|---|
| Library | **~250 GB**, a **mix of photos and videos**, mostly from **phone cameras** plus **WhatsApp, Telegram and other messaging apps** | Small: the whole first pass fits in **one night**. Time is cheap, so choose quality over speed (5.1). Messaging-app files have no EXIF, so dates come from file names (6.11) |
| GPU | **NVIDIA RTX 3060 Ti, 8 GB** (Ampere; confirmed: 8192 MiB, ~0.9 GB used by the desktop and open apps, driver 621.47 / CUDA 13.5) | Every model fits, but **one at a time**. Clip model: Qwen3.5-9B with 6–8 frames (4B as fallback). CUDA, so the easy path for every tool |
| CPU | **AMD Ryzen 7 5800X**, 8 cores / 16 threads, **no integrated graphics** | Strong enough to run a second "CPU lane" next to the GPU (6.10) and to software-decode the files NVDEC can't. The monitor runs on the 3060 Ti, so the desktop keeps ~0.5–1 GB of VRAM: plan on **~7 GB usable** |
| RAM | **32 GB DDR4**; ~10 GB free with Chrome and other apps open, most of it free once they are closed | Plenty. The overnight run gets most of the 32 GB. During the day the indexer checks free RAM and pauses or shrinks its batches rather than competing with the browser. Cap Docker/WSL2 memory (`.wslconfig`) if Immich is tried |
| Board / OS | ASUS ROG Strix B550-A (PCIe 4.0, 2× M.2), Windows 11 Pro (Insider build 26300) | Put the index and frame cache on an M.2 SSD. WSL2/Docker work (virtualisation is on). If CUDA or WSL misbehave, the Insider build is a suspect |
| Storage | Local and USB drives (no NAS yet) | Index on the SSD. Files on HDDs and USB drives that may be unplugged or change drive letter |
| Phone | Android (Tailscale already installed on the PC) | Backup, GPS log and search client. It does no indexing |

**Video decoder on the 3060 Ti (NVDEC, Ampere):**
- Decodes H.264 8-bit 4:2:0, HEVC 4:2:0 8/10-bit, VP9 and AV1. That covers phones, GoPro, DJI and
  most consumer cameras.
- **Not decoded on the card:** 10-bit 4:2:2 files (newer Sony, Canon or Panasonic "4:2:2 10-bit"
  modes), H.264 10-bit and ProRes. These fall back to CPU decoding at low output resolution: slower,
  but fine.

---

## 1. Short answer

**Yes. The whole pipeline runs on a Windows PC with a 3060 Ti.**

- **Apple Vision** is macOS/iOS-only. Each job it did has an open model that runs on CUDA (section 3).
- **SigLIP 2, Qwen3-VL/Qwen3.5 and Whisper** already run on Windows.
- **8 GB of VRAM is the one real constraint.** The design handles it by:
  - running **one model on the GPU at a time**: each stage clears its queue, then hands over the card;
  - using **Qwen3.5-9B** as the clip model with **6–8 frames** per clip instead of 16, with 4B as a
    fallback if memory runs short.
- **~250 GB indexes in one night**, so there is room for the slower, better options everywhere
  (section 5.1).
- **Recommended:** a custom pipeline on the PC (Option B, section 4). The index lives on the SSD, and
  a small local search service feeds the Windows app, the phone (over Tailscale) and Claude (over
  MCP). A NAS can take over storage and the search service later without a redesign.

---

### 1.1 Making it work for anyone

**Hardware profiles.** At first start the app detects the GPU and free VRAM and picks a profile.
Every stage declares what it needs; stages that can't run well are skipped or swapped for a smaller
model, never left to crash.

| Profile | Decode | Vision + vectors | Speech | Clip model |
|---|---|---|---|---|
| NVIDIA, 8 GB+ (this PC) | NVDEC | CUDA: RAM++, SigLIP 2 so400m, Florence-2 | Whisper large-v3 | Qwen3.5-9B (4B fallback) |
| NVIDIA, 4–6 GB | NVDEC | CUDA, SigLIP 2 base | large-v3-turbo | Qwen3.5-4B or off |
| AMD / Intel GPU | D3D11VA | ONNX Runtime on DirectML (or its successor, Windows ML) | whisper.cpp (Vulkan) | llama.cpp Vulkan build, 4B |
| CPU only | software | SigLIP 2 base on ONNX (CPU), faces | whisper.cpp small | off (search still works on tags, vectors and transcripts) |

**Licences.** A shared app may only bundle parts whose licence allows it. Check each again before a
release; model licences change.

| Part | Licence | Can it ship with the app? |
|---|---|---|
| Face detection + recognition: **YuNet + SFace** (OpenCV Zoo), or **AuraFace** | MIT / Apache-2.0 / Apache-2.0 | Yes. **This is now the default** |
| InsightFace models (`buffalo_l`) | Non-commercial research only | No. At most an optional download the user picks for personal use |
| Whisper, faster-whisper, Silero VAD, Florence-2, TransNetV2, PANNs, BEATs | MIT | Yes |
| SigLIP 2, RAM++ | Apache-2.0 | Yes |
| Qwen3.5 / Qwen3-VL | Apache-2.0 (check each model card) | Yes, as a download on first use (several GB) |
| llama.cpp, sqlite-vec | MIT (sqlite-vec: MIT/Apache) | Yes |
| FFmpeg | LGPL build: yes. GPL build (x264, x265): only as a separate download | Use an LGPL build with NVDEC/D3D11VA |
| ExifTool | Perl Artistic / GPL | Yes as a separate program (the user installs it, or it is shipped unmodified next to the app) |
| GeoNames place data | CC BY 4.0 | Yes, with attribution |

**Phone variety.** HEIC/HEIF photos (iPhone, some Samsung and Xiaomi) need libheif
(`pillow-heif`) for previews. Samsung/Google **Motion Photos** hide a short video inside the JPEG,
and iPhone **Live Photos** are a photo plus a MOV with the same `ContentIdentifier`: both become
one item with a playable moment. RAW files use their embedded preview (LibRaw / `rawpy`).

## 2. The original pipeline and its Apple-only parts

| # | Stage in the video | Apple-only? |
|---|---|---|
| 1 | Adaptive frame sampling (dense on action, ~1 frame/10 s on static shots) | Probably AVFoundation, but the idea is portable |
| 2 | Per-frame tags from **Apple Vision** | **Yes** |
| 3 | Audio analysis (likely Apple SoundAnalysis + Speech) | **Yes** |
| 4 | **SigLIP 2** frame embeddings, text-to-image search | No |
| 5 | Merge per-frame info per video | No |
| 6 | Collage of frames into **Qwen3-VL** for "what happens" | No |
| 7 | Face detection + clustering, re-read full-res frame when quality is poor | Partly (Vision face detection) |
| 8 | Location inference: camera files borrow GPS from same-day phone files | No |
| 9 | MCP server so Claude can search, look at frames and pin moments | No |

---

## 3. Replacement map for Windows

| Stage | Recommended | Approx. VRAM | Alternatives / notes |
|---|---|---|---|
| Decode + sampling | **FFmpeg** full build with **NVDEC** (`-hwaccel cuda`, `scale_cuda` to 384–512 px), two passes (6.1) | <0.5 GB | CPU fallback for 4:2:2 10-bit / ProRes |
| Shot cuts | **TransNetV2** (PyTorch/ONNX port) | <0.5 GB | PySceneDetect `AdaptiveDetector` |
| Tags (replaces Apple Vision) | **RAM++** (~4.5k tags, open-set), fp16 | ~1.5–2 GB | Zero-shot tags from SigLIP 2 vectors against a vocabulary, at no extra cost |
| Text in frame | **Florence-2-base** `<OCR>` (MIT), only on frames likely to hold text | ~1 GB | RapidOCR / PaddleOCR (ONNX) |
| Speech | **faster-whisper large-v3**, `int8_float16`, VAD on, word timestamps | ~2–3 GB | large-v3-turbo if speed ever matters; whisper.cpp |
| Sound labels | **PANNs CNN14** or **BEATs** (AudioSet, 527 classes) | <1 GB | EfficientAT |
| Sound search | **CLAP** audio vectors (LAION-CLAP or newer) | ~1 GB | Makes "waves crashing" a text→audio search |
| Image↔text vectors | **SigLIP 2 so400m-patch14-384** (1152-d), fp16 | ~2–3 GB with batching | SigLIP 2 base (768-d) if speed matters more |
| Clip understanding | **Qwen3.5-9B** (Q4_K_M GGUF + mmproj) in **llama.cpp `llama-server`**, 6–8 frames as separate images, strict JSON out | ~6–7 GB (projector on CPU if tight) | **Qwen3.5-4B** Q5 (~4.5–5.5 GB) as a fallback; Qwen3-VL-4B/8B |
| Re-ranking (optional) | Qwen3-VL-Reranker-2B on the top ~30 results, only when the GPU is free | ~3 GB at 8-bit | Skip at first |
| Faces | **YuNet + SFace** (OpenCV Zoo, MIT / Apache-2.0) or **AuraFace** (Apache-2.0) via ONNX Runtime; HDBSCAN | <1 GB | InsightFace `buffalo_l` is a little more accurate, but its *models* are non-commercial, so it can't ship with a shared app (1.1) |
| Metadata | **ExifTool** (Windows exe) | n/a | MediaInfo |
| Places | Phone GPS fixes + optional GPS log, camera clock-offset fix, **offline reverse geocoding** (GeoNames, `reverse_geocoder`) | n/a | See 6.4 |
| Local agent (optional) | **Qwen3.5-9B** text-only with tool calling, through llama.cpp | ~6 GB | For "Ask" without the cloud |
| Database | **One SQLite file**: metadata, **FTS5** keyword search and **sqlite-vec** vectors | n/a | No server; one file to back up or move. ~100k vectors searched exhaustively in milliseconds. LanceDB if it ever grows past ~1M frames; PostgreSQL + pgvector if it moves to a NAS for several users |
| API + MCP | **FastAPI** + **Python MCP SDK** | n/a | One backend for app, phone and Claude |
| App | Web UI (React or Svelte) in a **Tauri** window with a tray icon; the same UI as a PWA for the phone | n/a | Electron |

**Not useful here:**
- **Windows AI APIs** (Image Description etc.) require a Copilot+ NPU and an MSIX-packaged app, and
  run one image at a time.
- **Ollama** is easy, but it has no native video input and less control over parallel slots and VRAM
  than `llama-server`. Fine for experiments.

### 8 GB plan: model swapping
- **First full pass (backlog): stage-major.** Load model A, run it over a chunk of ~2,000 files,
  unload, then load model B, and so on. Each model loads a few times instead of once per file.
- **Nightly incremental runs:** the same, with small chunks.
- **The search service never needs the big GPU models.** The SigLIP 2 *text* encoder runs on the CPU
  through ONNX (tens to a few hundred ms per query), so search stays fast while the indexer uses
  the card.
- **No integrated graphics on the 5800X**, so the desktop always shares the card. Budget ~7 GB.
  If Qwen3.5-9B doesn't fit with 6–8 frames, first keep llama.cpp's vision projector on the CPU
  (`--no-mmproj-offload`), then drop to 4B. Closing Chrome and games before the run also returns
  VRAM (Chrome uses the GPU too).

---

## 4. How to set it up

| Option | What | Verdict |
|---|---|---|
| **A** Ready-made app | **Immich** in Docker Desktop (WSL2 + CUDA), pointed at your folders as a read-only *external library* | Quick win for **photos** (search + faces) in an evening. Videos get one picture each; no speech, sound or clip understanding |
| **B** Custom on Windows (**recommended**) | The full pipeline in this document, on the PC | **Build this.** Search works whenever the PC is on, from the phone too |
| **C** Later, with a NAS | Move drives, the index folder and the search service to a NAS that runs Docker; the PC keeps the GPU work and may sleep | The design keeps this open: the index is a folder, the service is a container |

---

## 5. Throughput for ~250 GB on a 3060 Ti (rough; measure first)

| Work | Per unit | For ~250 GB |
|---|---|---|
| Reading files | HDD 150–250 MB/s, SSD much faster | **~20–30 min** from an HDD |
| Footage in 250 GB | 20–100 Mbit/s depending on camera | ~5–25 h of video if it is mostly video |
| Frames kept (denser sampling, 5.1) | ~2,000–2,500 per hour of footage | ~10–60k video frames, plus every photo |
| Tags + vectors + faces + OCR | ~90–190 frames/s per stage | **~30–60 min** for everything visual |
| Whisper large-v3 (with VAD) | ~10–15× real time | **~30–90 min** |
| Clip model, Qwen3.5-9B, 6–8 frames | ~10–20 s per clip | **~3–11 h** for 1,000–2,500 clips |
| (fallback) Qwen3.5-4B | ~4–8 s per clip | ~1–5 h |

**All together: one night** for the first full pass, whatever the photo/video mix. After that,
nightly runs take minutes. Re-indexing everything after a pipeline change is just another night, so
you can experiment freely.

### 5.1 What a small library buys you
- **The 9B clip model as default** instead of 4B: better descriptions and moments.
- **Denser sampling:** at least one frame every 2–3 s on static shots instead of every 10 s.
- **Whisper large-v3** instead of turbo: a little more accurate, especially outside English.
- **OCR on every frame**, not just the ones that look like they hold text.
- **Shot-level captions** for clips with several shots, so "the moment she empties her boot" gets
  its own description, not just the clip.
- **Captions for photos too**, in the background over a few nights (~2–5 s per photo), so photos
  get the same rich search text as videos.
- **Always-on re-ranking** of the top results, and optional **Qwen3-VL-Embedding-2B** clip vectors.
- **Bigger frame cache** (768 px): sharper frames for Claude and for face re-checks, even when a USB
  drive is unplugged.
- **A NAS is even less urgent:** 250 GB fits on one SSD. Do keep a backup copy on another drive.
  The indexer never changes the originals.

If the clip summaries ever feel weak, the one upgrade worth it is a **16–24 GB GPU**. It allows
Qwen3.5-27B or 9B with 16 frames, and keeps several models resident.

---

## 6. Design details and ideas beyond the original

### 6.1 Cheaper, smarter sampling (two-pass)
1. **Pass 1, keyframes only** (`-skip_frame nokey`, tiny output on the GPU). Measure motion between
   keyframes and find cuts with TransNetV2.
2. **Pass 2, dense decode only where it matters.** Take a frame every 0.5 s on action, one every
   10 s on static shots, and one per shot start.

Run both passes back-to-back per file, so pass 2 reads from Windows' file cache rather than the HDD
(32 GB RAM helps). All-intra codecs have no "keyframe-only" shortcut: decode them at low resolution
on the CPU.

### 6.2 Moments, not just videos
Index per frame and per shot, and aggregate per video only for display. Results carry
**timestamps**, and the UI shows where along each clip the matches are, so a long vlog still opens
at the right second.

### 6.3 Hybrid search
- Run SigLIP 2 vector search (sqlite-vec) and keyword search (SQLite FTS5 over tags, captions,
  transcripts, OCR text, place names, people) side by side. Fuse them with **Reciprocal Rank
  Fusion**, then filter by date, person, place, device, type and duration.
- Extra search modes:
  - speech ("where I say *happy birthday*")
  - sound via CLAP ("fireworks")
  - text in frame ("the restaurant menu")
  - find similar (from any frame)

### 6.4 Better location inference
- **Nearest-in-time fix.** Use the phone fix closest in time, interpolating between two fixes, with
  confidence tiers: GPS in file / under 15 min / same day / unknown.
- **Camera clock-offset detection.** Find camera/phone shots of the *same scene* (high SigLIP
  similarity) within an hour of each other. The median time difference is that camera's offset
  (wrong time zone or drift). Apply it before matching.
- **Optional GPS log on Android** (e.g. GPSLogger writing GPX into a synced folder) gives
  minute-level positions for the big camera.
- **Offline reverse geocoding** makes "Lisbon" and "Portugal" searchable words, with no API calls.

### 6.5 Windows drive handling (important without a NAS)
- **Identify volumes by volume GUID / serial, not drive letter.** USB drives change letters. Store
  `(volume_id, relative_path)`.
- **Unplugged drives stay searchable.** Frames, captions and vectors live on the SSD, so results
  still show, marked "drive E: unplugged, plug in to play". Plugging the drive back in re-links the
  files automatically.
- **Content IDs** (BLAKE2b over the size plus the whole file up to 8 MiB, or head, tail and six
  evenly spaced blocks for bigger files) mean a renamed or moved file, or one copied to another
  drive, is recognised and not indexed twice. They also find exact and near duplicates,
  which helps clean up the dump folders.
- **Fast rescans:** `watchdog` (ReadDirectoryChangesW) for live folders, and an mtime/size scan for
  the rest. The NTFS USN journal is an optional speed-up if the app runs elevated.
- **Practicalities:**
  - Long-path support (`\\?\`).
  - A Windows Defender exclusion for the frame-cache folder (millions of small JPEGs).
  - Keep the PC awake while indexing (`SetThreadExecutionState`).
  - Pause when a game or editor grabs the GPU, checked through NVML.

### 6.6 Stage versioning and resumability
Each stage records `(content_id, stage, model, version, params_hash)`. A model upgrade re-runs only
that stage. Jobs are idempotent and resume after a crash, a reboot or a gaming pause.

### 6.7 Non-destructive organising
- **Events and virtual albums:** cluster by time gaps plus place, named by the clip model.
- **Suggested folder plan:** a preview of moves for the dump folders, applied only on confirmation.
- **XMP sidecars** (optional) carry keywords and people into Lightroom, digiKam and Resolve.

### 6.8 Hand-offs
- Export a moment as a trimmed clip (stream copy or NVENC).
- Send it to DaVinci Resolve / Premiere as XML with in/out points.
- "Show in Explorer".
- Later: a PowerToys Command Palette extension to search the library from anywhere in Windows.

### 6.9 Quality signals
Store blur, exposure and an aesthetic score per frame, so "best shots of X" and burst
de-duplication work.

### 6.10 Two lanes: GPU and Ryzen side by side
The 5800X can do real work while the GPU runs models. A CPU lane runs at the same time as the GPU
lane:

| CPU lane (Ryzen 7 5800X) | GPU lane (RTX 3060 Ti) |
|---|---|
| Scanning, hashing, ExifTool | NVDEC decode + frame sampling |
| Audio extraction + **Silero VAD**: find where people speak | Whisper, only on the speech parts the VAD found |
| Sound labels (PANNs) and CLAP audio vectors | RAM++, Florence-2 OCR, SigLIP 2 |
| Software decode for 4:2:2 10-bit / ProRes | Face detection + vectors (YuNet + SFace) |
| JPEG encoding of the frame cache, clustering (HDBSCAN), geocoding | Clip model (Qwen3.5) |
| SigLIP 2 text encoder for live searches (ONNX) | |

Whisper itself stays on the GPU. On the CPU it runs only a few times faster than real time, which
is too slow for a big backlog.

### 6.11 Messaging-app media (WhatsApp, Telegram, Signal, ...)
A large part of a phone library is received, not shot. These files need their own handling:

- **No EXIF.** WhatsApp, Telegram, Signal, Messenger and Instagram strip the capture date, GPS and
  camera from photos and recompress them. Videos keep only a re-encode time.
- **Dates from file names** (built in milestone 1). `IMG-20240501-WA0003.jpg` (WhatsApp, day only),
  `WhatsApp Image 2024-05-01 at 13.05.33.jpeg` (WhatsApp Desktop/Web), `photo_2024-05-01_12-30-45.jpg`
  and `photo_12@01-05-2024_12-30-45.jpg` (Telegram), `signal-2024-05-01-123045.jpg`,
  `FB_IMG_1714564800000.jpg` (Messenger, Unix ms), screenshots in Android, Windows and macOS styles,
  `PXL_` (UTC) and `IMG_/VID_YYYYMMDD_HHMMSS` camera names. When only the day is known, the file's
  modified time supplies the time of day if it falls on that same day.
- **Where it came from** (`source_app`): a messaging name pattern wins, then the folder
  (`WhatsApp Images`, `Telegram`, `Screenshots`, `DCIM/Camera`, `Download`), then a camera-style
  name. Search can filter by it ("only my own photos", "hide WhatsApp").
- **How sure the date is** (`time_source`): `exif`, `quicktime`, `filename`, `filename_date`,
  `mtime` and so on are stored, so the UI can show "date from file name" and the clock-offset and
  GPS steps know what to trust.
- **Copies of your own photos.** A photo you sent is a recompressed copy of the camera original.
  A later stage links near-duplicates (SigLIP 2 vector + perceptual hash, same day) so the copy
  inherits the original's real time, GPS and people, and search shows one result, not three.
- **Stickers, status updates and app caches.** Sticker folders are tagged `sticker` and hidden by
  default. Android folders with a `.nomedia` file (app caches, WhatsApp `Private`) are skipped like
  the phone gallery does; a setting turns that off.

---

## 7. MCP and privacy

*The plan; what was built is in 10.5.*

The MCP server is registered in Claude Desktop on Windows, as a stdio entry that talks to the
local search service.

| Tool | Returns | Sends pixels? |
|---|---|---|
| `search_media(query, filters)` | Moments: file, timestamps, caption, tags, place, people, scores | No |
| `search_transcript(text, filters)` | Matching transcript lines with times | No |
| `get_details(id)` | Metadata, clip summary, shots, sounds, people, place + confidence | No |
| `get_frames(id, around \| timestamps, count, max_px)` | Downscaled JPEG frames (from the SSD cache, so they work for unplugged drives too) | **Yes, gated** |
| `describe_moment(id, around)` | Text from the **local** clip model about those frames | No |
| `find_similar(id \| frame)`, `list_people()`, `day_timeline(date)` | Similar moments; people; what happened that day across devices | No |
| `pin_moment(id, t)` | Deep link that opens the clip at that second | No |
| `create_album(...)` | Write op, asks for confirmation | No |

**Privacy switches:**
- Frames on/off: off means only text leaves the PC.
- Maximum frame size.
- Blur faces of people not named in the question.
- Exclude albums marked Private.
- A per-chat log of everything sent.

**Local "Ask" mode:** the same tools driven by Qwen3.5-9B through llama.cpp. It is slower and a bit
less sharp, but nothing leaves the PC. *(Built in 0.6.0 differently: with the 2B description model
already on the PC, in two fixed steps instead of a tool loop; see 10.6.)*

---

## 8. Android without a NAS

1. **Backup:** Syncthing on the phone and the PC sends new photos and videos to a folder like
   `F:\Phone` on home Wi-Fi. The indexer watches that folder.
2. **Location:** phone photos carry GPS, and an optional GPS log (GPX into the synced folder) covers
   the big camera.
3. **Search:** the app's UI as a PWA, served by the PC's search service. Away from home it goes
   through **Tailscale**, never port forwarding. It works while the PC is on; Wake-on-LAN can wake
   the PC from the home network. (Built in 0.6.0 without the GPS log and Wake-on-LAN: 10.6.)

---

## 9. Data model (sketch)

Milestone 1 implements `volumes`, `roots`, `files` (one row per path), `media` (one row per content
ID, shared by copies) and `stage_state` in `src/imagesorter/db.py`. The rest is the plan:

```
volumes(volume_id PK, label, last_seen, is_online)
files(content_id PK, volume_id FK, rel_path, size, mtime, kind, device, codec,
      taken_at_utc, tz, duration_s, gps, gps_source, gps_confidence, place_name, status)
shots(id PK, content_id FK, t_start, t_end)
frames(id PK, content_id FK, shot_id FK, t, cache_path, blur, aesthetic, tags, ocr)
audio_segments(id PK, content_id FK, t_start, t_end, kind, label, text)
clip_summaries(content_id PK, model, summary, actions, setting, moments_json)
faces(id PK, frame_id FK, bbox, quality, person_id FK?)
persons(id PK, name, cover_face_id)
stage_runs(content_id, stage, model, version, params_hash, finished_at, error)
search_fts  -- FTS5 over tags, captions, transcripts, OCR, place, people

sqlite-vec tables: frame_vectors(frame_id, siglip float[1152]),
                   audio_vectors(segment_id, clap float[512]), face_vectors(face_id, sface float[128])
```

---

## 10. Build plan

| Milestone | Scope | Done when |
|---|---|---|
| 0. Optional quick win | Immich in Docker Desktop with CUDA, external read-only library | Photo search and faces work this week |
| 1. Skeleton (**built**, CLI) | Volume-aware scanner, content IDs, ExifTool metadata, file-name dates and sources for messaging apps, SQLite, job queue | A ~10 GB sample folder indexed, resumable, survives a USB drive changing letter |
| 1.5 Desktop app (**built**) | `ImageSorter.exe`: own window (Edge WebView2 via pywebview), add folders, background indexing with progress, previews (WebP thumbnails; HEIC, RAW and video frames), timeline with filters, viewer. ExifTool and FFmpeg included. Built and self-tested on Windows in GitHub Actions | A non-technical user can install, add a folder and browse by date and source |
| 2. Smart search (**built**) | SigLIP 2 (ONNX Runtime, DirectML or CPU), video keyframes every 2 s, Windows OCR into FTS5, hybrid ranking, find similar, model download in the app (10.1). RAM++ tags and two-pass sampling moved to milestone 4 | "Running in the forest" returns the right seconds |
| 3. Audio (**built**) | Whisper large-v3-turbo with Silero VAD (transcripts with times, FTS5), CLAP every 10 s for sounds, both on ONNX Runtime (10.3). PANNs/BEATs tags not needed: CLAP covers them | "My boot is full of water" finds the clip |
| 4. Understanding (**built**) | A 2B vision-language model on ONNX Runtime (Qwen3-VL with a graphics card, Qwen3.5 on the processor) describes every part of a video and gives tags; parts cut where the smart-search vectors change; models unloaded to make room on the card (10.4). RAM++ and a 9B model dropped | Long, specific queries work; VRAM never overflows |
| 5. People + places (**built**) | Faces (YuNet + SFace, ONNX Runtime on the CPU) grouped into people with corrections that stick; offline town names (GeoNames); camera files borrow the phone's place; offline world map (10.2). Clock-offset fix and full-res re-read later | People and Places screens |
| 6. MCP + Ask (**built**) | MCP server for Claude Desktop with privacy switches and a sharing log (10.5); local "Ask" with the description model (10.6) | The boot example works from Claude Desktop |
| 7. Phone (**built**) | Phone page over Tailscale, paired with a QR code; Syncthing folders checked every 2 minutes (10.6). GPS log import (0.7.0); Android app with backup and a phone-only mode (0.10.0, 0.11.0) | Search from the phone away from home |
| NAS (**built**, 0.6.0) | ImageSorter in Docker on the NAS, used from a browser with a password | PC can sleep; search works 24/7 |

**Stack:**
- Python 3.12 with `uv`
- ONNX Runtime with DirectML (built, milestone 2); PyTorch (CUDA) only where a later model needs it
- FFmpeg full build with NVDEC, ExifTool
- llama.cpp (CUDA release build)
- SQLite (FTS5 + sqlite-vec)
- The app today: a small local web server (Python standard library) with a plain HTML/CSS/JS
  page shown in a pywebview window, packaged with PyInstaller. FastAPI and the MCP Python SDK
  come with search; a move to Tauri stays possible because the page only talks to a local API

### 10.1 Milestone 2 as built, and where it differs from the plan

Measured on CPU with 120 COCO photos and a few test videos (December 2026). The numbers that
matter on a real library (speed on a 3060 Ti, recall on your own photos) still need measuring.

- **Runtime: ONNX Runtime with DirectML** (`onnxruntime-directml`), not PyTorch/CUDA. It runs on
  any DirectX 12 graphics card (NVIDIA, AMD, Intel) with no CUDA install, which matters for an
  app anyone can download, and the download stays small (CUDA libraries alone are ~2.5 GB). DirectML is in
  sustained engineering (no new features, still supported); Microsoft points new work at Windows
  ML, which installs execution providers at run time through a Windows catalog. That adds moving
  parts for little gain here, so it can wait. The CPU is the fallback, and search text always runs
  on the CPU so typing never waits for indexing.
- **Models: SigLIP 2 from the onnx-community exports**, pinned to a revision and checked with
  SHA-256, downloaded on first use:
  - *Standard*: base-patch16-256 (768-d), vision fp16 + text int8, 504 MB. Default.
  - *Best*: so400m-patch16-256 (1152-d), 1.6 GB, offered when a graphics card is found.
  - Vision int8 was measured worse than fp16 (rankings changed), so it is not used; text int8
    ranked the same as fp32. fp16 vision gave the same results as fp32.
  - Input: squash to 256×256 (no crop) and scale to [-1, 1]; text lower-cased and padded to 64
    tokens, like the original preprocessing. German and other languages work (multilingual Gemma
    tokenizer).
- **"Not a match" line**: SigLIP gives a probability, not just a rank. Results are shown when the
  model's own probability is above 1 in 5,000 (cosine ≈ 0.073 for Standard). If nothing passes,
  the 30 closest are shown and labelled as weak, so "unicorn on a skateboard" does not pretend.
- **Find similar** uses a per-picture line: unrelated photos already score ~0.5 with each other,
  so a result must stand out from that picture's own background (median + 2 robust deviations,
  never below 0.5).
- **Hybrid ranking**: picture score plus a fixed bonus when every word matches the file or folder
  name, camera, app, date or the text in the picture. Simpler than Reciprocal Rank Fusion and
  easy to explain; revisit when tags, captions and transcripts add more signals.
- **Videos: keyframes** (only those are decoded, so it is fast), at least 2 s apart, at most 240
  per video, falling back to one frame every 2 s when a video has few keyframes. A frame that
  looks the same as the one before (cosine > 0.95) is dropped. A search hit opens the video one
  second before the matching frame. Shot detection and two-pass sampling are not needed yet.
- **Text in pictures: Windows.Media.Ocr** (via pywinrt) instead of Florence-2: built into Windows
  10/11, no download, no GPU, reads the languages installed in Windows. Only photos for now;
  video frames would follow with the two-pass sampler. The text goes into SQLite FTS5
  (diacritics folded, so "backerei" finds "Bäckerei").
- **Vectors in memory, not sqlite-vec**: float16 vectors are stored in SQLite and loaded into one
  numpy matrix (roughly 55k vectors and 85 MB for a 250 GB library with the Standard model); a search
  is one matrix product, a few milliseconds. New vectors are appended without a reload.
  sqlite-vec stays an option if libraries get much bigger.
- **Not yet**: RAM++ tags (zero-shot tags from the SigLIP vectors are the cheaper first step),
  OCR on video frames, re-ranking.

### 10.2 Milestone 5 as built, and where it differs from the plan

Built before audio because it needs no graphics card and little download, and because "photos of
Anna in Lisbon" is what most people search for. Measured on NASA crew photos (public domain) and a
demo library with GPS (December 2026).

- **Faces: YuNet (detector, MIT) and SFace (recognizer, Apache-2.0)** from the OpenCV Zoo, run
  with ONNX Runtime on the CPU (2 threads, so it shares the processor with the other steps). 39 MB
  together, pinned and checked like the search model. InsightFace's models were not used: their
  licence does not allow commercial use, and the app should stay shareable.
  - Our own pre- and post-processing (no OpenCV dependency): YuNet's outputs decoded and filtered
    with NMS, the face aligned to the ArcFace 5-point template with a similarity transform. Boxes
    match OpenCV's `FaceDetectorYN` within about 1 px; vectors agree with `FaceRecognizerSF` at
    cosine 0.97 to 0.999.
  - Photos are read at up to 1600 px, videos at 6 moments at up to 1280 px; faces under 36 px are
    skipped, at most 40 per picture. In a video the same person counts once.
  - Measured: the same person 0.53 to 0.95 cosine, different people at most 0.38.
- **Grouping**: link faces whose cosine is at least 0.55 (to any of their 30 nearest), then merge
  groups whose centres are at least 0.50 alike. A person needs at least 2 faces; single faces stay
  under "Seen once". Grouping runs again after each faces step, and people keep their number (and
  name) by a vote of their faces. A face the user moved is locked; "not this person" is
  remembered. Hidden people stay out of the People screen.
- **Not yet**: re-reading a full-resolution frame when a face is small or blurred, a graphics card
  for faces (2 processor threads did about 14 photos a second in the test, not counting reading
  the files, which is enough), and face search by example.
- **Places: GeoNames cities1000** (CC BY 4.0, 162,000 towns, 3.8 MB compressed) shipped with the
  app; country names in 10 languages from CLDR, and other-language names of cities over 100,000
  people (so `München` and `Lissabon` work). Nearest town by a 1° grid, a bigger town wins when it
  is about as near (within 1.5 × the distance + 2 km), nothing beyond 60 km (sea).
- **Borrowing**: a camera file without GPS but with a real capture time takes the place of the
  nearest phone photo in time, within 2 hours, compared in local wall-clock time (both clocks
  show local time). Messaging-app files and screenshots never borrow: their dates are when they
  were sent or saved. The viewer says "Probably" and how many minutes apart. The camera clock
  offset fix from 6.4 is still to do.
- **Search**: names of people and places in the library are taken out of the search text and
  become filters; the rest goes to SigLIP as before. A search of only names lists newest first.
- **Map**: Natural Earth 1:50m land and borders (public domain, 454 KB) drawn on a canvas with
  Web Mercator; photos cluster on a 64-pixel grid. No map tiles, no internet. "Show on map"
  (OpenStreetMap in the browser) is still offered for files with their own GPS.

### 10.3 Milestone 3 as built, and where it differs from the plan

Measured in December 2026 on a 4-core cloud processor (no graphics card): 20 LibriSpeech
dev-clean clips (English) and 20 Multilingual LibriSpeech clips (German), 400 ESC-50 clips (50
kinds of sound), and two NASA videos (public domain).

- **Speech: Whisper, our own decoding on ONNX Runtime** (no PyTorch, no transformers). The
  onnx-community exports (encoder, and a decoder with a key-value cache), pinned and checked. The
  log-mel input and OpenAI's decoding rules (timestamps, suppressed tokens, the first timestamp at
  most 1 s in, no-speech probability, compression ratio over 2.4 = a repetition loop) are
  reimplemented; the features match the reference exactly.

  | Model (download) | Wrong words, English | German | Speed on the processor (× real time) |
  |---|---|---|---|
  | large-v3-turbo, int8 (1.09 GB) **Standard** | 4.7 % | 10.1 % | 1.6 to 2.2 |
  | large-v3-turbo, fp16 encoder for the graphics card (1.72 GB) | 4.7 % | 10.3 % | 0.7 (meant for the GPU) |
  | small, int8 (254 MB) **Fast** | 8.3 % | 19.7 % | 3.5 to 4.2 |
  | base (for comparison) | 10.7 % | 28.8 % | 8.5 to 11 |

  The language is detected once per video, on its longest stretch of speech (0 of 40 wrong). Given
  the wrong language Whisper translates instead of writing down, so one language per video is
  safer than one per window. A 9-minute radio call with the ISS (crackly, several speakers) took
  3.5 minutes with the standard model and was nearly word-perfect after the first noisy seconds.
- **Silero VAD v5** (MIT, 2 MB) finds where someone speaks; only those parts go to Whisper, in
  windows of up to 30 seconds. Silence costs almost nothing and Whisper cannot invent text there.
- **Sounds: LAION CLAP (larger_clap_general**, Apache-2.0), audio half in fp16 (143 MB, same
  results as full precision), text half int8. One vector per 10 seconds of sound, silent parts
  skipped, long videos decoded piece by piece. On ESC-50: the right kind first for 91 % of clips.
  A clip counts at a score of 0.30 *and* when it fits the search better than 61 everyday sounds
  (speech, music, traffic, ...): 81 % of clips found, 87 % of what is found right.
- **Names are not sounds.** CLAP reads a name like "Owen" or "Hamburg" as "someone speaking" and
  matched read-aloud speech above any reference sound. A bigger reference list (the 540 AudioSet
  classes) cut those mistakes but also cut recall to 65 %. So only searches with a word that names
  something audible (about 400 words: animals, vehicles, instruments, weather, household, human
  sounds) are compared with sounds at all. What people say is found through the transcripts.
- **Search**: transcript lines go into FTS5 (accents folded). A line counts when it holds all the
  words of a short search, or three quarters of a longer one; the next line is read with it,
  because Whisper splits sentences. It adds to the picture score, so a video where it is said and
  also seen ranks first. Searching works without smart search too.
- **Not yet**: speed on a graphics card (DirectML) is unmeasured; sound search in German (CLAP
  understands English only); who is speaking (speaker names); "people talking" as a sound (CLAP
  scores speech poorly, the transcript covers it). Pausing stops even in the middle of a long
  video; that video is then done again from its start, which could later resume where it stopped.

### 10.4 Milestone 4 as built, and where it differs from the plan

Measured in December 2026 on a 4-core cloud processor (no graphics card): 30 MSR-VTT test clips
(YouTube, with human captions) and 14 Kinetics clips (archery, bowling, kite flying, high jump,
marching), 6 frames per clip at 448×256, about 800 prompt tokens.

- **No llama.cpp, no PyTorch.** The plan was a 9B model in llama.cpp. A 2B model in the 4-bit
  onnx-community exports runs on the ONNX Runtime the app already ships (DirectML or the
  processor), with our own prompt building (the Qwen processor's 32-pixel resizing, 2×2 patch
  merging and 3-D "M-RoPE" positions) and greedy decoding, like Whisper's in 10.3. A 9B model would
  need about 6 GB of video memory next to the other models and would take minutes per video on the
  processor; for one or two sentences per part, 2B is enough.
- **Two models, chosen by hardware:**

  | Model (download) | Valid JSON | Seconds per clip on the processor (pictures + prompt + answer) | Answer |
  |---|---|---|---|
  | Qwen3.5 2B, 4-bit (1.8 GB) **without a graphics card** | 44 of 44 | 24 (8.0 + 9.7 + 6.3), 69 new tokens | Short and exact; clean tags |
  | Qwen3-VL 2B Instruct, 4-bit (1.5 GB) **with a graphics card** | 43 of 44 (one cut off; its summary is still read) | 31 (8.9 + 6.9 + 15.0), 104 new tokens | Longer, more guessing ("possibly a kite", "injury"); often copies the words of the prompt as tags |

  On the Kinetics clips Qwen3.5 named 12 of 14 activities (it missed two of three kite clips),
  Qwen3-VL 11 or 12 (all kites, but two high jumps became a pole vault and a long jump). Qwen3.5's layers are mostly linear
  attention, which the export runs as If/Scan loops; DirectML may hand those to the processor.
  Qwen3-VL is an ordinary transformer (GroupQueryAttention, 4-bit MatMulNBits), which suits
  DirectML, so it is the choice with a graphics card. **Neither has been timed on a graphics card
  yet**; that is the first thing to measure on the 3060 Ti.
- **Parts, not fixed sampling:** a video is cut where its smart-search vectors (every 2 s) move away
  from the running mean of the part (cosine under 0.72), parts of 6 to 60 s, at most 12 per
  video; without vectors, every 30 s. Each part gets 6 frames with their times in the prompt, and
  a video with several parts gets one more, text-only call for a summary of the whole. In a test
  video made of two clips the cut fell at 9.96 s, where the second clip starts at 10 s.
- **Tags from the same answer**, not RAM++ or SigLIP zero-shot against a fixed list (that gave too
  many confident wrong tags). Tags are cleaned: lower case, simple plurals, no words that fit
  nearly any picture ("person", "outdoor", colours, clothing) or that echo the prompt ("place",
  "activities"). The library shows tags used at least twice as filters.
- **Search:** descriptions go into FTS5 with the Porter stemmer ("candle" finds "candles"). A
  description counts when it holds most of the words of the search; it adds to the picture score
  and the result opens at its part. The stemmer also joins words that only look alike: "bowling"
  finds "a bowl" (ranked below the real match).
- **Room on the graphics card:** before loading, the step unloads the speech, sound and smart-search
  models, which load again when needed; the model is unloaded after each round of indexing.
- **Not yet:** speed on a graphics card; naming people in descriptions (the prompt forbids
  guessing names; well-known characters like "Minnie Mouse" are still named). German descriptions
  and using what is said came in 0.6.0 (10.6).

### 10.5 Milestone 6 as built, and where it differs from the plan

- **A separate program reads the index itself.** `ImageSorter-mcp.exe` (a console program next to
  `ImageSorter.exe`, sharing its libraries) is what Claude Desktop starts. It speaks MCP over
  stdin and stdout and opens `index.sqlite` directly instead of talking to the app's local
  server, so Claude can search while ImageSorter is closed and no window pops up. SQLite in WAL
  mode lets it read while the app indexes; it writes only the sharing log and which drives are
  connected. The smart-search model is loaded on the first search that needs it.
- **No MCP SDK.** The protocol part is under 200 lines of standard library (initialize with
  version negotiation, tools/list, tools/call, ping), so it adds nothing to the download and the
  built program answers `initialize` within 0.1 s (measured on Linux; not yet timed on Windows). It was checked with the official MCP Python client
  (initialize, list, call, picture, ping), from source and as the built program.
- **Seven read-only tools, fewer than planned:** `library_overview`, `search` (query plus
  filters: kind, person, place, tag, from/to dates; sorted by best match, newest or oldest),
  `get_item` (summary, parts with times, tags, transcript, text in the picture, people, place,
  camera, file), `find_similar`, `list_people`, `list_places`, `get_picture`. Transcript and
  description searches are part of `search` (one tool finds the moment, whatever matched), and
  `day_timeline` is `search` with a date. All are marked read-only; nothing writes, so
  `create_album` and deep links are left out.
- **Privacy switches:** Claude's access as a whole (off at first), **Pictures** (off; JPEG of 384
  to 1024 pixels, 512 by default) and **Folders** (off: file names only). Checked on every call,
  so a change applies at once. Hidden people are never named and unnamed faces only counted.
  Every call is logged (time, tool, arguments, items, pictures, bytes; the newest 500 are kept)
  and Settings lists it. Not built: private albums (there are no albums yet) and a log per chat
  (MCP does not tell the server which chat a call comes from). Blurring faces came in 0.6.0 (10.6).
- **Pictures** come from the file itself (a video frame through FFmpeg at the requested second, by
  default the middle). When the drive is not connected, from the frames kept on the SSD if
  "Keep video frames" is on (10.6), otherwise from the 400-pixel preview.
- **Setup:** Settings → Ask Claude → **Add to Claude Desktop** merges an `imagesorter` entry into
  `claude_desktop_config.json` in `%APPDATA%\Claude` and, for the Microsoft Store version, in
  `%LOCALAPPDATA%\Packages\Claude_*\LocalCache\Roaming\Claude`, after a backup; a broken file
  is not touched. The uninstaller removes the entry again. The same entry is shown for other MCP
  apps.
- **Not yet:** timing with a large library: `search` returns at most 50 items, `get_item` at most
  120 transcript lines. The local "Ask" mode came in 0.6.0 (10.6).

### 10.6 Milestone 7 and the rest of milestone 6 (0.6.0), and where they differ from the plan

- **The phone page is a second listener, not the app's own server opened up.** The app window's
  server stays on 127.0.0.1 with its session token. When the phone page is on, a second small
  server listens only on the PC's Tailscale address (100.64.0.0/10, found with `tailscale status
  --json`, or the route Windows picks to Tailscale's resolver 100.100.100.100), port 47380. It
  serves a page made for phones (`ui/m.html`, plain JS like the rest) and a whitelist of
  read-only API routes: search and the timeline, one item, previews, files with Range requests
  for video, faces, people, places, Ask. Everything else answers 404. It moves when the Tailscale
  address changes and stops when Tailscale stops (checked every 30 s). No port is opened on the
  router and nothing goes through a server of ours; the PC must be on and ImageSorter open.
  Plain HTTP inside Tailscale (which is WireGuard-encrypted), so the page is no "secure context":
  no service worker, so no offline cache, but "Add to Home screen" works. HTTPS through `tailscale
  cert` would allow a full PWA later.
- **Pairing, not a password:** Settings shows a QR code with the page's address and a one-time
  code (8 characters from 32, valid 10 minutes, dead after 20 wrong tries). The page trades it
  for a random key of its own (kept in the phone browser's storage, sent as a header, or in the
  URL of pictures and videos); the PC keeps only its SHA-256 and when it was last used. Removing a
  phone in Settings ends its access at once. The QR code is drawn by segno (BSD).
- **Syncthing without its API:** a library folder with a `.stfolder` in it is a Syncthing folder.
  Every 2 minutes ImageSorter takes a fingerprint of each such folder (files, bytes, newest change;
  Syncthing's `.syncthing.*.tmp` files and `.stversions` left out) and, if it changed, scans only
  that folder (the indexer can now scan some folders instead of all) and runs the steps after it.
  No API key is needed; new files show up within about 2 minutes of arriving.
- **Not built from the plan:** the GPS log import (GPX for the camera); Wake-on-LAN; starting
  ImageSorter with Windows. Nothing on the phone writes to the library.
- **Ask on this PC** uses the description model (Qwen3.5 or Qwen3-VL 2B) as a text model in two
  calls instead of a free tool loop, which a 2B model does poorly: first it turns the question
  into one JSON search (words, one of the named people, one of the places in the library, dates,
  photos or videos, order) or a list of places with dates; ImageSorter runs it with the same
  code as Claude's `search` tool (but nothing is logged or shared, and it works with Claude's
  access off); then the model answers from the first 8 results in at most three sentences with
  [1]-style references, which the app turns into links. A name the library does not know is
  dropped from the search and the model is told. The items found are shown under the answer.
  The 2B planner alone was unreliable (it chose the places list for every question, and filled in
  a person or dates from the lists in the prompt), so its plan is checked against the question:
  three examples in the prompt; a person or place the question does not name is dropped; the
  people, places (under any of their names) and years the question does name are added with the
  app's own name recognition; dates are kept only if the question speaks of time. Measured on a
  4-core CPU with five test questions (English and German): 26–42 s each, all five searches
  right afterwards (two of five before). The answers are plain and sometimes vague ("Jonas was
  with someone"), and the model can only say what descriptions, names and places hold.
- **German descriptions:** a setting (English or Deutsch). With German, the system prompt and every
  request are written in German (the JSON keys stay English). An English request that asked for
  German, in the system prompt and again at its end, was not enough: Qwen3.5 then wrote the
  whole video's summary in German but each part, the tags and photos in English. The German is
  good but not flawless for a 2B model (now and then a wrong article or case). Search keeps
  working in both languages; German stopwords and generic words are filtered, but the Porter
  stemmer is English and compound words are not split. A small model repeating itself in tags
  ("grün-grün", then "grün-gr" cut off) is filtered out.
- **What is said, in descriptions:** each part's request gets the transcript lines that overlap
  it (at most 500 characters, and only if the video has at least 4 words), marked as machine-made
  and possibly wrong. In a first test the 2B model then described mostly the (misheard) speech
  and put words from it into the tags, losing what was seen; the request now asks it to describe
  what is seen, add the occasion only where the words clearly fit, and take no names or quotes
  from them. (A first wording, "a machine wrote it down", was itself described as "a machine
  writes down their words".) Now the NASA radio-call video keeps its picture descriptions and
  gains "amateur radio" and "students" from what is said; the model still now and then takes a
  name from misheard speech. Videos described before their speech was written down are described again (marked
  `+said` in the index).
- **Blurring faces for Claude:** with *Pictures* on, every face in the picture that is not one of
  the named, not hidden people of that item is pixelated and blurred before it is sent. Faces are
  found again in the picture (YuNet at 1024 pixels or more, score 0.6) and compared with the
  stored SFace vectors of the named people in that item (kept at cosine 0.45 or more). Without
  the face models nothing is sent. In a test with six astronauts and one named, the five others
  dropped to under a third of their sharpness and the named one kept over 80 %.
- **Kept video frames** (an option, off at first: Settings → Ask Claude): the `frames` step keeps
  one frame per 15 s of each video (at most 24, in the middle of each stretch) as WebP, 1024
  pixels on the longest side, quality 80, in `kept_frames/ab/<id>/<milliseconds>.webp` next to the
  index. While the drive is unplugged, `get_picture` sends the kept frame nearest to the second
  asked and tells Claude at which seconds frames are kept; the viewer shows them too. Measured
  on 12 videos: 8–50 KB a frame, about 25 KB on average, so roughly 0.1–0.2 MB per minute of
  video and at most about 1 MB per video. Turning it off keeps what was stored; a button
  deletes it.

---

## 11. Open questions

Answered: the library is a **mix** of photos and videos; the app should work for **anyone**, so
all common phone formats and messaging-app files are handled (1.1, 6.11).

- **Which drives?** Internal HDD/SSD and USB drives. Is any drive usually unplugged?
- **Frames to Claude:** OK to send small frames, or text-only plus the local model?
- **Licence for ImageSorter itself:** answered: GPL-3.0-or-later (0.6.0).
- **Before publishing the Windows app** (beyond your own GitHub downloads): the bundled FFmpeg
  comes from imageio-ffmpeg and is a GPL v3 build (`--enable-gpl --enable-version3`; the exact
  configuration is in `ffmpeg\BUILD.txt` of the app folder). Shipping it as a separate program is
  fine, but the GPL text and a source offer must come with it, or an LGPL build should replace it.
  HEIC decoding uses pi-heif (libheif + libde265, LGPL) and deliberately not pillow-heif, which adds
  the GPL x265 encoder. ExifTool is under the Perl licence. `packaging/THIRD-PARTY-NOTICES.txt`
  lists everything; code signing would remove the SmartScreen warning.

---

## 12. Mockups

Clickable mockups of Search, Clip detail, Ask (MCP/privacy), Places, People, Indexer, Architecture
and the Android companion are in the design canvas
"Media Indexer for Windows + NAS — Concepts & Mockups". Everything shown there is sample data.

---

## Sources

- Immich: [remote machine learning](https://docs.immich.app/guides/remote-machine-learning),
  [ML hardware acceleration](https://docs.immich.app/features/ml-hardware-acceleration),
  [video scene search discussion #5936](https://github.com/immich-app/immich/discussions/5936)
- Qwen3-VL in llama.cpp / GGUF: [Unsloth Qwen3-VL guide](https://unsloth.ai/docs/models/qwen3-vl-how-to-run-and-fine-tune);
  video via frames in Ollama: [eyeroll Ollama backend notes](https://mnvsk97.github.io/eyeroll/backends/ollama/)
- Qwen3.5 family (0.8B–397B, native multimodal): [Unsloth Qwen3.5 GGUF collection](https://huggingface.co/collections/unsloth/qwen35),
  [Qwen3.5-9B GGUF](https://huggingface.co/unsloth/Qwen3.5-9B-GGUF),
  [NVIDIA NeMo Qwen3.5-VL coverage](https://docs.nvidia.com/nemo/automodel/model-coverage/vision-language-models/qwen/qwen3-5-vl)
- Qwen3-VL-Embedding / Reranker: [Hugging Face 2B](https://huggingface.co/Qwen/Qwen3-VL-Embedding-2B),
  [technical report](https://arxiv.org/abs/2601.04720)
- SigLIP 2: [paper](https://arxiv.org/pdf/2502.14786), [ONNX export example](https://huggingface.co/occurra/siglip2-large-patch16-384),
  [NVIDIA notes on ONNX/TensorRT export](https://docs.nvidia.com/vss/latest/models/clip-object-embeddings.html)
- RAM++: [recognize-anything](https://github.com/xinyu1205/recognize-anything); Florence-2 for local vision:
  [overview](https://botmonster.com/ai/run-vision-models-locally-florence-2-qwen-vl/)
- Audio: [PANNs paper](https://arxiv.org/pdf/1912.10211); CLAP for text-to-audio retrieval
  ([DCASE 2026 report](https://arxiv.org/html/2603.25767v1))
- Faces & licensing: [InsightFace README](https://raw.githubusercontent.com/deepinsight/insightface/HEAD/README.md),
  [InsightFace licensing](https://www.insightface.ai/solutions/face-recognition-licensing),
  [AuraFace](https://huggingface.co/blog/isidentical/auraface), [face recognition playbook](https://fullstackcv.github.io/playbook/face/),
  [OpenCV Zoo (YuNet, SFace)](https://github.com/opencv/opencv_zoo)
- Shot detection: [TransNetV2 PyTorch](https://pypi.org/project/transnetv2-pytorch/)
- Windows AI APIs (Copilot+ NPU requirement): [Microsoft Learn: Windows AI APIs](https://learn.microsoft.com/windows/ai/apis/)
- Embedded vector DB trade-offs: [Actian comparison](https://www.actian.com/blog/developer/comparing-embedded-vector-databases/)
- Prior art for local video search: [Jumper review](https://www.provideocoalition.com/review-ai-driven-video-search-with-jumper/)
