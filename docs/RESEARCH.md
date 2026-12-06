# ImageSorter: an AI media indexer for Windows + NAS

Research notes and a recommended design for building a semantic photo and video indexer, like the
Mac-based pipeline in the reference video, on **Windows (with an NVIDIA GPU) plus a NAS**, with an
**Android phone** as companion.

Status: research and design only (December 2026). Model choices and every throughput figure here
are estimates. Measure them on a 1% sample of the library before committing.

---

## 1. Short answer

**Yes, all of it can be done on Windows/NAS.** In some areas a Windows PC with an NVIDIA GPU is
*better* suited than a Mac.

- **Apple Vision does not run outside Apple platforms.** It is a macOS/iOS framework tied to the
  Neural Engine. Every job it did in that pipeline (classification tags, OCR, saliency, face
  detection) has an open model that runs on CUDA, and usually a better one.
- **SigLIP 2, Qwen3-VL/Qwen3.5 and Whisper** are cross-platform already. They run on Windows
  through PyTorch, ONNX Runtime or llama.cpp.
- The NAS should **store and serve**, not compute. Its CPU is far too weak to analyse 13 TB of video
  frame by frame. It works well as the always-on home for the index and a light search API, though.
- **Recommended setup (Option D below):** the Windows PC runs the heavy pipeline in nightly batches.
  The NAS keeps the originals, the database and a small search service, so the phone and Claude can
  search 24/7 while the PC sleeps.

---

## 2. The original pipeline and its Apple-only parts

| # | Stage in the video | Apple-only? |
|---|---|---|
| 1 | Adaptive frame sampling (dense on action, ~1 frame/10 s on static shots) | Probably AVFoundation, but the idea is portable |
| 2 | Per-frame tags from **Apple Vision** | **Yes** |
| 3 | Audio analysis (likely Apple SoundAnalysis + Speech) | **Yes** |
| 4 | **SigLIP 2** frame embeddings (~1000-d), text-to-image search | No |
| 5 | Merge per-frame info per video | No |
| 6 | Collage of frames into **Qwen3-VL** for "what happens" | No |
| 7 | Face detection + clustering, re-read full-res frame when quality is poor | Partly (Vision face detection) |
| 8 | Location inference: camera files borrow GPS from phone files of the same day | No |
| 9 | MCP server so Claude can search, look at frames and pin moments | No |

---

## 3. Replacement map (Windows / Linux / NAS)

