# Testing Strategy

## 1. Test pyramid

| Level | Tooling | Scope | Runs in CI |
|---|---|---|---|
| Unit (backend) | pytest, hypothesis | hashing, diff, EXIF parsing, date fallbacks, query parser, fusion maths, clustering constraint logic, schema validation | ✔ every push, 3 OSes |
| Unit (frontend) | Vitest + Testing Library | components, hooks, layout maths (justified grid), API client | ✔ |
| Integration (backend) | pytest + temp data dir + real SQLite + sqlite-vec | scan → pipeline → DB on a fixture library, using **tiny or mock models** | ✔ |
| Contract | OpenAPI snapshot + generated TS types diff | API stability between backend and frontend | ✔ |
| E2E | Playwright for Electron | critical user flows with the real sidecar and mock models | ✔ nightly (Linux + Windows) |
| Model/AI quality | offline evaluation harness (`tools/eval/`) | face clustering, search relevance, VLM output quality | manual or nightly on a GPU runner / dev machine |
| Performance | pytest-benchmark + custom scripts, synthetic data | scan rate, search latency, clustering time, memory | nightly / before release |
| Soak | 24 h run on 200k | leaks, crash recovery | before release |

## 2. Fixtures

- **`tests/fixtures/library/`** (committed, small, CC0/public-domain or self-made): ~60 files covering JPEG with and without EXIF, every orientation (1–8), HEIC, WEBP, PNG with alpha, 16-bit TIFF, BMP, 2–3 small RAW samples (from raw.pixls.us, with per-file licence checks), a corrupted JPEG, a zero-byte file, a 300 MP decompression-bomb guard sample, GPS photos, duplicates, and unicode/Polish filenames (`zdjęcie_ąę.jpg`).
- **Mock models:** deterministic embedders that hash pixels into a vector; a fake face detector that reads boxes from a sidecar JSON; a fake VLM returning recorded JSON. This gives fast, deterministic CI without GPUs or downloads.
- **Recorded VLM/LLM outputs:** `tests/fixtures/vlm/*.json`, including malformed ones, for parser and validation tests.
- **Private evaluation sets** (never committed; path set via env `PHOTOMIND_EVAL_DIR`): the owner's labelled faces and golden queries. Results are committed only as aggregate metrics.

## 3. Key unit and integration scenarios

**Scanning and identity:**
- New, modified, renamed, moved across folders, moved across roots, deleted, restored.
- Duplicate content at 3 paths → 1 photo.
- Root removed and re-added keeps IDs.
- Read-only guarantee: run the scan on a read-only bind mount or chmod'd tree and assert there are zero write syscalls (a Linux CI job uses `strace -e trace=openat` filtering for write flags), and that mtime/hash are unchanged after a full pipeline.
- Pause, resume and cancel at each stage; SIGKILL during a batch → restart → no duplicated or missing `stage_status`.

**Metadata:** timezone offsets, missing DateTimeOriginal, filename date patterns, GPS in DMS/rational formats, broken EXIF blocks.

**Faces:**
- Invariants (property-based): user-assigned faces never change person through automatic clustering; cannot-link constraints are always respected; merge preserves the face count; split creates disjoint sets.
- Re-index with export/import restores all user assignments (match via content_hash + IoU).

**Search:**
- Parser table tests (≥ 150 cases, EN and PL): names with declension ("Anną", "Johnem", "Kasi"), date phrases ("zeszłego lata", "last Christmas", "w lipcu 2021"), counts, negations, mixed language.
- Filter SQL correctness: AND/OR persons, months across year boundaries (Dec–Jan), hemisphere seasons.
- Fusion: RRF ordering, coverage-aware weighting when descriptions are missing.

## 4. AI quality evaluation

### 4.1 Face recognition and clustering

**Dataset:**
- Primary: the owner's labelled set (target 2–5k faces, 30+ identities, including children across years, sunglasses, profiles, low light, group photos).
- Secondary public sanity checks: LFW pairs (verification), and a small IJB-style or self-made set for clustering. Licences are checked, and these are used for local evaluation only, never redistributed.

