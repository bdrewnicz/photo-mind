# Architecture

## 1. Process model

```mermaid
flowchart TB
  subgraph Electron
    M[Main process<br/>window, menus, dialogs,<br/>sidecar supervisor,<br/>photomind:// protocol]
    R[Renderer<br/>React app]
    P[Preload bridge<br/>typed, minimal]
    R <--> P <--> M
  end
  subgraph Sidecar["Python sidecar (one process + worker pool)"]
    API[FastAPI app<br/>REST + SSE]
    SCH[Scheduler<br/>job queue, pause/resume]
    CPU[CPU worker pool<br/>processes]
    GPU[GPU worker<br/>single process, model cache]
    SRCH[Search service<br/>query parser, retrieval, fusion]
    API --> SCH
    API --> SRCH
    SCH --> CPU
    SCH --> GPU
  end
  OLL[Ollama / OpenAI-compatible<br/>local server]
  DB[(photomind.db)]
  TH[(thumbs/)]
  MD[(models/)]
  ORIG[(Original photos — read-only)]

  M -- spawn, health, kill --> API
  R -- HTTP JSON / SSE, token --> API
  M -- serves files --> TH
  CPU --> ORIG
  CPU --> TH
  CPU --> DB
  GPU --> TH
  GPU --> MD
  GPU --> DB
  SCH -- HTTP --> OLL
  SRCH --> DB
  SRCH --> GPU
```

### Components

| Component | Responsibilities |
|---|---|
| **Electron main** | Starts and stops the sidecar (random port, random token via env); restarts it on crash; native dialogs; serves thumbnails via `photomind://thumb/<hash>/<size>` straight from disk (no HTTP overhead); app lifecycle; auto-update (opt-in). |
| **Renderer** | All UI. Talks only to the sidecar API (base URL and token obtained from the preload bridge). |
| **API layer** | Pydantic schemas; routes for library, photos, people, faces, search, jobs, settings, models; an SSE stream `/api/events` for progress and change notifications. |
| **Scanner** | Walks roots, diffs against `files`, creates `photos` and files, and enqueues stage jobs. |
| **Scheduler** | Owns the job queue: priorities, leases, pause, resume and cancel per stage, concurrency limits, idle/battery policy. |
| **CPU workers** | `ProcessPoolExecutor` (N = cores − 1). Hashing, decode, EXIF, thumbnails, geocoding. |
| **GPU worker** | A single long-lived process so models aren't duplicated in VRAM. Batches SigLIP and face inference and text embedding. Its **ModelManager** loads and unloads models under a VRAM budget (LRU). It also serves query-time text encoding for search through an IPC queue. |
| **VLM client** | Async HTTP to Ollama with structured output. Concurrency 1–2. Uses `keep_alive` and unloads when idle or when VRAM is needed. |
| **Search service** | Query parsing → SQL filters → vector and FTS retrieval → fusion → explanations. |
| **Clustering service** | Runs on a schedule or on demand. Incremental assignment plus periodic full re-clustering that respects user constraints. |

> **GPU arbitration:** ONNX models (≈1–2 GB) and the Ollama VLM (4–7 GB) share VRAM. The scheduler runs the VLM stage only when the embedding and face backlogs are drained, or interleaves by time slices. Ollama is told to unload (`keep_alive: 0`) before large ONNX batches if the budget requires it.

## 2. Backend module layout

```
backend/
  pyproject.toml
  photomind/
    main.py            # uvicorn entry, settings, lifecycle
    api/               # routers: library, photos, people, faces, search, jobs, models, settings, events
    core/              # config, paths (platformdirs), logging, errors, ids
    db/                # connection (WAL, pragmas), migrations/*.sql, repositories
    scanner/           # walker, diff, fingerprint, hashing
    media/             # decode (Pillow/HEIF/RAW), exif, thumbnails, geocode
    pipeline/
      stages/          # one module per stage: metadata, thumbs, embed_image, faces, describe, embed_text, index_fts
      registry.py      # stage DAG, versions
    jobs/              # queue, scheduler, workers, gpu_worker, control
    models/
      interfaces.py    # ImageEmbedder, TextEmbedder, FaceBackend, Describer, QueryParser
      backends/        # siglip_onnx, e5_onnx, insightface_onnx, opencv_yunet_sface, ollama_vlm, ...
      manager.py       # download, verify sha256, licence acceptance, VRAM LRU
    faces/             # alignment, quality, clustering, suggestions
    search/            # parser (rules + llm), planner, retrievers, fusion, explain
  tests/
desktop/               # Electron main + preload (TypeScript)
frontend/              # React app (Vite)
docs/
```

## 3. Data directory (separate from originals)

Resolved via `platformdirs.user_data_dir("PhotoMind")`, and the user can override it in Settings:

```
PhotoMind/
  photomind.db (+ -wal, -shm)
  thumbs/ab/cd/<content_hash>_256.webp
  thumbs/ab/cd/<content_hash>_1024.webp
  faces/ab/cd/<face_id>.webp        # 160px face crops for People UI
  models/<model_id>/... + manifest.json (sha256, licence, source, accepted_at)
  logs/
  exports/                          # user-curated data exports (people, tags)
```

