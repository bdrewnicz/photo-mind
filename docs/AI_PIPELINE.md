# AI Processing Pipeline

## 1. Stage DAG

```mermaid
flowchart LR
  D[discover<br/>walk roots] --> H[fingerprint + hash<br/>CPU]
  H --> M[metadata<br/>EXIF, date, GPS, place<br/>CPU]
  H --> T[thumbnails<br/>256 + 1024 WebP<br/>CPU]
  T --> E[embed_image<br/>SigLIP2<br/>GPU]
  T --> F[faces<br/>detect + align + embed<br/>GPU]
  T --> V[describe<br/>VLM JSON<br/>Ollama]
  F --> C[cluster<br/>incremental / full<br/>CPU]
  V --> X[embed_text<br/>GPU/CPU]
  M --> I[fts index]
  V --> I
  C --> I
```

| Stage | Resource | Depends on | Parallel with | Batch | Typical throughput (RTX 5070 / 4-core CPU) |
|---|---|---|---|---|---|
| discover | I/O | — | — | dir | 5–20k files/s (local SSD) |
| hash | CPU/I/O | discover | metadata of other items | file | I/O-bound, ~100–300 MB/s |
| metadata | CPU | hash | thumbs | file | 100+/s |
| thumbs | CPU | hash | metadata | file | 15–40/s (JPEG via Pillow `draft()`), HEIC/RAW slower |
| embed_image | GPU | thumbs | faces | 64 | 150–300/s GPU; 5–15/s CPU |
| faces | GPU | thumbs | embed_image | 16–32 | 40–100/s GPU; 3–8/s CPU |
| describe | VLM | thumbs | everything else (VRAM permitting) | 1–2 concurrent | 0.3–1/s (4B–9B) |
| embed_text | GPU/CPU | describe | — | 64 | 200+/s |
| cluster | CPU | faces | — | all | full run on 300k faces: minutes |
| fts | CPU | metadata, describe, cluster | — | 500 | fast |

**Ordering policy:** search becomes useful after `thumbs → embed_image`, so these run first for the whole library. `faces` runs next. `describe` is the long tail and has the lowest priority. Photos the user currently views or searches are boosted.

## 2. Discovery, identity and incremental updates

1. Walk every enabled root (`os.scandir`, iterative), applying exclude globs and extension filters. Symlinks are not followed by default.
2. For each file, look up `(root_id, rel_path)`:
   - **Unchanged:** size and mtime are equal → mark seen and skip (no reads).
   - **Changed or new:** compute `quick_fp = xxh3(size ‖ first 64 KB ‖ last 64 KB)`. If `(size, quick_fp)` matches a missing file, it is probably a move, which is confirmed with the full hash.
   - Compute the **BLAKE3** full content hash (streamed in 1 MB chunks).
3. Look up `content_hash`:
   - Existing photo → attach the file (duplicate or move). No AI reprocessing.
   - New → insert the photo and enqueue `metadata` and `thumbs`.
   - Same path with a new hash (edited) → new photo. Try to carry over user face assignments by matching face boxes (IoU > 0.5) after the new face detection. The old photo is marked `missing` if no paths remain.
4. Files not seen in this scan are marked `missing`. After a grace period, or a user purge, the photo and its derived data are deleted. User data is exported first if the user wants that.

Scanning is a job itself: pausable, resumable from the last directory, and reporting progress through SSE.

## 3. Decode and thumbnails

- JPEG uses `Image.draft('RGB', (1024,1024))` for DCT-domain downscaling, which is 3–8× faster and decodes the full image only when needed.
- HEIC/HEIF/AVIF uses `pillow-heif`.
- RAW uses `rawpy`, extracting the **embedded JPEG preview** first and doing a full LibRaw demosaic only if no preview exists.
- TIFF, PNG and BMP use Pillow, with `tifffile` for exotic TIFFs.
- EXIF orientation is applied (`ImageOps.exif_transpose`), and the colour space is converted to sRGB using the ICC profile.
- Output is WebP: q≈80 for the 256 px thumbnail and q≈85 for the 1024 px preview. Writes are atomic (tmp file + rename), so a crash never leaves a half-written file.
- Memory guard: `Image.MAX_IMAGE_PIXELS` is set to ~250 MP. Larger images take a tiled/reduced decode path or are marked as an error.
- Faces that are tiny in the 1024 preview (< 40 px) on very large originals get a second detection pass on tiles of the original (P).

