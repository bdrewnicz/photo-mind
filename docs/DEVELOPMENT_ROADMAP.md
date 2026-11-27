# Development Roadmap

**MVP = M1 + M2 + M3.** Each milestone ends in a usable, tested build. Durations assume one developer working with Claude Code and are indicative only.

```mermaid
gantt
  dateFormat X
  axisFormat %s
  section Foundation
  M0 Spikes            :m0, 0, 1
  M1 Library & scanning :m1, after m0, 3
  section MVP AI
  M2 Semantic search v1 :m2, after m1, 2
  M3 Faces & people     :m3, after m2, 3
  section Post-MVP
  M4 Descriptions & hybrid :m4, after m3, 2
  M5 Query understanding   :m5, after m4, 2
  M6 Dashboard/settings/models :m6, after m5, 2
  M7 Hardening & release   :m7, after m6, 2
```
(units = weeks)

---

## M0 — Technical spikes (≈1 week)

**Goal:** replace the assumptions in TECH_STACK and AI_PIPELINE with measurements before any architecture is locked in.

| Spike | Output |
|---|---|
| S1 VLM | Qwen3.5-4B vs 9B vs Qwen3-VL-8B-Instruct on 200 personal photos: s/img, VRAM, JSON validity %, hallucination spot-check. Confirm the Ollama tags. |
| S2 SigLIP2 | Export B/16 and So400m to ONNX (FP16). Image/s on GPU and CPU. Retrieval on 30 PL + 30 EN queries. |
| S3 Text embedder | e5-base vs Qwen3-Embedding-0.6B vs BGE-M3 on the same queries (cross-lingual). |
| S4 Faces | buffalo_l vs YuNet+SFace vs AuraFace on a labelled personal set (~1–2k faces, ~20 people): verification ROC, clustering BCubed F1. Confirm each licence from the primary source. |
| S5 Vector store | sqlite-vec int8/float KNN latency at 200k synthetic vectors, with and without candidate filters. Compare with usearch. |
| S6 Shell | Electron + Python sidecar hello-world packaged on Windows and Linux (and macOS if hardware is available): start, health, kill, installer size. |
| S7 I/O | Scan rate in WSL on `/mnt/c` vs the Linux FS vs native Windows. Decode speed for JPEG draft, HEIC and RAW previews. |

**DoD:** results recorded in `docs/spikes/M0_RESULTS.md`; TECH_STACK updated (defaults locked in, `[verify M0]` markers resolved); go/no-go on sqlite-vec.
**Tests:** spike scripts committed under `tools/spikes/` (not part of the app).

---

## M1 — Foundation: library, scanning, thumbnails (≈3 weeks)

**Goals:** a stable skeleton. A user can add folders, index them incrementally and browse a fast grid.

**Features:** FR-SCAN-01…08, 10; FR-META-01…05; FR-THUMB-01…03; FR-UI-02 (basic); FR-PRIV-04, 05.

**Technical tasks:**
- Monorepo: `backend/` (uv, ruff, pyright, pytest), `frontend/` (Vite, React, TS strict, Tailwind, shadcn), `desktop/` (Electron main/preload, electron-builder). pnpm workspace. CI (GitHub Actions) with lint and tests on 3 OSes.
- Sidecar lifecycle (port, token, health, restart, shutdown) and the `photomind://` thumbnail protocol.
- DB layer: connection pragmas, migration runner, the schema from DATABASE_SCHEMA §2.1, 2.2 and 2.7.
- Job queue + scheduler + CPU worker pool, with pause, resume, cancel and lease recovery.
- Scanner: walk, diff, quick fingerprint, BLAKE3, move/duplicate/missing handling.
- Media: decoders (JPEG, PNG, WEBP, HEIC, TIFF, BMP), EXIF extraction, date fallbacks, orientation, offline geocoding, WebP thumbnails.
- API: roots, scan, photos (keyset paging), photo detail, stats, SSE events.
- UI: app shell and navigation, Settings → Folders, Library (virtualised justified grid, sort by date, details panel with metadata), and a progress indicator.

**Dependencies:** M0.
**DoD:**
- A 50k-photo library is indexed with no crash.
- A rescan with no changes finishes in < 30 s.
- Killing the app mid-scan and restarting resumes without duplicates.
- A moved folder keeps its photo IDs.
- Grid scrolls at 60 fps.
- No writes under the photo roots, verified by a test with a read-only filesystem fixture.

**Tests:** unit tests for hashing, diff logic, date fallbacks and EXIF edge cases; integration tests for scanning the fixture library (new, modify, move, delete, duplicates, corrupt files); crash-recovery tests (kill the worker mid-batch); a performance smoke test on a 5k synthetic set; Playwright E2E for add folder → see grid.

---

## M2 — Semantic search v1 (≈2 weeks)

**Goals:** natural-language search that works as soon as embeddings exist.

**Features:** FR-AI-01, FR-AI-04; FR-SEARCH-01, 04, 07; basic filters (date range, folder) in the UI.

**Technical tasks:**
- `models/interfaces.py`, plus a ModelManager with manifest, download, SHA-256 verification and licence acceptance (basic version).
- GPU worker process with ONNX Runtime EP selection (CUDA → DirectML → CoreML → CPU).
- SigLIP2 image-embedding stage, `vec_image` table, `VectorIndex` abstraction.
- Search service v1: query text encode, filtered KNN, relevance floor, keyset paging of results.
- Search UI: input box, filter chips (date and folder), result grid, a similarity indicator.
- "Similar photos" button on photo details.

