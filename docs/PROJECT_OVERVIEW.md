# PhotoMind — Project Overview

> Local-first AI photo intelligence: index, understand and search your own photo library in natural language (Polish or English), with on-device face grouping. Nothing leaves your machine.

Status: **planning phase** (no application code yet). Last updated: 2026-11-27.

## 1. Vision

Users accumulate tens or hundreds of thousands of photos in folders with meaningless filenames. PhotoMind scans those folders read-only. It builds a private index containing metadata, thumbnails, visual embeddings, AI-generated descriptions and face clusters. It lets the user find photos by describing them:

- "Find photos of me at the beach."
- "Zdjęcia Johna i Sarah razem."
- "A red sports car photographed at night."
- "Photos from Christmas where everyone is smiling."

## 2. Guiding principles

| Principle | Consequence |
|---|---|
| **Privacy / local-first** | All inference runs on the user's machine. No cloud APIs, telemetry or uploads. The only network access is an explicit, user-initiated model download. |
| **Originals are sacred** | Photo files are opened read-only and are never written, moved or renamed. All derived data lives in a separate data directory that can be deleted in one action. |
| **Useful early, better over time** | Cheap stages (metadata, thumbnails, image embeddings) finish fast, so search works within minutes. Expensive VLM descriptions keep improving results in the background. |
| **Modular models** | Every model sits behind an interface (`ImageEmbedder`, `FaceBackend`, `Describer`, `TextEmbedder`, `QueryParser`). Every stored output is tagged with `model_id` and `prompt_version`. |
| **User owns identities** | Faces are grouped by similarity only. Names are assigned by the user. The app never attempts real-world identification. |
| **Approachable** | Non-technical users get sensible defaults, plain-language settings and a hardware auto-detect. |

## 3. Decisions taken with the project owner

| Topic | Decision |
|---|---|
| Distribution | **Open-source, free.** Restricted model weights are never bundled. The user downloads them on first run after seeing the licence. |
| Platforms | **Cross-platform:** Windows, Linux and macOS are first-class. |
| UI shell | **Electron** + React/TypeScript, with a Python backend sidecar. |
| Languages | **Polish + English** queries. Descriptions are generated in English and searched with multilingual models. |
| Dev hardware | RTX 5070 12 GB (WSL2 dev environment). The target is "any machine", with CPU fallback. |

## 4. High-level architecture (summary)

```mermaid
flowchart LR
  UI[Electron renderer<br/>React + TS] -- HTTP/JSON + SSE --> API[Python sidecar<br/>FastAPI]
  API --> DB[(SQLite<br/>WAL + FTS5 + sqlite-vec)]
  API --> Q[Job queue<br/>in SQLite]
  Q --> CPU[CPU workers<br/>hash, EXIF, thumbnails]
  Q --> GPU[GPU worker<br/>SigLIP2, faces, text emb]
  Q --> VLM[Ollama<br/>Qwen3.5 / Qwen3-VL]
  CPU --> FS[(Data dir<br/>thumbs, models, db)]
  PH[(Original photos<br/>read-only)] --> CPU
```

See [ARCHITECTURE.md](ARCHITECTURE.md) for details.

## 5. MVP scope

The MVP is milestones **M1–M3** in [DEVELOPMENT_ROADMAP.md](DEVELOPMENT_ROADMAP.md):

1. Add folders and run an incremental scan. Pause, resume and cancel scans. Track moves and deletions.
2. EXIF and GPS extraction, thumbnails, and a library grid with a details panel.
3. Natural-language search over SigLIP2 image embeddings (PL/EN), with date and folder filters.
4. Face detection, embedding and clustering. A People screen where the user can name, merge and ignore clusters. Filter search by person.

Post-MVP: VLM descriptions and hybrid search, LLM query understanding, split and move faces, dashboard, model manager, installers.

## 6. Out of scope (for now)

- Cloud sync, multi-user, or a mobile app.
- Real-world identity lookup, celebrity recognition, or any external face database.
- Editing originals, writing XMP sidecars, or writing tags back to files. Write-back may become an opt-in feature later.
- Video indexing. This is a candidate for a later milestone.

## 7. Document index

| Doc | Purpose |
|---|---|
| [REQUIREMENTS.md](REQUIREMENTS.md) | Functional and non-functional requirements, ambiguities, assumptions |
| [TECH_STACK.md](TECH_STACK.md) | Technology choices with rationale, licences and alternatives |
| [ARCHITECTURE.md](ARCHITECTURE.md) | Components, processes, data flow, APIs |
| [DATABASE_SCHEMA.md](DATABASE_SCHEMA.md) | Tables, relationships, indexes, migrations |
| [AI_PIPELINE.md](AI_PIPELINE.md) | Processing stages, models, scheduling, throughput |
| [SEARCH_ENGINE.md](SEARCH_ENGINE.md) | Query understanding, hybrid retrieval, ranking |
| [DEVELOPMENT_ROADMAP.md](DEVELOPMENT_ROADMAP.md) | Milestones, Definition of Done, tests |
| [TESTING_STRATEGY.md](TESTING_STRATEGY.md) | Unit, integration, performance and AI quality testing |
| [TECHNICAL_RISKS.md](TECHNICAL_RISKS.md) | Risks, trade-offs, mitigations |
| [../CLAUDE.md](../CLAUDE.md) | Conventions for future Claude Code sessions |