## 4. Image embeddings (SigLIP2)

- Input: the 1024 preview → model preprocessing (resize to 256 or 384, normalise). Batched on the GPU in FP16.
- Output: an L2-normalised vector, int8-quantised, stored in `vec_image_m*`.
- The same model's text tower encodes queries at search time, kept warm in the GPU worker.
- Optional later: a "region" embedding per detected person crop, for queries like "person in a red jacket" (L).

## 5. VLM descriptions

**Input:** the preview downscaled to ≤ 768 px. **Runtime:** Ollama `/api/chat` with `format: <JSON schema>`, `temperature: 0.1`, `num_ctx` small (~4k), and `keep_alive: 10m`.

**Prompt principles:** describe only what is visible; say "unknown" rather than guess; never name people or guess identity, ethnicity, religion or health; use short noun phrases; English output.

**Schema (v1):**

```json
{
  "caption": "Two adults and a black dog walking on a sandy beach at sunset.",
  "scene": "beach",
  "environment": "outdoor",
  "location_type": ["beach", "seaside"],
  "time_of_day": "sunset",
  "weather": "clear",
  "lighting": "golden hour, backlit",
  "season_cues": ["summer clothing"],
  "people": {
    "count": 2,
    "persons": [
      {"position": "left", "apparent_age_group": "adult", "clothing": ["red jacket", "blue jeans"],
       "accessories": ["sunglasses"], "action": "walking", "expression": "smiling", "facing": "camera"}
    ]
  },
  "animals": [{"type": "dog", "color": "black", "action": "running"}],
  "objects": [{"name": "car", "color": "red", "attributes": ["sports car", "parked"]}],
  "activities": ["walking", "playing with dog"],
  "colors": ["orange", "blue", "gold"],
  "text_in_image": [],
  "composition": "wide shot, horizon centered",
  "tags": ["beach", "sunset", "dog", "family", "sea"]
}
```

- Validated with Pydantic. Invalid JSON is retried once at a lower temperature, then the item is marked `failed` with the raw output kept for debugging.
- The `details` text for FTS and embedding is a deterministic flattening, e.g. "people: 2; adult wearing red jacket, blue jeans, sunglasses, smiling; animals: black dog; …".
- AI tags go into `photo_tags` (source `ai`).
- **Optional Polish caption** (setting): a second short call, or generating `caption_pl` in the same schema. Not needed for search, which is cross-lingual.
- **Throughput:** ~1–4 s per image on the dev GPU. For 200k images that means ~2.5–9 days of continuous GPU time. Mitigations: default to the 4B model with an optional upgrade to 9B; per-folder enable; "only when idle" mode; process recent photos and favourites first; skip near-duplicates (same pHash within a burst) in P/L.

## 6. Faces

```mermaid
flowchart LR
  P[1024 preview] --> DET[Detector<br/>SCRFD-10G / YuNet]
  DET --> Q{quality gate}
  Q -- pass --> AL[5-pt similarity<br/>align 112x112<br/>from ORIGINAL-res crop if needed]
  Q -- fail --> LOW[store face,<br/>quality=low,<br/>no clustering]
  AL --> EMB[Embedder<br/>ArcFace R50 / SFace]
  EMB --> N[L2 normalise] --> DB[(faces + vec_face)]
```

- **Detection:** det_score ≥ 0.5 (tuned in M0).
- **Quality** is a composite of face size (short side px), blur (Laplacian variance on the aligned crop), pose (from landmark symmetry) and det_score. Faces with a short side under ~40 px, or blurry faces, are **stored but excluded from clustering**. They can still be assigned manually.
- **Alignment crops** come from a higher-resolution decode when the face is small in the preview, re-reading only the needed region of the original where the format supports it.
- **Face crop thumbnails** (160 px) are saved for the People UI.

### 6.1 Clustering

**Initial / full run** (on demand or after large imports):
1. Load the embeddings of quality-passing faces whose status is not `ignored` or `not_face`.
2. Build a kNN graph (k=30, cosine) with NumPy/FAISS-style blocked matrix multiplication (300k × 512 fits in RAM in blocks).
3. Run HDBSCAN on the graph distances (`min_cluster_size=3`, `min_samples=2`) or Leiden/Chinese Whispers with an edge threshold τ, chosen by M0 evaluation.
4. Constraint resolution:
   - User-assigned faces are fixed anchors.
   - A cluster that contains anchors of exactly one person is merged into that person.
   - A cluster containing anchors of several people is split by nearest anchor.
   - Faces in `face_constraints` are never assigned to the forbidden person.
