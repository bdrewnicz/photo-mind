# Database Schema

Engine: SQLite 3.45+ in WAL mode, with the FTS5 and **sqlite-vec** extensions loaded at connection time.

Connection pragmas: `journal_mode=WAL`, `synchronous=NORMAL`, `foreign_keys=ON`, `busy_timeout=5000`, `temp_store=MEMORY`, `mmap_size=268435456`, `cache_size=-65536` (64 MB).

Conventions:
- `INTEGER PRIMARY KEY` row ids. These are also used as rowids for `vec0` tables.
- Timestamps are stored as INTEGER Unix epoch milliseconds in UTC. Capture time also stores the original local offset.
- JSON columns are validated by Pydantic at write time.
- Migrations live in `backend/photomind/db/migrations/NNNN_name.sql` and are applied in order, tracked in `schema_migrations`.

## 1. Entity-relationship overview

```mermaid
erDiagram
  library_roots ||--o{ files : contains
  photos ||--o{ files : "stored at"
  photos ||--o| photo_metadata : has
  photos ||--o{ thumbnails : has
  photos ||--o{ descriptions : has
  photos ||--o{ faces : contains
  photos ||--o{ photo_tags : tagged
  tags ||--o{ photo_tags : ""
  places ||--o{ photo_metadata : located
  faces ||--o| person_faces : "assigned to"
  people ||--o{ person_faces : ""
  faces ||--o{ face_constraints : ""
  people ||--o{ face_constraints : ""
  photos ||--o{ stage_status : progress
  photos ||--o{ jobs : queued
  embedding_models ||--o{ vec_image : ""
```

## 2. Tables

### 2.1 Library and files

```sql
CREATE TABLE library_roots (
  id            INTEGER PRIMARY KEY,
  path          TEXT NOT NULL UNIQUE,        -- absolute, normalised
  label         TEXT,
  include_globs TEXT,                        -- JSON array
  exclude_globs TEXT,                        -- JSON array
  enabled       INTEGER NOT NULL DEFAULT 1,
  describe      INTEGER NOT NULL DEFAULT 1,  -- VLM on/off per root
  watch         INTEGER NOT NULL DEFAULT 0,
  last_scan_at  INTEGER,
  created_at    INTEGER NOT NULL
);

CREATE TABLE photos (
  id             INTEGER PRIMARY KEY,
  content_hash   BLOB NOT NULL UNIQUE,       -- BLAKE3-256 of file bytes
  mime           TEXT NOT NULL,
  width          INTEGER, height INTEGER,    -- after orientation
  aspect         REAL,                       -- for justified grid
  taken_at       INTEGER,                    -- UTC ms
  taken_offset   INTEGER,                    -- minutes from UTC, nullable
  taken_source   TEXT,                       -- exif|filename|mtime
  face_count     INTEGER NOT NULL DEFAULT 0, -- quality-passing faces
  status         TEXT NOT NULL DEFAULT 'active', -- active|missing|error
  added_at       INTEGER NOT NULL,
  updated_at     INTEGER NOT NULL
);
CREATE INDEX ix_photos_taken ON photos(taken_at, id);
CREATE INDEX ix_photos_added ON photos(added_at, id);
CREATE INDEX ix_photos_facecount ON photos(face_count);

CREATE TABLE files (
  id           INTEGER PRIMARY KEY,
  root_id      INTEGER NOT NULL REFERENCES library_roots(id) ON DELETE CASCADE,
  photo_id     INTEGER REFERENCES photos(id) ON DELETE SET NULL,
  rel_path     TEXT NOT NULL,                -- relative to root
  size         INTEGER NOT NULL,
  mtime_ns     INTEGER NOT NULL,
  quick_fp     BLOB,                         -- xxh3(size|head 64KB|tail 64KB)
  status       TEXT NOT NULL DEFAULT 'present', -- present|missing|unreadable
  is_primary   INTEGER NOT NULL DEFAULT 0,   -- path used for display/open
  last_seen_scan INTEGER,
  UNIQUE(root_id, rel_path)
);
CREATE INDEX ix_files_photo ON files(photo_id);
CREATE INDEX ix_files_quickfp ON files(size, quick_fp);
```

**Move detection:** a new path whose `content_hash` already exists while the old path is now missing is a move. The `files` row is updated in place, and derived data stays attached to `photos`.

