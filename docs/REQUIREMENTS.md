# Requirements

Requirement IDs are stable and referenced from the roadmap and tests. Priority levels: **M** = MVP, **P** = post-MVP, **L** = later.

## 1. Functional requirements

### 1.1 Library and scanning (FR-SCAN)

| ID | Requirement | Pri |
|---|---|---|
| FR-SCAN-01 | User adds and removes library root folders, including external and network drives. Removing a root keeps the index rows marked `missing`, with an option to purge them. | M |
| FR-SCAN-02 | Recursive scan with include/exclude glob patterns. Hidden and system folders (`.git`, `@eaDir`, `$RECYCLE.BIN`, `.thumbnails`) are excluded by default. | M |
| FR-SCAN-03 | Supported formats: JPG/JPEG, PNG, WEBP, HEIC/HEIF, AVIF, TIFF, BMP, GIF (first frame). RAW formats (CR2/CR3, NEF, ARW, DNG, ORF, RAF, RW2) use the embedded JPEG preview first and fall back to a LibRaw full decode. | M (RAW: P) |
| FR-SCAN-04 | Incremental scan. Unchanged files (same size, mtime and quick fingerprint) are skipped without reading their full content. | M |
| FR-SCAN-05 | Detect new, modified, moved/renamed and deleted files. A move means the same content hash at a new path, and it keeps all derived data (faces, names, tags). | M |
| FR-SCAN-06 | Duplicate files (identical content at several paths) are stored as one `photo` with many `files`. | M |
| FR-SCAN-07 | Pause, resume and cancel for the scan and for every processing stage. State survives app restarts and crashes. | M |
| FR-SCAN-08 | Progress shown per stage: done/total, rate, ETA and errors, plus a per-file error list with retry. | M |
| FR-SCAN-09 | Optional filesystem watching (watchdog) for live updates. A scheduled rescan is the fallback for network drives. | P |
| FR-SCAN-10 | Originals are never modified. Files are opened in read-only mode. | M |

### 1.2 Metadata (FR-META)

| ID | Requirement | Pri |
|---|---|---|
| FR-META-01 | Extract EXIF/XMP/IPTC fields: capture datetime with timezone offset, camera make/model, lens, exposure, focal length, ISO, orientation, GPS, and rating if present. | M |
| FR-META-02 | Store the full raw metadata as JSON and promote frequently queried fields to columns. | M |
| FR-META-03 | Fallback capture date order: EXIF DateTimeOriginal → other EXIF dates → filename pattern (e.g. `IMG_20230714_…`) → file mtime. The source of the date is recorded. | M |
| FR-META-04 | Offline reverse geocoding (country, region, city) from GPS. | M |
| FR-META-05 | Honour EXIF orientation in thumbnails and face boxes. | M |

### 1.3 Thumbnails (FR-THUMB)

| ID | Requirement | Pri |
|---|---|---|
| FR-THUMB-01 | Generate two cached derivatives per photo: a 256 px grid thumbnail and a ~1024 px preview (WebP). The preview is also the input for AI stages. | M |
| FR-THUMB-02 | Grid views never load originals. The full-resolution original is loaded only in the single-photo viewer, on demand. | M |
| FR-THUMB-03 | The thumbnail cache can be regenerated, and its size is shown in Settings. | M |

### 1.4 AI understanding (FR-AI)

| ID | Requirement | Pri |
|---|---|---|
| FR-AI-01 | Image embedding per photo (SigLIP2) for text→image and image→image search. | M |
| FR-AI-02 | Structured VLM description per photo as JSON, plus a human-readable caption. Fields: scene, environment, objects with attributes, people (count, clothing, actions, expression), activities, location type, weather, lighting, time of day, colours, visible text, tags. | P |
| FR-AI-03 | Text embedding of each description, plus FTS indexing. | P |
| FR-AI-04 | Every AI output records `model_id` and `prompt_version`. Changing the model allows selective reprocessing. | M |
| FR-AI-05 | The user can turn the VLM stage on or off globally and per folder. | P |
| FR-AI-06 | "Find similar photos" from any photo. | P |