| Stage | Recommended | Alternatives | Notes |
|---|---|---|---|
| Decode + sampling | **FFmpeg with NVDEC** (`-hwaccel cuda`, `scale_cuda` to ~384–512 px), two passes (see 6.1) | PyAV, Decord, OpenCV | Decode at low res on the GPU, so the CPU is not the bottleneck |
| Shot cuts | **TransNetV2** (PyTorch/ONNX port) | PySceneDetect `AdaptiveDetector`, FFmpeg `scene` filter | Always keep one frame per shot |
| Tags (replaces Apple Vision) | **RAM++** (Recognize Anything, ~4.5k tags, open-set) | Florence-2 `<OD>`/`<DENSE_REGION_CAPTION>`, zero-shot tags from SigLIP 2 against a vocabulary | SigLIP 2 zero-shot tags cost nothing extra: the vectors already exist |
| Text in frame (OCR) | **Florence-2** `<OCR>` (MIT) | PaddleOCR / RapidOCR (ONNX) | Signs, screens, menus, documents |
| Speech | **faster-whisper large-v3-turbo** (CTranslate2, CUDA) with word timestamps | whisper.cpp (Vulkan for AMD/Intel) | Timed transcript, language detection |
| Sound events | **PANNs CNN14** or **BEATs** (AudioSet, 527 classes) | EfficientAT | Labels like rain, laughter, engine, dog |
| Sound search | **CLAP** (LAION-CLAP or newer variants) audio vectors | n/a | Makes "waves crashing" a text→audio search |
| Image↔text vectors | **SigLIP 2 so400m-patch14-384** (1152-d), fp16 on CUDA | SigLIP 2 base (768-d) for speed; ONNX exports run on DirectML/OpenVINO | Same model as the video. Fixed-resolution variants export to ONNX; NaFlex does not |
| Clip-level vectors (new) | **Qwen3-VL-Embedding-2B** (2048-d, Apache-2.0, native video input) | n/a | Optional second index for "what happens in this clip" queries |
| Clip understanding | **Qwen3.5-9B** (Q4 GGUF + mmproj) or **Qwen3-VL-8B** in **llama.cpp** `llama-server` | Gemma 4 12B; Qwen3.5-27B / 35B-A3B on 24 GB+; vLLM in WSL2 for batching | Send frames as **separate images**, not a collage. Ask for strict JSON |
| Re-ranking (new) | **Qwen3-VL-Reranker** on the top ~50 results | n/a | Higher precision for long, specific queries |
| Faces | **InsightFace** SCRFD + ArcFace (`buffalo_l`) via ONNX Runtime GPU; HDBSCAN clustering | **YuNet + SFace** (Apache-2.0), **AuraFace** (Apache-2.0 weights) | InsightFace *models* are non-commercial: fine for a personal library, swap if this is ever sold |
| Metadata | **ExifTool** (`-api LargeFileSupport`, QuickTime GPS/`CreationDate`) | MediaInfo | Camera, lens, GPS, timezone tags |
| Places | Phone GPS fixes plus an optional GPS track, with camera clock-offset correction; **offline reverse geocoding** (GeoNames / `reverse_geocoder`) | Self-hosted Nominatim | See 6.4 |
| LLM runtime | **llama.cpp `llama-server`** (OpenAI-compatible, parallel slots) | Ollama, LM Studio; vLLM (Linux/WSL2) | Ollama has no native video input, so sample frames client-side anyway |
| Database | **PostgreSQL 17 + pgvector** (HNSW, `halfvec`) + built-in full-text search | VectorChord (what Immich uses), LanceDB (embedded), Qdrant | One store for metadata, vectors, full text and geo |
| API + MCP | **FastAPI** plus the **Python MCP SDK** (streamable HTTP) | n/a | The same functions back the UI, the phone and Claude |
| UI | Web app (React/Svelte) served by the API; optional **Tauri** wrapper on Windows; PWA on Android | Electron | One UI everywhere |

**Windows-native AI APIs (Copilot+ PCs).** Windows now ships on-device Image Description and
segmentation APIs. They need an NPU, an MSIX-packaged app and run one image at a time, so they are
not a fit for a 13 TB batch job. The CUDA GPU path is far faster.

**AMD / Intel GPUs.** It works, with more friction: llama.cpp via Vulkan or HIP, ONNX Runtime via
DirectML or MIGraphX (AMD) and OpenVINO (Intel Arc / iGPU), whisper.cpp via Vulkan. NVIDIA is the
path of least resistance.

---

## 4. Where to run it

| Option | What | Pros | Cons | Verdict |
|---|---|---|---|---|
| **A** All on NAS | Immich or PhotoPrism in Docker | Least work, always on | Weeks of CPU time for 13 TB; videos get one picture each; no speech, sound or clip understanding | Photos only |
| **B** Immich + PC GPU | Immich server on the NAS, `immich-machine-learning` on the Windows PC (Docker Desktop / WSL2, CUDA) as a remote ML URL | One evening of setup; fast CLIP search and face detection | Still no moment-level video search, audio or VLM; facial *recognition* clustering still runs on the server | Quick win now, in parallel with C/D |
| **C** Custom, PC only | Whole pipeline + DB + UI on the PC; NAS is just an SMB share | Simplest custom build, full power | Search is down while the PC is off | First milestone |
| **D** Custom, split (**recommended**) | PC = batch worker. NAS = Postgres + search API + web UI + MCP endpoint in Docker | Phone and Claude search 24/7; PC sleeps; NAS wakes it with Wake-on-LAN when new files land | Needs a NAS that runs Docker (Synology Plus / QNAP / UGREEN / Unraid / TrueNAS); a bit more plumbing | Target architecture |