### 2.2 Metadata, places, thumbnails

```sql
CREATE TABLE photo_metadata (
  photo_id     INTEGER PRIMARY KEY REFERENCES photos(id) ON DELETE CASCADE,
  camera_make  TEXT, camera_model TEXT, lens TEXT,
  focal_mm     REAL, aperture REAL, exposure_s REAL, iso INTEGER,
  orientation  INTEGER,
  gps_lat      REAL, gps_lon REAL, gps_alt REAL,
  place_id     INTEGER REFERENCES places(id),
  rating       INTEGER,
  raw_json     TEXT                         -- full EXIF/XMP/IPTC dump
);
CREATE INDEX ix_meta_camera ON photo_metadata(camera_model);
CREATE INDEX ix_meta_place ON photo_metadata(place_id);
CREATE INDEX ix_meta_gps ON photo_metadata(gps_lat, gps_lon);

CREATE TABLE places (
  id INTEGER PRIMARY KEY,
  country_code TEXT, country TEXT, admin1 TEXT, city TEXT,
  lat REAL, lon REAL,
  UNIQUE(country_code, admin1, city)
);

CREATE TABLE thumbnails (
  photo_id INTEGER NOT NULL REFERENCES photos(id) ON DELETE CASCADE,
  size     INTEGER NOT NULL,                 -- 256 | 1024
  width INTEGER, height INTEGER, bytes INTEGER,
  PRIMARY KEY(photo_id, size)
);  -- the file path is derived from content_hash, so it is not stored
```

### 2.3 AI descriptions and tags

```sql
CREATE TABLE descriptions (
  id             INTEGER PRIMARY KEY,
  photo_id       INTEGER NOT NULL REFERENCES photos(id) ON DELETE CASCADE,
  model_id       TEXT NOT NULL,              -- e.g. 'ollama:qwen3.5:9b@q4_K_M'
  prompt_version TEXT NOT NULL,
  lang           TEXT NOT NULL DEFAULT 'en',
  data_json      TEXT NOT NULL,              -- structured description (see AI_PIPELINE §5)
  caption        TEXT NOT NULL,              -- human-readable
  people_count   INTEGER,                    -- from VLM, fallback for counts
  is_current     INTEGER NOT NULL DEFAULT 1,
  created_at     INTEGER NOT NULL
);
CREATE UNIQUE INDEX ux_desc_current ON descriptions(photo_id) WHERE is_current = 1;

CREATE TABLE tags (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL UNIQUE COLLATE NOCASE,
  kind TEXT NOT NULL DEFAULT 'user'          -- user|ai|system
);
CREATE TABLE photo_tags (
  photo_id INTEGER NOT NULL REFERENCES photos(id) ON DELETE CASCADE,
  tag_id   INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
  source   TEXT NOT NULL,                    -- user|ai
  confidence REAL,
  PRIMARY KEY(photo_id, tag_id)
);
CREATE INDEX ix_photo_tags_tag ON photo_tags(tag_id);
```

### 2.4 Full-text index

```sql
CREATE VIRTUAL TABLE fts_photos USING fts5(
  caption, details, tags, place, people,
  content='', contentless_delete=1,
  tokenize = "unicode61 remove_diacritics 2"
);  -- rowid = photos.id; rebuilt per photo on change
```

`details` holds the flattened JSON description (objects, colours, clothing). `people` holds the user-assigned names of people in the photo, updated when a person is renamed. The index is contentless, so its storage stays small.

### 2.5 Vectors

```sql
CREATE TABLE embedding_models (
  id        INTEGER PRIMARY KEY,
  model_id  TEXT NOT NULL UNIQUE,            -- 'siglip2-b16-256@onnx-fp16'
  kind      TEXT NOT NULL,                   -- image|text|face
  dim       INTEGER NOT NULL,
  metric    TEXT NOT NULL DEFAULT 'cosine',
  is_active INTEGER NOT NULL DEFAULT 0
);

-- one vec0 table per (kind, active model); the table name encodes the model id
CREATE VIRTUAL TABLE vec_image_m1 USING vec0(
  photo_id INTEGER PRIMARY KEY,
  embedding int8[768] distance_metric=cosine
);
CREATE VIRTUAL TABLE vec_desc_m2 USING vec0(
  photo_id INTEGER PRIMARY KEY,
  embedding float[768] distance_metric=cosine
);
CREATE VIRTUAL TABLE vec_face_m3 USING vec0(
  face_id INTEGER PRIMARY KEY,
  embedding float[512] distance_metric=cosine
);
```

