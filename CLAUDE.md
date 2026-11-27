# CLAUDE.md — PhotoMind

Local-first AI photo indexing and natural-language search (Polish + English) with on-device face grouping.

Status: **planning complete, no application code yet.** Start with milestone **M0 (spikes)** in `docs/DEVELOPMENT_ROADMAP.md`.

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

## Commands (to be finalised in M1)

```bash
# backend
cd backend && uv sync && uv run pytest && uv run ruff check . && uv run pyright
uv run photomind --dev            # sidecar on a fixed dev port

# frontend / desktop
pnpm install
pnpm --filter frontend dev
pnpm --filter desktop dev         # launches Electron + sidecar
pnpm test && pnpm e2e
```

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