**Query-time cost on the NAS.** The NAS must turn the query text into a SigLIP 2 vector. The text
tower runs on CPU via ONNX (int8 quantized) in tens to a few hundred milliseconds, which is fine
for interactive search. VLM re-ranking and frame-based "ask" features need the PC. The NAS can
wake it on demand, or the agent can fall back to text-only answers.

Build C first with the database in Docker. Moving the database container to the NAS is then
essentially the whole migration to D.

---

## 5. Hardware and throughput (estimates)

| GPU VRAM | Fits | Clip model |
|---|---|---|
| 8 GB (RTX 3060 Ti / 4060) | Everything, stage by stage | Qwen3.5-4B or Qwen3-VL-4B |
| **12–16 GB** (3060 12 GB, 4070 Ti Super, 4080, 5070 Ti) | **Sweet spot**: vision models resident, VLM run as its own stage | **Qwen3.5-9B Q4** (~6–10 GB with context) |
| 24–32 GB (3090, 4090, 5090) | Everything resident at once | Qwen3.5-27B or 35B-A3B Q4 for better captions |

**How long might 13 TB take?** These are rough, to be measured:

- 13 TB of footage is roughly 300–1,200 hours, depending on bitrate (4K camera vs phone 1080p).
- Reading it over 10 GbE at 500–900 MB/s takes 4–8 hours. **I/O is not the bottleneck.**
- At ~1 sampled frame every 2–3 s plus photos, expect 1–3 M frames. SigLIP 2, RAM++ and faces at
  hundreds of frames/s add up to hours, not days.
- **The VLM stage dominates.** At ~5–10 s per clip with 16 frames on a 16 GB card, 30–60k clips take
  2–4 days. That is similar to the video's 3 days. Options to speed it up:
  - Batch requests: run several llama-server slots, or use vLLM in WSL2.
  - Use a smaller model for clips under ~10 s.
  - Run the VLM per *shot* only for long clips.

---

## 6. Improvements over the original

### 6.1 Cheaper, smarter sampling (two-pass)
1. **Pass 1, keyframes only** (`-skip_frame nokey`, tiny resolution on the GPU). Compute a motion
   score between keyframes from frame difference or downscaled optical flow, and find cuts with
   TransNetV2.
2. **Pass 2, dense decode only where it matters.** Take a frame every 0.5 s where motion is high,
   one every 10 s on static shots, and always one per shot start.

This keeps the human-like behaviour from the video without fully decoding every file twice.

### 6.2 Moments, not just videos
Index **per frame and per shot**, and aggregate per video only for display. Search returns
*timestamps*, and the UI shows a heat strip of matches along each clip, so a 40-minute vlog
still jumps to the right second.

### 6.3 Hybrid search
- Run vector search (SigLIP 2) and keyword search (Postgres FTS over tags, VLM captions,
  transcripts, OCR text, place names, people) in parallel, then fuse them with
  **Reciprocal Rank Fusion**.
- Filters: date, person, place, device, media type, duration, and "has speech".
- Optionally re-rank the top 50 with Qwen3-VL-Reranker.
- Extra search modes: speech ("where I say *happy birthday*"), sound via CLAP ("fireworks"),
  text in frame ("the restaurant menu").

### 6.4 Better location inference
Upgrade the "same day as a phone photo" rule:
- **Nearest-in-time fix.** Use the phone fix closest in time, interpolating between two fixes, with
  confidence tiers: GPS in file / under 15 min / same day / unknown.
- **Camera clock-offset detection.** Camera clocks are often on the wrong timezone or drift. Find
  camera/phone pairs that show the *same scene* (high SigLIP similarity) within an hour of each
  other. The median time difference gives the per-camera offset; apply it before matching.
- **Optional GPS track from Android** (GPSLogger, OwnTracks, or a Google Timeline export) gives
  minute-level positions for the big camera.
