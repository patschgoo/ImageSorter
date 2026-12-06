# ImageSorter: an AI media indexer for Windows

Research notes and a recommended design for a semantic photo and video indexer, like the Mac-based
pipeline in the reference video, built for **one Windows PC**. An **Android phone** is the
companion, and a **NAS is an optional future step**.

Status: research and design only (December 2026). VRAM figures and every throughput number are
estimates. Measure them on a ~10 GB sample folder first.

---

## 0. Target machine

| Part | Value | What it means for the design |
|---|---|---|
| Library | **~250 GB** (photo/video mix to be confirmed) | Small: the whole first pass fits in **one night**. Time is cheap, so choose quality over speed (5.1) |
| GPU | **NVIDIA RTX 3060 Ti, 8 GB** (Ampere; to be confirmed with `nvidia-smi`) | Every model fits, but **one at a time**. Clip model: Qwen3.5-9B with 6–8 frames (4B as fallback). CUDA, so the easy path for every tool |
| CPU | **AMD Ryzen 7 5800X**, 8 cores / 16 threads, **no integrated graphics** | Strong enough to run a second "CPU lane" next to the GPU (6.10) and to software-decode the files NVDEC can't. The monitor runs on the 3060 Ti, so the desktop keeps ~0.5–1 GB of VRAM: plan on **~7 GB usable** |
| RAM | **32 GB DDR4**; ~10 GB free with Chrome and other apps open, most of it free once they are closed | Plenty. The overnight run gets most of the 32 GB. During the day the indexer checks free RAM and pauses or shrinks its batches rather than competing with the browser. Cap Docker/WSL2 memory (`.wslconfig`) if Immich is tried |
| Board / OS | ASUS ROG Strix B550-A (PCIe 4.0, 2× M.2), Windows 11 Pro (Insider build 26300) | Put the index and frame cache on an M.2 SSD. WSL2/Docker work (virtualisation is on). If CUDA or WSL misbehave, the Insider build is a suspect |
| Storage | Local and USB drives (no NAS yet) | Index on the SSD. Files on HDDs and USB drives that may be unplugged or change drive letter |
| Phone | Android | Backup, GPS log and search client. It does no indexing |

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
| Faces | **InsightFace** SCRFD + ArcFace (`buffalo_l`) via ONNX Runtime GPU; HDBSCAN | ~1 GB | **YuNet + SFace** or **AuraFace** (Apache-2.0) if this is ever shared or sold. InsightFace *models* are non-commercial |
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
- **Content IDs** (size + xxHash of sampled chunks) mean a renamed or moved file, or one copied to
  another drive, is recognised and not indexed twice. They also find exact and near duplicates,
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
| Software decode for 4:2:2 10-bit / ProRes | InsightFace |
| JPEG encoding of the frame cache, clustering (HDBSCAN), geocoding | Clip model (Qwen3.5) |
| SigLIP 2 text encoder for live searches (ONNX) | |

Whisper itself stays on the GPU. On the CPU it runs only a few times faster than real time, which
is too slow for a big backlog.

---

## 7. MCP and privacy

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
less sharp, but nothing leaves the PC.

---

## 8. Android without a NAS

1. **Backup:** Syncthing on the phone and the PC sends new photos and videos to a folder like
   `F:\Phone` on home Wi-Fi. The indexer watches that folder.
2. **Location:** phone photos carry GPS, and an optional GPS log (GPX into the synced folder) covers
   the big camera.
3. **Search:** the app's UI as a PWA, served by the PC's search service. Away from home it goes
   through **Tailscale**, never port forwarding. It works while the PC is on; Wake-on-LAN can wake
   the PC from the home network.

---

## 9. Data model (sketch)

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
                   audio_vectors(segment_id, clap float[512]), face_vectors(face_id, arcface float[512])
```

---

## 10. Build plan

| Milestone | Scope | Done when |
|---|---|---|
| 0. Optional quick win | Immich in Docker Desktop with CUDA, external read-only library | Photo search and faces work this week |
| 1. Skeleton | Volume-aware scanner, content IDs, ExifTool, SQLite, job queue, tray app | A ~10 GB sample folder indexed, resumable, survives a USB drive changing letter |
| 2. Visual search | Two-pass sampling, SigLIP 2, RAM++, OCR, sqlite-vec, hybrid search API, minimal web UI | "Running in the forest" returns the right seconds |
| 3. Audio | Whisper, PANNs/BEATs, CLAP; speech and sound search | "My boot is full of water" finds the clip |
| 4. Understanding | Qwen3.5-9B clip summaries (JSON), model-swapping scheduler | Long, specific queries work; VRAM never overflows |
| 5. People + places | Faces with full-res re-read; GPS matching with clock-offset fix; map | People and Places screens |
| 6. MCP + Ask | MCP server with privacy switches; local agent mode | The boot example works from Claude Desktop |
| 7. Phone | Syncthing folder, GPS log import, PWA over Tailscale | Search from the phone away from home |
| Later | NAS: move drives, index folder and search service | PC can sleep; search works 24/7 |

**Stack:**
- Python 3.12 with `uv`
- PyTorch (CUDA) and ONNX Runtime GPU
- FFmpeg full build with NVDEC, ExifTool
- llama.cpp (CUDA release build)
- SQLite (FTS5 + sqlite-vec)
- FastAPI and the MCP Python SDK
- React or Svelte in Tauri

---

## 11. Open questions

- **Photo/video mix of the ~250 GB?** Mostly videos, mostly photos, or both?
- **Which drives?** Internal HDD/SSD and USB drives. Is any drive usually unplugged?
- **Which cameras?** Any 10-bit 4:2:2 or ProRes files, which need CPU decoding? Any RAW photos,
  which need LibRaw/`rawpy` previews?
- **GPU confirmed?** `nvidia-smi` in a terminal shows the exact card and its memory. A plain
  RTX 3060 has 12 GB, which allows Qwen3.5-9B with 10–12 frames as the default.
- **Frames to Claude:** OK to send small frames, or text-only plus the local model?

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
  [AuraFace](https://huggingface.co/blog/isidentical/auraface), [face recognition playbook](https://fullstackcv.github.io/playbook/face/)
- Shot detection: [TransNetV2 PyTorch](https://pypi.org/project/transnetv2-pytorch/)
- Windows AI APIs (Copilot+ NPU requirement): [Microsoft Learn: Windows AI APIs](https://learn.microsoft.com/windows/ai/apis/)
- Embedded vector DB trade-offs: [Actian comparison](https://www.actian.com/blog/developer/comparing-embedded-vector-databases/)
- Prior art for local video search: [Jumper review](https://www.provideocoalition.com/review-ai-driven-video-search-with-jumper/)
