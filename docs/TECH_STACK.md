# Technology Stack

Research date: 2026-11-27. Items marked **[verify M0]** come from third-party sources or fast-moving projects. Their exact versions, tags and licences must be confirmed in the M0 spike before they are locked in `pyproject.toml` or `package.json`.

## 1. Summary

| Layer | Choice | Licence |
|---|---|---|
| Desktop shell | Electron (current stable) + electron-builder | MIT |
| Frontend | React 19 + TypeScript (strict) + Vite | MIT |
| UI kit / styling | Tailwind CSS + shadcn/ui (Radix primitives) | MIT |
| Data fetching / routing / virtualisation | TanStack Query, TanStack Router, TanStack Virtual | MIT |
| Backend language | Python 3.12 (pinned via `uv`) | PSF |
| API | FastAPI + uvicorn, Pydantic v2 | MIT / BSD |
| Database | SQLite 3.45+ (WAL), FTS5, sqlite-vec | Public domain / MIT-Apache |
| Job queue | Custom, SQLite-backed | — |
| Model runtime (embeddings, faces) | ONNX Runtime (CUDA / DirectML / CoreML / CPU EPs) | MIT |
| VLM / LLM runtime | Ollama (default) or any OpenAI-compatible local server (llama.cpp `llama-server`, LM Studio) | MIT |
| VLM model | Qwen3.5-4B / 9B (default), Qwen3-VL-8B-Instruct (alternative) **[verify M0]** | Apache-2.0 |
| Image–text embeddings | SigLIP2 ViT-B/16 (default), So400m (quality option) | Apache-2.0 |
| Text embeddings | multilingual-e5-base (default), Qwen3-Embedding-0.6B or BGE-M3 (candidates) **[verify M0]** | MIT / Apache-2.0 |
| Face (recommended) | InsightFace `buffalo_l`: SCRFD-10G + ArcFace R50, **user-downloaded** | Code MIT; **weights non-commercial** |
| Face (permissive) | YuNet + SFace (OpenCV Zoo); AuraFace under evaluation **[verify M0]** | Apache-2.0 |
| Clustering | scikit-learn HDBSCAN + NumPy | BSD |
| Image decode | Pillow, pillow-heif, rawpy (LibRaw), tifffile | HPND / BSD / MIT / LGPL (LibRaw, dynamic) |
| Metadata | Pillow EXIF + `exifread`/`piexif`; optional bundled ExifTool | MIT/BSD; ExifTool Artistic/GPL (separate process) |
| Reverse geocode | `reverse_geocoder` (GeoNames data) | LGPL lib / CC-BY data — **[verify M0]**, alternative: ship a GeoNames cities500 table ourselves |
| Hashing | `xxhash` (quick fingerprint), `blake3` (content id) | BSD / CC0-Apache |
| FS watching | `watchdog` | Apache-2.0 |
| Dev tooling | uv, ruff, pyright, pytest; pnpm, ESLint, Vitest, Playwright | permissive |

## 2. Decisions and rationale

### 2.1 Desktop shell: Electron (chosen by owner)

- **Why:** a mature cross-platform shell with a large ecosystem. It gives a custom protocol for serving thumbnails (`protocol.handle`), native folder dialogs, auto-update, and is easy to E2E test with Playwright.
- **Cost:** ~100–150 MB of base install size and higher idle RAM than Tauri. This is acceptable because the Python ML sidecar (~1–2 GB with CUDA libs) dominates the install size anyway.
- **Security posture:** `contextIsolation: true`, `nodeIntegration: false`, `sandbox: true`, a minimal `preload` bridge, a strict CSP, and no remote content.
- **Rejected:** Tauri (lighter, but Rust plus a Python sidecar is two non-JS toolchains; reconsider later). Pure browser + localhost (no native folder picker, weaker "app" feel). Qt/PySide (poorer modern-web UI velocity).

### 2.2 Backend: Python sidecar with FastAPI

- The ML ecosystem (ONNX Runtime, NumPy, scikit-learn, Pillow, rawpy) is Python-first.
- FastAPI gives typed endpoints, automatic OpenAPI (→ generated TS client), SSE and WebSocket support.
- **Python 3.12, not 3.14:** the dev machine has 3.14, but onnxruntime-gpu, rawpy and pillow-heif wheels typically lag 6–12 months on new CPython versions. `uv` installs a pinned 3.12 (or 3.13 if all wheels exist; checked in M0).
- **Sidecar lifecycle:** Electron main spawns the backend with a random free port and a random token passed via env. It health-checks `/api/health`, restarts on crash (with backoff), and kills the process tree on quit.
- **Rejected:** Node-only backend (ONNX Runtime Node exists, but face alignment, HDBSCAN, RAW/HEIC decoding and model tooling are much weaker). Rust backend (high effort, fewer ML libraries). gRPC (unnecessary; HTTP/JSON is enough locally, with binary endpoints for images).