- **Offline reverse geocoding** makes "Lisbon" and "Portugal" searchable words, with no API calls.

### 6.5 Stable identity, so sorting later is safe
Identify files by a **content ID**: size plus xxHash of sampled chunks, with an optional full hash
in the background. Renaming or moving a file, or finally sorting the dump folders, then never
triggers re-indexing. The same ID finds exact and near duplicates (perceptual hash plus vector
similarity), which helps clean up the "big dump" folders.

### 6.6 Stage versioning and resumability
Each stage writes `(content_id, stage, model, model_version, params_hash)`. Upgrading a model
re-runs only that stage. Jobs are idempotent and resumable after a crash or a pause for gaming.

### 6.7 Non-destructive organising
- **Virtual albums and events**: cluster by time gaps plus location, named by the VLM, e.g.
  "Isle of Skye hike, Sep 2017".
- **Suggested folder plan** for the dump folders: a preview of moves, applied only on confirmation.
- **XMP sidecars** (optional) carry keywords and people into Lightroom, digiKam and Resolve.

### 6.8 Editor hand-off
Export a moment as a trimmed clip (FFmpeg stream copy or NVENC), or as a **DaVinci Resolve /
Premiere XML** with in/out points.

### 6.9 Quality signals
Store blur, exposure and an aesthetic score per frame (a small head on the SigLIP vector), so
"best shots of X" and burst de-duplication work.

---

## 7. MCP and privacy

**Tools** (Python MCP SDK, served by the search service):

| Tool | Returns | Sends pixels? |
|---|---|---|
| `search_media(query, filters)` | Moments: file, timestamps, caption, tags, place, people, scores | No |
| `search_transcript(text, filters)` | Matching transcript lines with times | No |
| `get_details(id)` | Metadata, VLM summary, shots, sounds, people, place + confidence | No |
| `get_frames(id, around \| timestamps, count, max_px)` | Downscaled JPEG frames | **Yes, gated** |
| `describe_moment(id, around)` | Text from the **local** VLM about those frames | No |
| `find_similar(id \| frame)` | Visually similar moments | No |
| `list_people()`, `day_timeline(date)` | People; what happened that day across devices | No |
| `pin_moment(id, t)` | Deep link that opens the clip at that second | No |
| `create_album(...)` | Write op, asks for confirmation | No |

**Privacy switches** (shown in the mockup):
- Frames on/off: off means only text leaves the PC, and `describe_moment` uses the local VLM instead.
- Maximum frame size.
- Blur faces of people not named in the question.
- Exclude albums marked Private.
- A per-chat audit log of everything sent.

**Fully local "Ask" mode**: the same tools, driven by a local tool-calling model (Qwen3.5 / Gemma 4)
through llama.cpp. It is slower and a little less sharp, but nothing leaves the house.

---

## 8. Android's role

The phone does not do indexing. It plays three roles:
1. **Capture source.** Auto-upload to the NAS: Immich app, Syncthing, FolderSync or the NAS
   vendor's app. New files make the NAS wake the PC.
2. **Location source.** Phone photos carry GPS, and an optional background GPS track covers the
   big camera.
3. **Search client.** A PWA served by the NAS search service, reached away from home through
   Tailscale/WireGuard, never port-forwarded.

---

## 9. Data model (sketch)

```
files(content_id PK, path, size, mtime, kind, device, taken_at_utc, tz, duration_s,
      gps, gps_source, gps_confidence, place_name, hash_full?, status)
shots(id PK, content_id FK, t_start, t_end)
frames(id PK, content_id FK, shot_id FK, t, thumb_path, blur, aesthetic,
       siglip halfvec(1152), tags text[], ocr text)
audio_segments(id PK, content_id FK, t_start, t_end, kind, label, text, clap halfvec(512))
clip_summaries(content_id PK, model, summary, actions, setting, moments jsonb,
               qwen_emb halfvec(2048)?)
faces(id PK, frame_id FK, bbox, quality, emb vector(512), person_id FK?)
persons(id PK, name, cover_face_id)
stage_runs(content_id, stage, model, model_version, params_hash, finished_at, error)
search_tsv  -- generated tsvector over tags, captions, transcripts, OCR, place, people
```

