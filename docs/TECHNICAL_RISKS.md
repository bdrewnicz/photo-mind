# Technical Risks and Trade-offs

Rating: **Likelihood** (L/M/H) × **Impact** (L/M/H). Sorted by severity.

| # | Risk | L | I | Mitigation | Owner milestone |
|---|---|---|---|---|---|
| R1 | **VLM throughput too low for large libraries** (200k × 1–4 s ≈ 3–9 days) | H | H | Search works without the VLM (SigLIP2 + faces + metadata). The VLM is background work at the lowest priority, with recent/favourite photos first. Default 4B model; per-folder toggle; skip near-duplicates; "only when idle"; resumable. Show an honest ETA. | M0, M4 |
| R2 | **Face recognition licensing**: the best accurate weights (InsightFace) are non-commercial | H | H | Pluggable `FaceBackend`; never bundle restricted weights; the user downloads them after an explicit licence screen; a permissive default (YuNet+SFace, evaluate AuraFace); embeddings tagged by model, with re-embed on switch. Keep app code permissive. Get a legal review before any commercial fork. | M0, M3 |
| R3 | **False face merges** (two people in one cluster) erode trust | M | H | Precision-first thresholds; quality gate; multi-medoid persons (ageing); suggestions instead of auto-assign in the ambiguous band; cannot-link constraints; easy split/undo; evaluation harness tracking false merges. | M3, M5 |
| R4 | **GPU/runtime portability** (CUDA versions, the Blackwell RTX 50xx needing recent CUDA, DirectML quirks, CoreML op coverage) | M | H | ONNX Runtime with EP fallback chain and a CPU fallback always available. Ollama abstracts the VLM GPU. A startup self-test runs a tiny inference per EP and picks the first that works. Pin the onnxruntime-gpu version tested on RTX 50xx. | M0, M2 |
| R5 | **VRAM contention** between ONNX models and the Ollama VLM on 8 GB cards | M | M | A single GPU worker with an LRU ModelManager and a VRAM budget. Phase alternation (ONNX backlog first, then VLM). Ollama `keep_alive: 0` when yielding. Small quantised models. | M2, M4 |
| R6 | **Python sidecar packaging** across 3 OSes (size 1–2 GB with CUDA, antivirus false positives, code signing, macOS notarisation) | H | M | Packaging is proven in the M0 spike. python-build-standalone + a uv-locked env. Separate CPU and NVIDIA builds, or an on-demand CUDA runtime. Sign Windows and macOS binaries if certificates are available. Keep PyInstaller as a fallback. | M0, M7 |
| R7 | **Search quality for attribute and binding queries** ("I am wearing a blue shirt", "everyone smiling") | M | M | Descriptions + fusion; optional rerank over structured JSON; person-crop embeddings later. Set user expectations with explanations. Measure with the golden set. | M4, M5, L |
| R8 | **Polish language handling** (declension of names, PL holidays and dates, FTS on EN descriptions) | M | M | Multilingual SigLIP2 and e5 (cross-lingual vectors); alias and stem matching for names; a PL rule table; an optional LLM parser producing EN text for FTS; paraphrase-pair evaluation. | M5 |
| R9 | **Large-library memory and latency** (200k+ photos, 300k faces) | M | M | Keyset paging; int8 vectors; thumbnails only; blocked kNN for clustering; a `VectorIndex` abstraction with usearch as a fallback; benchmarks in CI. | M1–M3, M7 |
| R10 | **File I/O on WSL `/mnt/*`, network drives and USB disks** (slow, disconnects) | H (dev) | M | Native Windows build for real use; quick fingerprint to avoid rereads; missing-root detection (no mass "deleted" marking when a drive is unplugged: a root is offline if its path doesn't exist); retry policy. | M1 |
| R11 | **HEIC / RAW / exotic format decoding** gaps | M | L | pillow-heif + rawpy embedded previews; per-file errors never stop the pipeline; a "can't decode" list in the UI; optional ExifTool for metadata. | M1 |
| R12 | **sqlite-vec maturity** (pre-1.0; ANN still alpha) | M | M | Use only exact KNN (stable). Abstraction layer; pin the version; usearch fallback; SQLite `vec1` tracked. Vectors can be regenerated from the source anyway. | M0, M2 |
| R13 | **Model drift / upgrades** invalidate embeddings | M | M | One vector table per model; side-by-side backfill then switch; `stage_version`; opt-in reprocessing with an estimate. | M2+ |
| R14 | **SQLite write contention** between many workers | L | M | WAL; batched transactions; one writer per process; short transactions; `busy_timeout`; a dedicated writer thread if needed. | M1 |
| R15 | **Crash or power loss** mid-processing | M | L | Transactional stage commits; atomic file writes; lease recovery; integrity check on startup (`PRAGMA quick_check`). | M1 |
| R16 | **Privacy regressions** (accidental network calls, logs leaking data) | L | H | No-network CI test; dependency review (no telemetry libraries; disable Hugging Face and other telemetry env flags); log scanning tests; a clear model-download consent flow. | all |
| R17 | **Sensitive inferences by the VLM** (age, ethnicity, identity guesses) | M | M | Prompt and schema forbid them; the schema has no such fields; automated output checks; only "apparent age group" (child/adult/senior) for search usefulness. | M4 |
| R18 | **Dev environment limits** (WSL has 10 GB RAM and 4 cores; Python 3.14 is the system default) | H | L | `uv` pins Python 3.12/3.13; raise WSL memory/cores in `.wslconfig`; keep large libraries on the Linux FS for development. | M0 |
| R19 | **Thumbnail cache size** (~20 GB at 200k with 1024 previews) | M | L | Configurable preview size or generate-on-demand; cache location setting; show an estimate up front; previews used only for AI can be deleted after processing (setting). | M1, M6 |
| R21 | **Face grouping memory at scale**: average-linkage agglomerative clustering is O(n²) for unassigned faces | M | M | Each pass is capped at 15k faces (largest first; later passes pick up the rest), and incremental assignment handles most new faces without clustering. Replace with kNN graph + Leiden if backlogs exceed ~50k faces. | M3+ |
| R20 | **Electron security** (renderer compromise → filesystem) | L | H | contextIsolation, sandbox, no nodeIntegration, strict CSP, a minimal typed preload API, a token-protected local API. | M1 |

## Key trade-offs made

| Decision | Gain | Cost |
|---|---|---|
| Electron over Tauri | Ecosystem, team familiarity, Playwright | Larger install and RAM |
| Python sidecar over all-in-JS | Best ML tooling | Packaging complexity (R6) |
| SQLite + sqlite-vec over a dedicated vector DB | One file, no services, simple delete | Brute-force KNN; pre-1.0 extension (R12) |
| Ollama over embedded llama.cpp | Multi-vendor GPU, model management, easy model swaps | Separate install for the user; the app depends on an external process |
| Previews feed AI instead of originals | Speed, bounded memory | Small faces may be missed (mitigated by a tiled second pass) |
| Precision-first face clustering | Fewer embarrassing merges | More clusters to merge manually |
| VLM optional and last | Fast time to value | Attribute search is weaker until descriptions finish |
| Content hash as identity | Robust moves and dupes | Must read full files once; edited photos become new photos |
