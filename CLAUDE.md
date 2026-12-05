# CLAUDE.md — PhotoMind

Local-first AI photo indexing and natural-language search (Polish + English) with on-device face grouping.

Status: **MVP (M1–M3) implemented; M4 in progress: VLM photo descriptions are done, hybrid search over descriptions (text embeddings + FTS + RRF) is next.** M0 spikes were skipped by decision. Roadmap: `docs/DEVELOPMENT_ROADMAP.md`.

## Non-negotiables

1. **Never modify original photos.** Open them read-only. Never write, rename, move or delete anything under a library root. All derived data goes into the data dir (`platformdirs.user_data_dir("PhotoMind")`).
2. **No network calls** except explicit, user-confirmed model downloads (and Ollama pulls). No telemetry, analytics or cloud inference. Disable library telemetry (e.g. `HF_HUB_DISABLE_TELEMETRY=1`, `DO_NOT_TRACK=1`).
3. **Faces and embeddings stay local.** No real-world identification; person names come only from the user.
4. **Never bundle or commit restricted model weights** (InsightFace `buffalo_l` is non-commercial). Models are downloaded by the user via the model manager after accepting the licence.
5. **Never commit personal photos, evaluation sets, DB files or thumbnails.** Private evaluation data lives at `$PHOTOMIND_EVAL_DIR`.
6. The local API binds to `127.0.0.1` only and requires the per-launch token.

## Architecture in one paragraph

Electron (main + sandboxed React renderer) supervises a **Python 3.12 FastAPI sidecar**. The sidecar owns **SQLite (WAL) + FTS5 + sqlite-vec** as the single source of truth and a SQLite-backed job queue. CPU worker processes handle hashing, EXIF and thumbnails. A single GPU worker process runs **ONNX Runtime** models: SigLIP2, the face backend and the text embedder. **Ollama** (or any OpenAI-compatible local server) runs the VLM (Qwen3.5 / Qwen3-VL) and the optional query-parser LLM. Search = rule/LLM query parsing → SQL filters → SigLIP KNN + description KNN + FTS5 → weighted RRF. See `docs/ARCHITECTURE.md`.

## Repository layout (target)

```
backend/photomind/   api/ core/ db/(migrations/) scanner/ media/ pipeline/stages/ jobs/ models/(interfaces.py, backends/) faces/ search/
backend/tests/
frontend/            React 19 + TS + Vite + Tailwind + shadcn/ui + TanStack
desktop/             Electron main + preload (TS), electron-builder config
tools/               spikes/, eval/, synth/  (dev-only scripts)
docs/                planning + spikes/ + eval/
```

## Commands

Tools: `uv` and `pnpm` live in `~/.local/bin` (add it to PATH). In WSL, `/tmp` is a small RAM tmpfs: set `TMPDIR=$HOME/.cache/pmtmp` for tests and benchmarks.

```bash
pnpm install && (cd backend && uv sync)
pnpm dev                 # build frontend, launch Electron + Python sidecar
pnpm dev:backend         # sidecar only: http://127.0.0.1:8765, no token (--dev)
pnpm dev:web             # Vite dev server against dev:backend (http://localhost:5173)
pnpm gen:api             # regenerate frontend/src/api/schema.d.ts from FastAPI OpenAPI
pnpm lint && pnpm typecheck && pnpm test
pnpm e2e                 # Playwright Electron tests (needs a display; WSLg works)
```

Descriptions need Ollama installed (dev install without sudo: `~/.local/ollama`). **The sidecar starts it automatically** (`models/ollama_process.py`). If a server already answers on the configured loopback URL, it is used as is and never stopped. Otherwise the binary is found via the Settings path, then `PHOTOMIND_OLLAMA_BIN`, then `PATH`, then standard per-OS install locations, and started as `ollama serve` on 127.0.0.1 with `OLLAMA_NO_CLOUD=1`. It is restarted with back-off if it dies and stopped when PhotoMind exits or descriptions are turned off. Model: `qwen3.5:9b`, pulled from Settings or with `ollama pull`. The app only accepts loopback Ollama URLs. E2E tests that are not about descriptions turn them off first, so they don't load the VLM.

`PHOTOMIND_DATA_DIR` overrides the data dir. The People e2e runs only with `PHOTOMIND_E2E_FACES_DIR=<local folder with faces>`; personal photos are never committed. `PHOTOMIND_MODELS_DIR` lets dev and test data dirs share one model download (the search e2e uses `~/.cache/photomind-dev/models` and is skipped if the model is absent).

## Implementation notes (deviations from the docs, deliberate)