### 2.3 Packaging

- Bundle a **python-build-standalone** interpreter plus a `uv`-locked environment per OS/arch as `extraResources` in electron-builder. PyInstaller is the fallback if that proves fragile.
- GPU libraries: onnxruntime-gpu pulls in the CUDA/cuDNN wheels from PyPI on NVIDIA. Windows also ships the DirectML build for AMD and Intel. macOS uses the CoreML EP from the standard onnxruntime wheel.
- Split installers: "CPU/Universal" and "NVIDIA". Alternatively, the CUDA runtime is downloaded on demand by the model manager **[decide M0]**.
- **Ollama is not bundled.** The first-run wizard detects it on `localhost:11434` and guides installation. Advanced users can point to any OpenAI-compatible endpoint. Bundling `llama-server` is a later option.

### 2.4 Database: SQLite + FTS5 + sqlite-vec

- Single user and a single file. Zero administration, trivially backed up or deleted, ACID, with WAL for concurrent reads during writes.
- **FTS5** handles full-text search over descriptions, tags, place names and person names (`unicode61 remove_diacritics 2` tokenizer, so "zdjecia" matches "zdjęcia").
- **sqlite-vec** (asg017) provides vector tables in the same DB file, and the project was revived in 2026 (v0.1.7+). Exact (brute-force) KNN is enough for our scale:
  - 200k × 768-d image vectors: float32 ≈ 600 MB, int8 ≈ 150 MB, binary ≈ 19 MB.
  - Brute-force int8 KNN over 200k is a few tens of ms. An optional binary-quantised prefilter plus float rescore keeps p95 < 100 ms.
  - ANN indexes (DiskANN/IVF) are alpha in 2026, so we don't depend on them. SQLite's own `vec1` extension is tracked as an alternative.
- All vector access goes through a `VectorIndex` interface. If M0 benchmarks fail the latency target, swap in **usearch** (Apache-2.0, HNSW, memory-mapped file) without schema changes, because SQLite stays the source of truth.
- **Rejected:** PostgreSQL + pgvector (a server process on a desktop, which complicates installs; no benefit at ≤ 1M vectors). Qdrant, Milvus and Chroma (an extra service or process, and duplication of metadata). LanceDB (good, but a second storage engine; reconsider if >1M photos).

### 2.5 Job processing: custom SQLite queue