---

## 10. Build plan

| Milestone | Scope | Done when |
|---|---|---|
| 0. Quick win | Option B: Immich on NAS + remote ML on the PC | Photo search and faces work this week |
| 1. Skeleton | Scanner, content IDs, ExifTool metadata, Postgres in Docker, job queue | 1% sample indexed and resumable |
| 2. Visual search | Two-pass sampling, SigLIP 2, RAM++, OCR, hybrid search API, minimal web UI | "Running in the forest" returns the right seconds |
| 3. Audio | Whisper, PANNs/BEATs, CLAP; speech and sound search | "My boot is full of water" finds the clip |
| 4. Understanding | Qwen3.5/Qwen3-VL clip summaries (JSON), moment captions, re-ranker | Long, specific queries work |
| 5. People + places | Faces with full-res re-read; GPS matching with clock-offset fix; map | People and Places screens |
| 6. MCP + Ask | MCP server with privacy switches, local agent mode | The boot example works from Claude Desktop |
| 7. Split + phone | Move DB + search service to NAS, Wake-on-LAN, PWA, GPS track import | Phone search works with the PC asleep |

Stack: Python 3.12 with `uv`, PyTorch CUDA / ONNX Runtime GPU, FFmpeg (full build with NVDEC),
ExifTool, llama.cpp, PostgreSQL + pgvector, FastAPI, MCP Python SDK, React or Svelte UI, Tauri.

---

## 11. Open questions for the owner

- **GPU model and VRAM?** This decides the clip-model size.
- **NAS model? Does it run Docker?** This decides C vs D.
- **Library mix?** Rough counts of videos vs photos, and RAW formats. RAW needs LibRaw / `rawpy`
  previews.
- **Need for frames to reach Claude**, or text-only plus a local VLM?
- **Personal use only?** If it might ever be shared or sold, use the Apache-licensed face models.

---

## 12. Mockups

Clickable mockups covering Search, Clip detail, Ask (MCP/privacy), Places, People, Indexer,
Architecture and the Android companion are in the design canvas
"Media Indexer for Windows + NAS — Concepts & Mockups". Everything shown there is sample data.

---

## Sources

- Immich: [remote machine learning](https://docs.immich.app/guides/remote-machine-learning),
  [ML hardware acceleration](https://docs.immich.app/features/ml-hardware-acceleration),
  [video scene search discussion #5936](https://github.com/immich-app/immich/discussions/5936)
- Qwen3-VL in llama.cpp / GGUF: [Unsloth Qwen3-VL guide](https://unsloth.ai/docs/models/qwen3-vl-how-to-run-and-fine-tune);
  video via frames in Ollama: [eyeroll Ollama backend notes](https://mnvsk97.github.io/eyeroll/backends/ollama/)
- Qwen3.5 family (0.8B–397B, native multimodal): [Unsloth Qwen3.5 GGUF collection](https://huggingface.co/collections/unsloth/qwen35),
  [NVIDIA NeMo Qwen3.5-VL coverage](https://docs.nvidia.com/nemo/automodel/model-coverage/vision-language-models/qwen/qwen3-5-vl)
- Qwen3-VL-Embedding / Reranker: [Hugging Face 2B](https://huggingface.co/Qwen/Qwen3-VL-Embedding-2B),
  [technical report](https://arxiv.org/abs/2601.04720),
  [Alibaba Cloud blog](https://www.alibabacloud.com/blog/qwen3-vl-embedding-and-qwen3-vl-reranker-for-the-next-generation-of-multimodal-retrieval_602796)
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
- NAS ML limits: [Immich on NAS hardware notes](https://computingforgeeks.com/best-nas-for-immich-photos/)
- Prior art for local video search: [Jumper review](https://www.provideocoalition.com/review-ai-driven-video-search-with-jumper/)