- `ingest` is one CPU stage: read the file once, then hash + EXIF + thumbnails (it records `metadata` and `thumbs` in `stage_status`). Slow disks (WSL `/mnt/c`, network shares) make a second read expensive.
- Worker processes never touch SQLite; they return plain dicts, and the scheduler thread is the single writer of pipeline results.
- Thumbnails are served over the sidecar's HTTP API (`/api/thumbs/<hash>/<size>?token=`), not a custom `photomind://` protocol, so the same UI runs in a browser for development.
- The UI uses plain Tailwind components and state-based navigation. shadcn/ui and TanStack Router can come later if needed.
- Vectors live as fp16 BLOBs in `image_embeddings`; search uses an in-memory fp32 matrix (`search/vector_index.py`), not sqlite-vec. At 200k photos a full scan is about 20 ms, while NumPy fp16 matmul is about 20x slower. sqlite-vec is still loaded and can be revisited if libraries exceed ~1M photos.
- SigLIP 2 ONNX comes from `onnx-community/siglip2-base-patch16-256-ONNX`, pinned to a revision with SHA-256s. It uses the fp32 vision tower on the GPU and the fp16 text tower on the CPU. The int8 text tower hurt Polish queries; see `docs/eval/history.md`.
- Face grouping (`faces/clustering.py`): new faces attach to existing people by mean top-3 exemplar similarity with a margin; ambiguous ones become suggestions. Unmatched faces form new people with **average-linkage agglomerative** clustering (cosine, per-backend threshold). HDBSCAN over-split badly on real photos (12 groups for 2 people). Agglomerative is O(n²) in memory, so a pass is capped at 15k faces; revisit (kNN graph + Leiden) for very large backlogs.
- Faces use the 1024 preview (no second detection pass on originals yet). `photo_people` is a SQL view, not a trigger-maintained table.
- A GPU thread (`Scheduler._gpu_loop`) alternates `embed_image` and `faces` batches, and runs grouping once the backlog drains.
- Descriptions (`pipeline/stages/describe.py`): the VLM returns a structured **English** `DescriptionV1`. It uses a strict JSON schema with all fields required (otherwise only the caption gets filled) and puts `caption` last (otherwise it is written before the details and comes out terse). The readable caption and tags are translated into the settings language by a text-only `localize` stage, so switching language never re-analyses images. The VLM thread runs translations first; the photo being viewed jumps the queue; otherwise newest photos come first.
- `openapi-typescript` runs with an isolated TypeScript 5 (`pnpm dlx`), because the repo uses TypeScript 7 (native), which has no JS compiler API.

## Conventions

**Python**
- Python 3.12 pinned by `uv` (don't use the system 3.14). Use ruff (lint + format) and pyright in strict mode for `photomind/`.
- Pydantic v2 models at every API boundary and for every JSON column (VLM descriptions, settings, QueryPlan).
- No ORM. Use thin repository functions with parameterised SQL in `db/`. Schema changes go **only** through new numbered files in `db/migrations/`, never by editing old migrations.
- Timestamps are epoch milliseconds in UTC. Capture time stores the local offset separately.
- Each pipeline stage is a module in `pipeline/stages/` with `NAME`, `VERSION`, `DEPENDS_ON`, `RESOURCE` (`cpu|gpu|vlm`) and a pure `process(batch) -> results`. Writing results + `stage_status` + job completion happens in **one transaction**.
- Every model output stores `model_id` (and `prompt_version` for prompts). Bump `VERSION` when the semantics of an output change.
- Models are added by implementing an interface in `models/interfaces.py` and adding a manifest entry (URL, SHA-256, SPDX licence, `requires_acceptance`).
- Never load full originals in list or search paths. Use the 256/1024 derivatives.
- Per-item failures are recorded, never raised out of worker loops.

**TypeScript / UI**
- `strict: true`. The API client is generated from OpenAPI (`openapi-typescript`); don't hand-write API types.
- Server state uses TanStack Query, invalidated by SSE events. Big lists use TanStack Virtual.
- Electron: `contextIsolation: true`, `sandbox: true`, `nodeIntegration: false`, strict CSP, a minimal typed preload.
- UI strings go through i18n (EN + PL). Components must be keyboard-accessible.

**General**
- Prefer simple, proven solutions. Don't add services (Redis, Postgres, Docker) without an ADR in `docs/ARCHITECTURE.md` §7.
- Before changing ranking, model or threshold defaults, run `tools/eval/` and put the metrics in the PR.
- Keep docs in sync: update the relevant `docs/*.md` when a decision changes.
- Commit messages follow Conventional Commits (`feat(search): …`).

## Testing rules

- New logic needs unit tests. A stage, schema or API change needs an integration test against `tests/fixtures/library` with **mock models** (CI has no GPU and no downloads).
- Query parser changes need table-test rows in both EN and PL.
- Face clustering changes must keep the property tests green (user assignments never move; cannot-link respected).
- Performance-sensitive changes need the relevant benchmark from `docs/TESTING_STRATEGY.md` §5.

## Key decisions (from planning, 2026-11-27)

- Open-source, free; cross-platform (Win/macOS/Linux); Electron UI; Polish + English queries.
- Default models are to be confirmed in M0: SigLIP2 B/16 (image), multilingual-e5-base (text), YuNet+SFace (permissive faces) with InsightFace buffalo_l as an optional user download, and Qwen3.5-4B/9B via Ollama (VLM).
- MVP = M1 library/scan + M2 SigLIP search + M3 faces/people.

## Docs index

`docs/PROJECT_OVERVIEW.md` · `REQUIREMENTS.md` · `TECH_STACK.md` · `ARCHITECTURE.md` · `DATABASE_SCHEMA.md` · `AI_PIPELINE.md` · `SEARCH_ENGINE.md` · `DEVELOPMENT_ROADMAP.md` · `TESTING_STRATEGY.md` · `TECHNICAL_RISKS.md`