### 1.5 Faces and people (FR-FACE)

| ID | Requirement | Pri |
|---|---|---|
| FR-FACE-01 | Detect faces with a bounding box, 5-point landmarks, detection score and quality score. | M |
| FR-FACE-02 | Compute a face embedding locally for aligned crops. | M |
| FR-FACE-03 | Automatically cluster faces into unnamed person groups. Low-quality faces are kept but not used to form clusters. | M |
| FR-FACE-04 | User names or renames a person. | M |
| FR-FACE-05 | Merge two or more people. | M |
| FR-FACE-06 | Split a cluster by selecting faces → new person. | P |
| FR-FACE-07 | Assign a face to a person, or remove a face from a person. User actions are hard constraints in later re-clustering. | P (assign: M) |
| FR-FACE-08 | Mark a face as "not a face" (false positive) or "ignore this person" (e.g. strangers in the background). | M |
| FR-FACE-09 | Person page: representative cover face (user-selectable), face collection and all photos. | M |
| FR-FACE-10 | Multiple people per photo, and queries for photos containing several people together. | M |
| FR-FACE-11 | Suggestions: "Is this also Anna?" for unassigned faces near a named person, with confirm or reject. | P |
| FR-FACE-12 | One person can be designated "Me", which is used to resolve "me" / "ja" / "mnie" in queries. | M |
| FR-FACE-13 | No real-world identification. No external services or reference databases. | M |

### 1.6 Search (FR-SEARCH)

| ID | Requirement | Pri |
|---|---|---|
| FR-SEARCH-01 | Free-text search in Polish or English. | M |
| FR-SEARCH-02 | Hybrid retrieval: image-embedding KNN, description-embedding KNN and full-text search, fused into one ranking. | M (image only) / P (hybrid) |
| FR-SEARCH-03 | Structured filters from the query or UI: people (all/any), date range, season, holidays, place, camera, people count, tags, folder. | M (UI filters, persons) / P (parsed from text) |
| FR-SEARCH-04 | Search results load in under 300 ms (p95) at 200k photos, excluding first model warm-up. | M |
| FR-SEARCH-05 | Result explanations, e.g. "matched: person Anna; beach (description); summer (date)". | P |
| FR-SEARCH-06 | Search history with clear and disable options. | P |
| FR-SEARCH-07 | Search works without the VLM (embeddings + metadata + faces), with reduced quality for attribute queries. | M |

### 1.7 UI (FR-UI)

| ID | Requirement | Pri |
|---|---|---|
| FR-UI-01 | Dashboard: counts (photos, faces, people), pipeline progress, recent activity. | M (basic) |
| FR-UI-02 | Library: virtualised grid and justified/masonry layout, sorting (date, name, added), filtering, details panel (metadata, description, faces). | M |
| FR-UI-03 | People: cluster grid, naming, merge/split, face management, person photos. | M |
| FR-UI-04 | Search: a single input with filter chips, result grid and explanations. | M |
| FR-UI-05 | Settings: folders, models (download/select), compute device, processing limits (threads, GPU on/off, "only when idle"/"pause on battery"), privacy and storage (cache size, delete index). | M (basic) |
| FR-UI-06 | Localisation: English and Polish UI. | P |
| FR-UI-07 | Keyboard navigation and screen-reader labels (WCAG 2.2 AA target). | P |

### 1.8 Models and privacy (FR-PRIV)

| ID | Requirement | Pri |
|---|---|---|
| FR-PRIV-01 | No network calls except user-initiated model downloads and an optional update check, both off by default after setup. | M |
| FR-PRIV-02 | The model manager shows name, size, licence, source URL and SHA-256. The user must accept non-permissive licences before download. | M |
| FR-PRIV-03 | Offline installation: import model files from a local folder or zip. | P |
| FR-PRIV-04 | "Delete index" removes the data dir (DB, thumbnails, embeddings) and leaves originals untouched. Models can be kept or deleted separately. | M |
| FR-PRIV-05 | The API binds only to 127.0.0.1 and requires a per-launch random token. | M |
| FR-PRIV-06 | Logs never contain embeddings or image content. Paths are logged only at debug level. | M |