"Delete index" removes everything except (optionally) `models/`. Originals are never inside this tree.

## 4. End-to-end data flow

```mermaid
sequenceDiagram
  participant S as Scanner
  participant Q as Job queue
  participant C as CPU worker
  participant G as GPU worker
  participant V as Ollama VLM
  participant D as SQLite
  S->>D: diff paths (size, mtime, quick_fp)
  S->>Q: enqueue hash jobs (new/changed)
  C->>D: content_hash → photo (dedupe / move detect)
  C->>D: EXIF, taken_at, GPS → place
  C->>D: thumbnails 256/1024 written, rows updated
  Q->>G: batch: embed_image(1024px)
  G->>D: vec_image
  Q->>G: batch: faces(1024px or original crop for small faces)
  G->>D: faces + vec_face
  Q->>V: describe(768px) → JSON
  V->>D: descriptions
  Q->>G: embed_text(description)
  G->>D: vec_desc + FTS row
  Q->>C: clustering (incremental)
  C->>D: person_faces
```

Each stage is idempotent and keyed by `(photo_id, stage, stage_version)` in `stage_status`. Details are in [AI_PIPELINE.md](AI_PIPELINE.md).

## 5. API surface (sketch)

| Area | Endpoints |
|---|---|
| Health | `GET /api/health`, `GET /api/system` (devices, VRAM, Ollama status) |
| Library | `GET/POST/DELETE /api/roots`, `POST /api/scan`, `GET /api/stats` |
| Photos | `GET /api/photos?cursor&sort&filters`, `GET /api/photos/{id}`, `GET /api/photos/{id}/original` (streamed), `GET /api/photos/{id}/similar` |
| Faces/People | `GET /api/people`, `PATCH /api/people/{id}` (name, cover, hidden, is_me), `POST /api/people/merge`, `POST /api/people/{id}/split`, `POST /api/faces/{id}/assign`, `POST /api/faces/{id}/unassign`, `POST /api/faces/{id}/ignore`, `GET /api/people/{id}/suggestions` |
| Search | `POST /api/search` → `{plan, results[cursor], explanations}`, `GET /api/search/history`, `DELETE /api/search/history` |
| Jobs | `GET /api/jobs/summary`, `POST /api/jobs/{stage}/pause|resume|cancel|retry-failed` |
| Models | `GET /api/models`, `POST /api/models/{id}/download` (with `accept_license`), `POST /api/models/import`, `PUT /api/models/active` |
| Settings | `GET/PUT /api/settings`, `POST /api/index/delete` |
| Events | `GET /api/events` (SSE: `job.progress`, `photo.updated`, `people.changed`, `scan.finished`) |

Pagination is cursor-based (keyset on `(taken_at, id)`), never `OFFSET`, which keeps scrolling smooth at 200k photos.

## 6. Cross-cutting concerns

- **Security:** bind to 127.0.0.1; require a token (`Authorization: Bearer`) on every request, including SSE via query param; CORS limited to the app origin; path-traversal guards on the `original` endpoint (the path must belong to a registered root and an indexed file).
- **Configuration:** a `settings` table plus environment overrides for development.
- **Logging:** structured JSON logs with rotation, and no image data or embeddings. A "copy diagnostics" button exports system info and recent errors, which the user reviews before sharing.
- **Errors:** per-item errors are recorded in `jobs.error` and never crash a worker loop. Worker processes are supervised and restarted.
- **Concurrency:** one writer connection per process with short transactions, WAL mode, `busy_timeout = 5000`. Batch writes happen in transactions of 100–500 rows.
- **Extensibility:** new stages register with `(name, version, depends_on, resource: cpu|gpu|vlm)`. New models implement an interface in `models/interfaces.py` and add a manifest entry.

## 7. Key architectural decisions (ADR summary)

| # | Decision | Reason |
|---|---|---|
| ADR-1 | Electron + Python sidecar over HTTP | Owner choice. Python ML ecosystem; simple debuggable transport. |
| ADR-2 | SQLite as the single source of truth (metadata + FTS + vectors) | One file, ACID, easy deletion and backup. Vectors live behind an interface. |
| ADR-3 | Content hash as photo identity; paths are separate | Move/rename detection, dedupe, stable face links. |
| ADR-4 | Preview derivative (1024 px) feeds all AI stages | Decode the original once; a bounded memory footprint. |
| ADR-5 | One GPU worker process + Ollama for the VLM | Avoids VRAM duplication; Ollama solves multi-vendor GPU support. |
| ADR-6 | Face backend pluggable; restricted weights user-downloaded | Open-source licensing compliance. |
| ADR-7 | The LLM is used only for query parsing and descriptions, never for scanning at query time | Latency and scalability. |
| ADR-8 | Every derived row is tagged with `model_id` / `stage_version` | Safe model upgrades and selective reprocessing. |