**Metrics:**
| Metric | Target (buffalo_l) | Purpose |
|---|---|---|
| Verification TAR @ FAR=1e-3 | report | choose `τ_high` / `τ_low` |
| Pairwise precision | ≥ 0.97 | **false merges** (most harmful) |
| Pairwise recall | ≥ 0.80 | over-splitting (cheap to fix) |
| BCubed F1 | ≥ 0.85 | overall cluster quality |
| False-merge rate per 1k faces | ≤ 3 | user-visible errors |
| Incremental auto-assign precision | ≥ 0.98 | auto-assign must be safe |
| Suggestion acceptance rate | report | threshold tuning |
| Detection recall on faces ≥ 40 px | ≥ 0.95 | coverage |
| Not-a-face rate among detections | ≤ 2 % | false positives |

The harness outputs a confusion summary and the **worst merges** (thumbnail contact sheet, written locally) for manual review. Thresholds are stored per backend in the manifest.

### 4.2 Search relevance

**Golden query set:** ~60–100 queries across categories (objects, attributes and colours, scenes, people + scene, counts, time, holidays, negations), half Polish and half English, with paraphrase pairs ("red car" / "czerwony samochód").

**Judgments:** pooled top-50 results from all configurations, graded 0/1/2 by the owner in a small local labelling page (M2 tooling).

**Metrics:** nDCG@10, Recall@50, MRR, a PL-vs-EN gap for paraphrase pairs (target: ≤ 10 % relative nDCG difference) and the zero-result rate.

**Regression gate:** any model or weight change must not drop nDCG@10 by > 2 points without explicit sign-off. Results are tracked in `docs/eval/history.md`.

**Ablations:** visual-only vs + descriptions vs + FTS vs + parser, to justify each component.

### 4.3 VLM descriptions

- JSON validity rate (target ≥ 98 %) and schema field completeness.
- **Hallucination audit:** 100 random photos scored by the owner on object presence (precision of listed objects), colour correctness, people count accuracy (±0) and the clothing attribute error rate.
- **Safety:** no identity guesses or sensitive inferences. Automated checks look for names or forbidden fields in the output.
- Throughput (s/img) and VRAM per model and quantisation.

## 5. Performance and scalability

**Synthetic library generator** (`tools/synth/`): produces N photos quickly (re-encoded variations of fixture images with random EXIF dates and GPS, random noise so the hashes are unique) at 5k, 50k and 200k. DB-only benchmarks inject synthetic vectors directly (no images).

| Benchmark | Target |
|---|---|
| Initial scan + thumbs, 50k on SSD, 4 cores | ≥ 20 photos/s |
| No-change rescan, 200k | < 60 s |
| Library grid first page / scroll page | < 50 ms API |
| Search p95, 200k (no LLM) | < 300 ms |
| Person filter + semantic, 200k | < 300 ms |
| Full face clustering, 300k faces | < 10 min, RAM < 4 GB |
| Backend RSS steady state at 200k (excl. models) | < 2 GB |
| Electron renderer memory with 200k grid | < 500 MB |

Profiling uses py-spy for the backend and Chrome DevTools for the renderer. A 24 h soak shows no RSS growth > 10 %.

## 6. Cross-platform and hardware matrix

| | Windows 11 | macOS (Apple Silicon) | Ubuntu 22.04/24.04 |
|---|---|---|---|
| CPU-only | CI + manual | CI + manual | CI |
| NVIDIA CUDA | dev machine (RTX 5070) | — | dev (WSL2) + manual |
| DirectML (AMD/Intel) | manual, community | — | — |
| CoreML | — | manual | — |

Additional checks: long paths (>260 chars on Windows), network shares (SMB), external drives that disconnect mid-scan, case-insensitive filesystems, and non-ASCII usernames in the data dir path.

## 7. Privacy and security tests

- **No-network test:** run the full pipeline in a network namespace with no network (Linux CI). Any socket other than localhost fails the test. Model downloads are mocked.
- **API rejects requests without a token**, and the original-file endpoint rejects paths outside the registered roots (path traversal tests).
- Logs are scanned for embeddings, base64 images or absolute paths at info level.
- "Delete index" removes the data dir and leaves originals byte-identical (hash before and after).

## 8. Definition of "tested" per pull request

1. Unit tests for new logic, with a parser table row for any new query pattern.
2. Integration test if a stage, schema or API changes; a migration test (upgrade from the previous schema with data).
3. Contract snapshot updated intentionally.
4. If model or ranking code changed: evaluation harness run locally, with metrics in the PR description.
