# PhotoMind

**Search your photo library by describing what's in it — privately, on your own computer.**

PhotoMind indexes the photos you already have on disk and lets you find them in natural language,
in **English or Polish**: *"dog on the beach"*, *"zachód słońca w górach"*, *"selfie in the car"*,
or *"photos of Anna and Tomek together"*. It groups faces into people you can name, writes a short
description of every photo, and never sends a single image, face or description to the cloud.

[![CI](https://github.com/bdrewnicz/photo-mind/actions/workflows/ci.yml/badge.svg)](https://github.com/bdrewnicz/photo-mind/actions/workflows/ci.yml)
![License: MIT](https://img.shields.io/badge/license-MIT-blue)
![Status: alpha](https://img.shields.io/badge/status-alpha-orange)

> **Status: early alpha.** The core features work end to end and are tested, but there are no
> installers yet: you run it from source (see [Getting started](#getting-started)).
> Developed on Linux/WSL2 with an NVIDIA GPU; Windows and macOS are design targets that still need
> real-hardware testing.

---

## Why

Cloud photo services offer great search, but only if you upload your whole life to them. Local
photo managers keep your data private, but you search them by folder, date or hand-written tags.

PhotoMind combines the two: modern open vision models running **locally** turn a plain folder of
photos into a library you can search like a cloud service — offline, with no account, and with
your original files never modified.

## Features

| | |
|---|---|
| **Library** | Add any folders (local, external or network drives). Incremental scanning detects new, changed, moved and deleted files. Duplicates are recognised by content. JPEG, PNG, WebP, HEIC/HEIF, AVIF, TIFF, BMP, GIF and RAW (CR2/CR3, NEF, ARW, DNG, ORF, RAF, RW2 via embedded previews). EXIF dates, camera data and offline reverse geocoding. Fast virtualised grid for large libraries. |
| **Search by description** | Multilingual image–text embeddings (SigLIP 2): type what you remember, in English or Polish. Results are split into **best matches** and other possible matches. **Find similar** from any photo. Date and folder filters. |
| **Faces & people** | Faces are detected and grouped automatically; you name the groups. Merge and split groups, correct single faces ("not this person", "not a face"), review "Is this also Anna?" suggestions, mark yourself as *me*. Your corrections are permanent: re-grouping never overrides them. Filter search by people (all together / any of them). Back up names and corrections to a file. |
| **Photo descriptions** | A local vision-language model writes a short description, tags and structured details (scene, objects, animals, activities) for each photo, shown in the language you choose in Settings. |
| **Runs in the background** | Crash-safe job queue with pause / resume / retry. Ollama is started and stopped automatically. Search works as soon as embeddings exist; slower steps (faces, descriptions) fill in over time. |

## Privacy principles

These are design constraints, enforced in code and tests — not settings:

- **Originals are read-only.** PhotoMind never writes, moves or renames anything in your photo
  folders. All derived data (index, thumbnails, face crops) lives in a separate data directory that
  you can delete at any time.
- **No cloud, no telemetry.** All AI runs on your machine. The only network access is a model
  download **you** start (with checksums verified). The description model client only accepts
  `localhost` addresses, and when PhotoMind starts Ollama itself, it does so with Ollama's cloud
  features disabled.
- **No identification.** Faces are grouped by similarity only; names come only from you. There is
  no lookup against any external face database.
- **Local API only.** The app's backend listens on `127.0.0.1` with a random per-launch token.

## How it works

```mermaid
flowchart LR
  UI["Electron + React UI"] -- "HTTP + SSE (localhost, token)" --> API["Python sidecar<br/>FastAPI"]
  API --> DB[("SQLite (WAL)<br/>index, jobs, vectors")]
  API --> Q["Job queue"]
  Q --> CPU["CPU workers<br/>hash · EXIF · thumbnails"]
  Q --> GPU["GPU thread (ONNX Runtime)<br/>SigLIP 2 · face models"]
  Q --> VLM["Ollama (local)<br/>Qwen3.5 vision model"]
  PH[("Your photos<br/>read-only")] --> CPU
```

1. **Ingest** — each file is read once: content hash (BLAKE3), EXIF, and two WebP thumbnails.
   AI stages only ever see the 1024 px preview, never the full original.
2. **Embed** — SigLIP 2 turns each photo into a vector; your text query is embedded the same way
   (multilingual, so Polish works without translation).
3. **Faces** — detection, 5-point alignment, a quality gate, embeddings, then precision-first
   grouping that treats your corrections as hard constraints.
4. **Describe** — a local vision-language model writes a structured English description; captions
   and tags are translated into your UI language by a fast text-only step.

Details: [architecture](docs/ARCHITECTURE.md) · [AI pipeline](docs/AI_PIPELINE.md) ·
[search engine](docs/SEARCH_ENGINE.md) · [database schema](docs/DATABASE_SCHEMA.md).

## Models

All models run locally. PhotoMind ships **no** model weights; each is downloaded on demand, pinned
to an exact revision and verified by SHA-256.

| Purpose | Model | Licence | Notes |
|---|---|---|---|
| Image–text search | [SigLIP 2 Base/16-256](https://huggingface.co/google/siglip2-base-patch16-256) (ONNX) | Apache-2.0 | ~0.97 GB download |
| Faces (default) | [YuNet + SFace](https://github.com/opencv/opencv_zoo) (OpenCV Zoo) | MIT / Apache-2.0 | ~39 MB |
| Faces (optional, more accurate) | [InsightFace buffalo_l](https://github.com/deepinsight/insightface) (SCRFD + ArcFace) | **Non-commercial research only** | Downloaded only after you accept its licence in the app |
| Descriptions | [Qwen3.5 9B](https://ollama.com/library/qwen3.5) via [Ollama](https://ollama.com) | Apache-2.0 | ~6.6 GB; optional |

## Getting started

### Requirements

- **Python 3.12** via [uv](https://docs.astral.sh/uv/) and **Node.js 22+** with [pnpm](https://pnpm.io)
- ~2 GB of disk for models (+ ~7 GB for descriptions), plus ~100 KB per photo for thumbnails
- **Recommended:** an NVIDIA GPU (CUDA). Everything also runs on CPU, more slowly; the description
  model is practical only with a GPU or Apple Silicon.
- **Optional:** [Ollama](https://ollama.com) for photo descriptions. PhotoMind finds and starts it
  automatically if it is installed.

### Run from source

```bash
git clone https://github.com/bdrewnicz/photo-mind.git
cd photo-mind
pnpm install
(cd backend && uv sync)
pnpm dev          # builds the UI and opens the desktop app with its Python backend
```

Then in the app:

1. **Settings → Library folders** — add a folder of photos. Indexing starts right away.
2. **Search** — click *Download and enable search* once (the SigLIP 2 model), then describe a photo.
3. **People** — download the face model when prompted; groups appear as faces are found.
4. **Settings → Photo descriptions** — with Ollama installed, download the description model and
   pick your language.

Your index lives in the standard per-user data folder (`~/.local/share/PhotoMind` on Linux,
`%LOCALAPPDATA%\PhotoMind` on Windows, `~/Library/Application Support/PhotoMind` on macOS).
Set `PHOTOMIND_DATA_DIR` to use another location.

### Developing

```bash
pnpm dev:backend  # backend only, http://127.0.0.1:8765 (no token in --dev mode)
pnpm dev:web      # UI in a browser against dev:backend, http://localhost:5173
pnpm gen:api      # regenerate TypeScript API types from the FastAPI OpenAPI schema
pnpm lint && pnpm typecheck && pnpm test
pnpm e2e          # Playwright tests driving the real Electron app
```

Backend tests use fake models, so they need no GPU and no downloads. Some end-to-end tests use real
models or a local folder of photos with faces and are skipped when those aren't available.
Project conventions for contributors (and AI coding assistants) are in [CLAUDE.md](CLAUDE.md).

### Repository layout

```
backend/    Python sidecar: scanner, job queue, AI pipeline, search, faces, FastAPI
frontend/   React 19 + TypeScript + Tailwind UI
desktop/    Electron shell, backend supervisor, Playwright e2e tests
docs/       Requirements, architecture, roadmap, evaluation results
tools/eval/ Evaluation scripts (e.g. Polish vs English search parity)
```

## Quality and evaluation

Ranking and model choices are measured, not guessed. For example, switching the text encoder from
int8 to fp16 and replacing a fixed score cut-off with an adaptive one raised Polish↔English
top-5 agreement from **0.52 to 0.71** and stopped one-word Polish queries from returning most of the
library. Methods and numbers are recorded in [docs/eval/history.md](docs/eval/history.md); evaluation
photos never leave the developer's machine.

## Roadmap

- [x] **M1** Library: scanning, metadata, thumbnails, desktop app
- [x] **M2** Semantic search (SigLIP 2), multilingual, find similar
- [x] **M3** Faces and people: grouping, naming, corrections, person filters
- [x] **M4a** Photo descriptions via a local vision model, in English or Polish
- [ ] **M4b** Hybrid search over descriptions (text embeddings + full-text + rank fusion) —
      better at queries like *"person wearing a red jacket"*
- [ ] **M5** Query understanding: dates, seasons, holidays, people and counts parsed from the query
      (*"John and Sarah at the beach last summer"*)
- [ ] **M6** Dashboard, full Polish UI, model manager, file watching
- [ ] **M7** Installers for Windows, macOS and Linux; performance work for 200k+ photo libraries

The full plan is in [docs/DEVELOPMENT_ROADMAP.md](docs/DEVELOPMENT_ROADMAP.md); known risks and
trade-offs are in [docs/TECHNICAL_RISKS.md](docs/TECHNICAL_RISKS.md).

## Contributing

Issues and pull requests are welcome — especially:

- testing on **Windows and macOS** (GPU acceleration, Ollama auto-start, HEIC/RAW decoding),
- search relevance reports with example queries (no need to share the photos themselves),
- translations beyond English and Polish.

Please run `pnpm lint && pnpm typecheck && pnpm test` before opening a PR, and never commit personal
photos, databases or model weights.

## Acknowledgements

PhotoMind builds on excellent open work: [SigLIP 2](https://arxiv.org/abs/2502.14786) by Google,
[OpenCV Zoo](https://github.com/opencv/opencv_zoo), [InsightFace](https://github.com/deepinsight/insightface),
[Qwen](https://github.com/QwenLM), [Ollama](https://ollama.com), [ONNX Runtime](https://onnxruntime.ai),
[SQLite](https://sqlite.org), [FastAPI](https://fastapi.tiangolo.com), [Electron](https://www.electronjs.org)
and [React](https://react.dev), plus [GeoNames](https://www.geonames.org) data (CC BY 4.0) for offline
place names.

Developed with the help of [Claude Code](https://claude.com/claude-code).

## License

PhotoMind's code is released under the [MIT License](LICENSE). Downloaded models keep their own
licences (see [Models](#models)); in particular, the optional InsightFace models are for
non-commercial use only.