- Image vectors are int8-quantised (calibrated scale) to keep 200k × 768 at ≈ 150 MB. Face vectors stay float32: 200k faces × 512 × 4 B ≈ 400 MB, which is acceptable, and precision matters for clustering.
- Keeping one table per model lets a new model be backfilled side by side. The active pointer is switched at the end, and the old table is dropped.
- Clustering loads face vectors into NumPy (memory-mapped batches) and does not run SQL KNN.

### 2.6 Faces and people

```sql
CREATE TABLE faces (
  id          INTEGER PRIMARY KEY,
  photo_id    INTEGER NOT NULL REFERENCES photos(id) ON DELETE CASCADE,
  model_id    TEXT NOT NULL,                 -- detector+embedder id
  bbox_x REAL, bbox_y REAL, bbox_w REAL, bbox_h REAL,  -- normalised 0..1, oriented
  landmarks   TEXT,                          -- JSON 5x2
  det_score   REAL NOT NULL,
  quality     REAL,                          -- composite: size, blur, pose
  face_px     INTEGER,                       -- short side in source pixels
  status      TEXT NOT NULL DEFAULT 'auto',  -- auto|confirmed|ignored|not_face
  created_at  INTEGER NOT NULL
);
CREATE INDEX ix_faces_photo ON faces(photo_id);
CREATE INDEX ix_faces_status ON faces(status);

CREATE TABLE people (
  id            INTEGER PRIMARY KEY,
  name          TEXT,                        -- NULL = unnamed cluster
  is_me         INTEGER NOT NULL DEFAULT 0,
  hidden        INTEGER NOT NULL DEFAULT 0,  -- "ignore this person"
  cover_face_id INTEGER REFERENCES faces(id) ON DELETE SET NULL,
  centroid      BLOB,                        -- float32[dim], cached
  face_count    INTEGER NOT NULL DEFAULT 0,
  photo_count   INTEGER NOT NULL DEFAULT 0,
  created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL
);
CREATE UNIQUE INDEX ux_people_me ON people(is_me) WHERE is_me = 1;
CREATE INDEX ix_people_name ON people(name COLLATE NOCASE);

CREATE TABLE person_aliases (                -- "Ola" = "Aleksandra", PL declension help
  person_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
  alias TEXT NOT NULL COLLATE NOCASE,
  PRIMARY KEY(person_id, alias)
);

CREATE TABLE person_faces (
  face_id    INTEGER PRIMARY KEY REFERENCES faces(id) ON DELETE CASCADE,
  person_id  INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
  source     TEXT NOT NULL,                  -- cluster|user|suggestion_accepted
  confidence REAL,
  cluster_run_id INTEGER REFERENCES cluster_runs(id),
  assigned_at INTEGER NOT NULL
);
CREATE INDEX ix_pf_person ON person_faces(person_id);

CREATE TABLE face_constraints (              -- cannot-link: "this face is NOT this person"
  face_id   INTEGER NOT NULL REFERENCES faces(id) ON DELETE CASCADE,
  person_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
  created_at INTEGER NOT NULL,
  PRIMARY KEY(face_id, person_id)
);

CREATE TABLE cluster_runs (
  id INTEGER PRIMARY KEY,
  kind TEXT NOT NULL,                         -- full|incremental
  params_json TEXT NOT NULL,
  faces_in INTEGER, clusters_out INTEGER,
  started_at INTEGER NOT NULL, finished_at INTEGER
);
```

**Invariants:**
- A face belongs to at most one person (it is the PK of `person_faces`).
- `source='user'` rows are never changed by automated clustering. Re-clustering may only add `cluster` rows or replace existing `cluster` rows.
- A merge moves `person_faces`, aliases and constraints to the surviving person and deletes the other row, in one transaction.
- Photos containing **both** A and B are found with: `SELECT photo_id FROM faces f JOIN person_faces pf USING(face_id)... WHERE person_id IN (A,B) GROUP BY photo_id HAVING COUNT(DISTINCT person_id)=2`.
- A denormalised table `photo_people(photo_id, person_id)` with a PK on both columns and an index on `person_id` is maintained by triggers, for fast filtering.