5. Remaining clusters become unnamed `people`, sorted by size. The cover face is the highest-quality face closest to the centroid.

**Incremental** (after each faces batch): for each new face, compute its similarity to person centroids and to its top-k assigned faces.
- `sim ≥ τ_high` (e.g. 0.55 for ArcFace) and a clear margin to the second-best person → auto-assign (`source='cluster'`).
- `τ_low ≤ sim < τ_high` → **suggestion**, shown in the UI ("Is this Anna?").
- Otherwise the face stays unassigned and is picked up by the next full run.
- Thresholds are per backend: SFace's cosine scale differs from ArcFace's.

**Why conservative:** a false merge (two people in one cluster) hurts more than a false split, which is a one-click merge to fix. Thresholds favour precision.

**Ageing:** a person may own several sub-clusters (child vs adult). The centroid is computed as multiple medoids (k-medoids over the person's faces, k ≤ 5) rather than a single mean.

## 7. Text embeddings and FTS

- `embed_text(caption + details)` uses multilingual-e5 with the `passage:` prefix (query side: `query:`). Stored in `vec_desc_m*`.
- The FTS row is assembled from the caption, details, tags, place (city, country, plus Polish exonyms from GeoNames alternate names where available) and people names. It is updated by triggers or app hooks on person rename, assignment, tag edit and new description.

## 8. Scheduling, resources and control

- **Scheduler loop:** for each stage with queued jobs whose dependencies are `done`, dispatch batches to the matching resource pool within its concurrency limit.
- **GPU worker:**
  - One process with a `ModelManager` (LRU under the VRAM budget).
  - SigLIP2-B FP16 needs ~0.4 GB, SCRFD+ArcFace ~0.6 GB, and e5-base ~0.6 GB, so they coexist (~2 GB).
  - Ollama's VLM takes 4–7 GB. On 12 GB this all fits, but on 8 GB the scheduler alternates the VLM phase with the ONNX phase.
- **Controls:** pause, resume and cancel per stage and globally. "Pause when on battery" and "only when idle" (OS idle time from Electron's `powerMonitor`). CPU thread caps and GPU on/off.
- **Crash recovery:** leased jobs whose `lease_until` has passed are re-queued. Every stage write is transactional (results + `stage_status` + job delete in one transaction), and file outputs are written atomically.
- **Retries:** at most 3 attempts with backoff. Then the job becomes `failed`, is visible in the UI and can be retried.
- **Versioning:** `stage_version` = `stage code version + model_id + prompt_version`. A changed version gives "N photos need reprocessing" as an opt-in action.

## 9. Library-size planning

| | 5k | 50k | 200k |
|---|---|---|---|
| Scan + hash + thumbs (SSD, 4 cores) | ~3–5 min | ~30–50 min | ~2–3 h |
| SigLIP2 (GPU) | <1 min | ~5 min | ~15–20 min |
| Faces (GPU) | ~2 min | ~15 min | ~1 h |
| VLM 4B (GPU) | ~2 h | ~1 day | ~3–4 days |
| VLM on CPU | not recommended | ✗ | ✗ |
| DB size | ~50 MB | ~0.5 GB | ~2 GB |
| Thumbnail cache | ~0.5 GB | ~5 GB | ~20 GB |

All figures are estimates to be replaced by M0 measurements.

## 10. Model management

- `models/manifest.json` (shipped with the app) lists each model's id, task, files, URLs, SHA-256, size, licence SPDX ID and licence URL, `requires_acceptance`, and recommended hardware.
- Downloads are resumable over HTTPS with checksum verification. Non-permissive licences show their text and require explicit acceptance, which is stored with a timestamp.
- Offline import: the user points to a folder or zip, and checksums are verified.
- Ollama models: the app calls `ollama pull <tag>` via its API only after user confirmation, and shows the model's licence.
- There are no silent updates. A new manifest version arrives only with an app update, and the user chooses whether to upgrade models (which triggers reprocessing).