- A `jobs` table with leases (`lease_until`), priority and attempts. Workers claim batches with `UPDATE … RETURNING`.
- Crash recovery: expired leases return to `queued`.
- Pause, resume and cancel are state transitions. Workers poll a control flag between batches.
- **Rejected:** Celery or RQ (needs Redis). Huey or Dramatiq with an SQLite broker (would work, but we'd be fighting their semantics for per-stage pause and GPU batching).

### 2.6 Inference runtimes

| Task | Runtime | Notes |
|---|---|---|
| SigLIP2 image/text, face detect/embed, text embeddings | **ONNX Runtime** | One runtime and small installs. EP order: CUDA → DirectML → CoreML → CPU. FP16 on GPU, INT8-quantised text models on CPU. |
| VLM descriptions, query parsing LLM | **Ollama** (HTTP) | Handles GPU backends (CUDA, ROCm, Metal, Vulkan), quantisation (GGUF Q4_K_M/Q5), `keep_alive` and structured output (`format` = JSON schema). |
| Model export (dev only) | PyTorch + `optimum`/`open_clip` | Not shipped in the app. We publish our ONNX exports with checksums, or the user exports them via a script. |

**Rejected:** PyTorch at runtime (adds 2–3 GB and is slower to start). TensorRT (NVIDIA-only, with a complex build). vLLM (Linux and server-oriented; overkill for a single user).

### 2.7 Vision-language model

The candidates were evaluated in M0 on 200 personal photos for JSON validity, attribute accuracy, hallucination rate and seconds per image:

| Model | Size (Q4) | Expected speed RTX 5070 | Notes |
|---|---|---|---|
| **Qwen3.5-4B** | ~3–4 GB | ~1–2 s/img | Default for ≤ 8 GB VRAM. Native multimodal, Apache-2.0. |
| **Qwen3.5-9B** | ~6–7 GB | ~2–4 s/img | Default for ≥ 12 GB VRAM if quality is clearly better. |
| Qwen3-VL-8B-**Instruct** | ~6 GB | ~2–4 s/img | Use the `-instruct` tag. The unsuffixed Ollama tag may be the "thinking" variant, which is slower. |
| Qwen3.5-0.8B / 2B | ~1–2 GB | <1 s/img | CPU-only or low-end machines. Captions only. |
| Gemma 3/4 vision, MiniCPM-V, Moondream | — | — | Backup candidates. Check licence terms (Gemma has its own licence). |

Speed figures are estimates, measured in M0. Prompt and image tokens dominate, so the input is downscaled to ≈ 768 px on the long edge.

### 2.8 Image–text embeddings: SigLIP2

- Apache-2.0, multilingual training (109 languages), so **Polish queries work directly** against image vectors without translation.
- ViT-B/16 @ 256 px (768-d) is the default: fast on CPU and GPU. So400m/14 @ 384 (1152-d) is the "high quality" option.
- SigLIP uses sigmoid scoring, so use cosine similarity on L2-normalised vectors for ranking. Calibrated thresholds come from `logit_scale` and `logit_bias` (needed for "is this relevant at all" cut-offs).
- **Rejected:** OpenAI CLIP (weaker multilingual support). Multilingual-CLIP distillations (older). Jina-CLIP v2 (CC-BY-NC weights).

### 2.9 Text embeddings for descriptions

The descriptions are English and the queries are PL/EN, so we need a cross-lingual model:

- `intfloat/multilingual-e5-base` (MIT, 768-d, ~280 M params) is the safe default and fast on CPU.
- Qwen3-Embedding-0.6B (Apache-2.0) is likely better quality **[verify M0]**.
- BGE-M3 (MIT, 568 M) is strong, also offers sparse output, but is heavier.

The choice comes from the M0 search benchmark, using nDCG@10 on the golden query set.

### 2.10 Face detection and recognition

| Option | Detection | Recognition | Accuracy | Licence | Role |
|---|---|---|---|---|---|
| InsightFace `buffalo_l` | SCRFD-10G-KPS | ArcFace R50 (WebFace600K), 512-d | Best of the options | Code MIT, **pretrained weights non-commercial research only** | **Recommended**, downloaded by the user with an explicit licence screen. Never in our repo or installer. |
| OpenCV Zoo | YuNet | SFace, 128-d | Noticeably lower, especially on profile and small faces | Apache-2.0 | **Permissive default** (works out of the box) |
| AuraFace (fal) | (SCRFD/YuNet) | ArcFace-style, 512-d | Reported close to ArcFace | Apache-2.0 **[verify M0]** | Candidate for the permissive default |
| EdgeFace, AdaFace | — | — | Good | Weight licence depends on the training dataset, unclear | Not used until clarified |

- Runs via **ONNX Runtime directly**, with our own alignment (5-point similarity transform to 112×112). This avoids the `insightface` pip package, which needs a C++ build on Windows.
- `FaceBackend` interface: `detect(img) -> [Face]`, `embed(aligned_crops) -> np.ndarray`, plus metadata (`model_id`, `dim`, recommended thresholds).
- Embeddings from different backends are not comparable. Switching the backend triggers a re-embed job, and people and face assignments are preserved by bounding-box matching.
- **Rejected:** dlib/face_recognition (older, lower accuracy, and a build hassle). Cloud APIs (forbidden). MediaPipe (detection only).

### 2.11 Clustering

- Initial clustering uses **HDBSCAN** (scikit-learn ≥ 1.3) on L2-normalised embeddings with cosine distance. Precomputed kNN graphs are used for >50k faces. It needs no "k", and noise points stay unassigned.
- Incremental assignment uses nearest-person-centroid and kNN voting with conservative thresholds. Ambiguous faces become "suggestions".
- Alternatives considered: Chinese Whispers or Leiden on a kNN graph (good for incremental use, and kept as a fallback); agglomerative clustering (O(n²) memory, too heavy).

### 2.12 Frontend libraries

- TanStack Virtual for 200k-item grids, with a justified layout computed from stored aspect ratios.
- TanStack Query for caching and SSE-driven invalidation.
- A typed API client generated from OpenAPI (`openapi-typescript`).
- shadcn/ui gives accessible primitives; Tailwind handles theming (light and dark).
- i18n with `i18next` (EN/PL).

## 3. Hardware tiers

| Tier | Example | Image emb | Faces | VLM | Experience |
|---|---|---|---|---|---|
| A: NVIDIA ≥ 12 GB | RTX 5070 (dev) | GPU, ~150–300 img/s | GPU | Qwen3.5-9B, ~2–4 s/img | Full |
| B: NVIDIA 6–8 GB / Apple M-series 16 GB | RTX 3060, M2 | GPU/CoreML | GPU | Qwen3.5-4B | Full, slower VLM |
| C: CPU only, 16 GB RAM | Laptop | CPU, ~5–15 img/s | CPU (~5 img/s) | 0.8B–2B, or off | Search and faces work; descriptions optional |
| D: CPU only, 8 GB RAM | Old laptop | CPU | CPU, YuNet/SFace | Off | Basic |

**Note for WSL2 development:** WSL reads files on `/mnt/c` through 9P, which is typically 5–20× slower for many small reads. Benchmark against photos in the Linux filesystem, and test the native Windows build against Windows paths.