## 2. Non-functional requirements

| ID | Requirement |
|---|---|
| NFR-PERF-01 | Initial scan (discover + hash + EXIF + thumbnails) of ≥ 20 photos/s on a 4-core SSD machine. |
| NFR-PERF-02 | SigLIP2 embedding ≥ 50 img/s on a mid-range GPU and ≥ 5 img/s on CPU. |
| NFR-PERF-03 | UI stays responsive (60 fps scrolling) during indexing. |
| NFR-PERF-04 | Backend RAM ≤ 2 GB at 200k photos, excluding models. VRAM is managed under a configurable budget (default 80 % of free memory). |
| NFR-SCALE-01 | Designed and tested for 5k, 50k and 200k+ photos. |
| NFR-REL-01 | Crash-safe. Each item's job is committed atomically, and restarting resumes with no duplicate work and no corrupt DB. |
| NFR-REL-02 | Corrupt or unreadable files never stop the pipeline. They are recorded with the error and retried at most N times. |
| NFR-PORT-01 | Windows 10/11 x64, macOS 13+ (Apple Silicon first), Ubuntu 22.04+ / Fedora. |
| NFR-PORT-02 | GPU acceleration where available (NVIDIA CUDA, Apple CoreML/Metal, DirectML on Windows), with an automatic CPU fallback. |
| NFR-MAINT-01 | Typed code, automated tests and versioned DB migrations. Model integrations sit behind interfaces. |
| NFR-LIC-01 | App code under a permissive OSS licence (MIT or Apache-2.0, to be decided). Bundled dependencies have compatible licences. Restricted weights are downloaded by the user only. |

## 3. Ambiguities and how they are resolved

| Ambiguity | Resolution / assumption |
|---|---|
| "Photos of **me**" | Requires a user-designated "Me" person (FR-FACE-12). If none is set, the UI asks the user to pick one. |
| Identity of a photo | Content hash (BLAKE3 of the file bytes). Re-saving with changed metadata produces a new hash. We then try to re-link by path to preserve faces and tags (see AI_PIPELINE §2). |
| "Modified" file | Same path, new content hash. Derived data is recomputed. User face assignments are re-linked when face boxes overlap (IoU > 0.5). |
| "Everyone is smiling" | Derived from the VLM `people[].expression` field. Approximate, and documented as best-effort. |
| "Summer" / "winter" | Date-based and hemisphere-aware (from GPS latitude, or a locale default), combined with visual cues ("snow"). |
| "Christmas" | Date window Dec 20 – Jan 6, OR a semantic match ("christmas tree, decorations"). Fused, not a hard filter. |
| "Three or more people" | Face count of quality-passing faces, falling back to the VLM people count. |
| RAW + JPEG pairs | Same basename in the same folder → grouped as a "stack". The JPEG is used for AI, and only one result is shown (P). |
| Burst / near-duplicate photos | Kept separate in MVP. Grouping by perceptual hash comes later (L). |
| Network drives | Supported for reading. Watching is disabled, and the scan relies on mtime and size. |
| Sidecar XMP files | Read for metadata (P). Never written. |

## 4. Missing requirements identified (added)

- Hardware auto-detection and a first-run wizard (choose folders, models, accept licences).
- Backup and export of user-curated data: people names, face assignments, tags. These are the only data that cannot be regenerated, so they get an export to JSON.
- Re-processing policy when models change (opt-in, background, item by item).
- Battery and thermal behaviour: pause GPU work on battery by default for laptops.
- Storage estimate shown before indexing (≈ 60–120 KB/photo for thumbnails + ≈ 5 KB/photo for vectors and metadata).
- Children's faces change rapidly. Allow several clusters per named person; one person can have several "appearance groups".

## 5. Constraints

- No cloud services, and the app works offline after model setup.
- Single local user per data directory.
- Must run on modest hardware (8 GB RAM, no GPU) with reduced speed. The VLM is optional there.