**Dependencies:** M1.
**DoD:**
- PL and EN queries return relevant results on the golden set (nDCG@10 baseline recorded).
- p95 search latency < 300 ms at 200k synthetic vectors.
- Works on CPU-only.

**Tests:** golden-set evaluation script (offline); latency benchmark; EP fallback test (CUDA unavailable → CPU); API contract tests.

---

## M3 — Faces and people (≈3 weeks) → **MVP complete**

**Goals:** automatic face grouping with user-managed identities.

**Features:** FR-FACE-01…05, 07 (assign), 08, 09, 10, 12, 13; person filter in search (any/all); FR-UI-03.

**Technical tasks:**
- `FaceBackend` interface. Implementations: YuNet+SFace (permissive default) and InsightFace buffalo_l ONNX (user-downloaded, licence screen).
- Alignment, quality scoring, face crop thumbnails, the `faces` and `vec_face` tables.
- Clustering service: full run (kNN graph + HDBSCAN/Leiden) and incremental assignment, with constraint handling, cover selection and the `photo_people` maintenance.
- People API: list, rename, set Me, merge, hide, assign or unassign a face, mark not-a-face.
- People UI: cluster grid (largest first), person page (faces tab and photos tab), merge dialog, a face overlay on the photo viewer with click-to-assign.
- Search: person chips (typed or picked), the AND/OR toggle, "photos with N+ people" filter.
- Export/import of user-curated data (people, assignments).

**Dependencies:** M1 (thumbnails), M2 (GPU worker, ModelManager).
**DoD:**
- On the labelled evaluation set: pairwise precision ≥ 0.97 and BCubed F1 ≥ 0.85 for buffalo_l (permissive backend: results reported, with a lower bar).
- User assignments survive re-clustering and a re-index via export/import.
- Merging two people with 1k faces each takes < 1 s.

**Tests:** clustering metrics on the labelled set; constraint invariants (property-based: user-assigned faces never move); UI E2E for name, merge and filter; a performance test running full clustering on 300k synthetic embeddings.

---

## M4 — VLM descriptions and hybrid search (≈2 weeks)

**Goals:** rich attribute-level understanding and better ranking.

**Features:** FR-AI-02, 03, 05; FR-SEARCH-02 (full hybrid).

**Tasks:**
- Ollama client: detection, model pull with consent, structured output, retries and VRAM arbitration with the GPU worker.
- Description schema v1, validation, flattening, AI tags.
- Text-embedding stage, `vec_desc`, FTS5 table and triggers.
- RRF fusion with coverage-aware weights.
- Description panel in photo details (caption + structured fields).
- Per-folder VLM toggle and "only when idle" setting.

**DoD:**
- nDCG@10 on attribute queries improves by ≥ 15 % over M2.
- ≥ 98 % JSON-valid descriptions.
- The VLM stage can be paused and resumed with no loss.

**Tests:** schema validation tests on recorded VLM outputs (fixtures, so no live model in CI); fusion unit tests; search evaluation regression.

---

## M5 — Query understanding and advanced people management (≈2 weeks)

**Features:** FR-SEARCH-03 (parsed), 05, 06; FR-FACE-06, 07 (full), 11.

**Tasks:**
- Rule parser (EN/PL dates, seasons, holidays, counts, names with Polish declension, negations), the optional LLM parser, merge logic and editable chips.
- Explanations in the UI.
- Split clusters, move faces between people, suggestions queue ("Is this Anna?"), aliases.
- Search history.

**DoD:**
- The parser passes ≥ 95 % of the PL/EN parser test table (≥ 150 cases).
- The search works with the LLM unavailable.
- Suggestion acceptance updates the person in < 200 ms.

**Tests:** table-driven parser tests; LLM parser contract tests with recorded responses; E2E for split and move.

---

## M6 — Dashboard, settings and model manager (≈2 weeks)

**Features:** FR-UI-01 (full), FR-UI-05 (full), FR-PRIV-01…04, FR-SCAN-09 (watching), FR-UI-06 (PL/EN UI).

**Tasks:**
- Dashboard (stats, per-stage progress, recent activity, errors).
- Model manager UI (download, import, switch with reprocessing estimate).
- Device settings, processing limits and battery/idle policies.
- Storage view and delete index.
- Filesystem watcher.
- First-run wizard with hardware auto-detect.
- i18n.

**DoD:** a non-technical tester completes first-run → search → name a person without help; the app works fully offline after setup (verified with the network disabled).

---

## M7 — Hardening and release (≈2 weeks)

**Tasks:**
- 200k-photo soak test (24 h).
- Memory and leak profiling; DB `VACUUM`/`ANALYZE` maintenance.
- Installers for Windows (NSIS), macOS (dmg, notarisation if feasible) and Linux (AppImage/deb).
- Auto-update (opt-in).
- Accessibility pass (WCAG 2.2 AA).
- Crash-report export (local).
- User docs; licence notices (THIRD_PARTY_LICENSES).

**DoD:** all NFRs met on the reference hardware tiers A and C; installers verified on a clean VM per OS; no network traffic in normal operation (packet capture test).

---

## Later (backlog)

Near-duplicate and burst grouping (pHash); RAW+JPEG stacks; map view; events and trips (time/GPS clustering); smart albums and saved searches; person-crop attribute embeddings; video keyframes; XMP write-back (opt-in); mobile companion (read-only); Tauri re-evaluation; ANN index for >1M photos.