### 2.7 Processing state

```sql
CREATE TABLE stage_status (
  photo_id      INTEGER NOT NULL REFERENCES photos(id) ON DELETE CASCADE,
  stage         TEXT NOT NULL,               -- metadata|thumbs|embed_image|faces|describe|embed_text|fts
  stage_version TEXT NOT NULL,               -- code+model version
  state         TEXT NOT NULL,               -- done|failed|skipped
  error         TEXT,
  updated_at    INTEGER NOT NULL,
  PRIMARY KEY(photo_id, stage)
);
CREATE INDEX ix_stage_state ON stage_status(stage, state);

CREATE TABLE jobs (
  id          INTEGER PRIMARY KEY,
  stage       TEXT NOT NULL,
  photo_id    INTEGER REFERENCES photos(id) ON DELETE CASCADE,
  payload     TEXT,                          -- JSON for non-photo jobs (scan root, cluster)
  state       TEXT NOT NULL DEFAULT 'queued',-- queued|leased|paused|done|failed|cancelled
  priority    INTEGER NOT NULL DEFAULT 100,  -- lower = sooner; user-viewed photos boosted
  attempts    INTEGER NOT NULL DEFAULT 0,
  lease_until INTEGER,
  worker_id   TEXT,
  error       TEXT,
  created_at  INTEGER NOT NULL,
  updated_at  INTEGER NOT NULL,
  UNIQUE(stage, photo_id)
);
CREATE INDEX ix_jobs_claim ON jobs(stage, state, priority, id);

CREATE TABLE scan_runs (
  id INTEGER PRIMARY KEY, root_id INTEGER, state TEXT,
  files_seen INTEGER, files_new INTEGER, files_changed INTEGER,
  files_moved INTEGER, files_missing INTEGER,
  started_at INTEGER, finished_at INTEGER
);
```

Claiming a batch:

```sql
UPDATE jobs SET state='leased', lease_until=:now+:ttl, worker_id=:w, attempts=attempts+1
WHERE id IN (SELECT id FROM jobs WHERE stage=:s AND state='queued'
             ORDER BY priority, id LIMIT :n)
RETURNING id, photo_id;
```

Done jobs are deleted, or archived to `stage_status`, so the queue stays small.

### 2.8 Search history and settings

```sql
CREATE TABLE search_history (
  id INTEGER PRIMARY KEY,
  query TEXT NOT NULL,
  plan_json TEXT,                            -- parsed QueryPlan
  result_count INTEGER,
  latency_ms INTEGER,
  created_at INTEGER NOT NULL
);
CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);  -- JSON values
CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at INTEGER NOT NULL);
```

## 3. Indexing strategy summary

| Query pattern | Index |
|---|---|
| Library grid sorted by date, keyset paging | `ix_photos_taken(taken_at, id)` |
| Incremental scan lookups | `UNIQUE(root_id, rel_path)`, `ix_files_quickfp` |
| Dedupe / move | `photos.content_hash UNIQUE` |
| Person filter (any/all) | `photo_people(person_id, photo_id)` |
| Faces of a photo | `ix_faces_photo` |
| Job claiming | `ix_jobs_claim(stage, state, priority, id)` |
| Pipeline progress | `ix_stage_state(stage, state)` |
| Date and place filters | `ix_photos_taken`, `ix_meta_place` |
| Text | FTS5 `fts_photos` |
| Semantic | `vec0` tables (exact KNN, int8) |

## 4. Size estimates (200k photos, ~300k faces)

| Item | Size |
|---|---|
| Core tables + metadata JSON | ~400 MB |
| Image vectors (int8, 768) | ~150 MB |
| Description vectors (float, 768) | ~600 MB (an int8 option brings this to ~150 MB) |
| Face vectors (float, 512) | ~600 MB |
| FTS | ~150 MB |
| **DB total** | **~1.5–2 GB** |
| Thumbnails (256 + 1024 WebP) | ~15–25 GB (the 1024 size is configurable, and the preview can be regenerated on demand) |

## 5. Backup of user-curated data

Only `people`, `person_aliases`, `person_faces WHERE source='user'`, `face_constraints`, user tags and settings cannot be regenerated. **Export/Import** writes them to JSON keyed by `content_hash` + bbox, so they survive a full re-index.
