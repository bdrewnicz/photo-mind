-- M1: library, files, photos, metadata, thumbnails, processing state.

CREATE TABLE library_roots (
  id            INTEGER PRIMARY KEY,
  path          TEXT NOT NULL UNIQUE,
  label         TEXT,
  include_globs TEXT,
  exclude_globs TEXT,
  enabled       INTEGER NOT NULL DEFAULT 1,
  describe      INTEGER NOT NULL DEFAULT 1,
  watch         INTEGER NOT NULL DEFAULT 0,
  last_scan_at  INTEGER,
  created_at    INTEGER NOT NULL
);

CREATE TABLE photos (
  id            INTEGER PRIMARY KEY,
  content_hash  BLOB NOT NULL UNIQUE,
  mime          TEXT NOT NULL,
  width         INTEGER,
  height        INTEGER,
  aspect        REAL,
  taken_at      INTEGER,
  taken_offset  INTEGER,
  taken_source  TEXT,
  sort_ts       INTEGER NOT NULL,           -- COALESCE(taken_at, added_at): keyset paging key
  face_count    INTEGER NOT NULL DEFAULT 0,
  status        TEXT NOT NULL DEFAULT 'active',  -- active|missing|error
  added_at      INTEGER NOT NULL,
  updated_at    INTEGER NOT NULL
);
CREATE INDEX ix_photos_sort ON photos(status, sort_ts, id);
CREATE INDEX ix_photos_added ON photos(added_at, id);
CREATE INDEX ix_photos_facecount ON photos(face_count);

CREATE TABLE files (
  id             INTEGER PRIMARY KEY,
  root_id        INTEGER NOT NULL REFERENCES library_roots(id) ON DELETE CASCADE,
  photo_id       INTEGER REFERENCES photos(id) ON DELETE SET NULL,
  rel_path       TEXT NOT NULL,
  size           INTEGER NOT NULL,
  mtime_ns       INTEGER NOT NULL,
  status         TEXT NOT NULL DEFAULT 'pending', -- pending|present|missing|unreadable
  error          TEXT,
  last_seen_scan INTEGER,
  UNIQUE(root_id, rel_path)
);
CREATE INDEX ix_files_photo ON files(photo_id);
CREATE INDEX ix_files_status ON files(status);

CREATE TABLE places (
  id           INTEGER PRIMARY KEY,
  country_code TEXT,
  admin1       TEXT,
  admin2       TEXT,
  city         TEXT,
  lat          REAL,
  lon          REAL,
  UNIQUE(country_code, admin1, city)
);

CREATE TABLE photo_metadata (
  photo_id     INTEGER PRIMARY KEY REFERENCES photos(id) ON DELETE CASCADE,
  camera_make  TEXT,
  camera_model TEXT,
  lens         TEXT,
  focal_mm     REAL,
  aperture     REAL,
  exposure_s   REAL,
  iso          INTEGER,
  orientation  INTEGER,
  gps_lat      REAL,
  gps_lon      REAL,
  gps_alt      REAL,
  place_id     INTEGER REFERENCES places(id),
  rating       INTEGER,
  raw_json     TEXT
);
CREATE INDEX ix_meta_camera ON photo_metadata(camera_model);
CREATE INDEX ix_meta_place ON photo_metadata(place_id);

CREATE TABLE thumbnails (
  photo_id INTEGER NOT NULL REFERENCES photos(id) ON DELETE CASCADE,
  size     INTEGER NOT NULL,
  width    INTEGER,
  height   INTEGER,
  bytes    INTEGER,
  PRIMARY KEY(photo_id, size)
);

CREATE TABLE stage_status (
  photo_id      INTEGER NOT NULL REFERENCES photos(id) ON DELETE CASCADE,
  stage         TEXT NOT NULL,
  stage_version TEXT NOT NULL,
  state         TEXT NOT NULL,              -- done|failed|skipped
  error         TEXT,
  updated_at    INTEGER NOT NULL,
  PRIMARY KEY(photo_id, stage)
);
CREATE INDEX ix_stage_state ON stage_status(stage, state);

CREATE TABLE jobs (
  id          INTEGER PRIMARY KEY,
  stage       TEXT NOT NULL,
  photo_id    INTEGER REFERENCES photos(id) ON DELETE CASCADE,
  file_id     INTEGER REFERENCES files(id) ON DELETE CASCADE,
  payload     TEXT,
  state       TEXT NOT NULL DEFAULT 'queued',  -- queued|leased|done|failed|cancelled
  priority    INTEGER NOT NULL DEFAULT 100,
  attempts    INTEGER NOT NULL DEFAULT 0,
  lease_until INTEGER,
  worker_id   TEXT,
  error       TEXT,
  created_at  INTEGER NOT NULL,
  updated_at  INTEGER NOT NULL
);
CREATE UNIQUE INDEX ux_jobs_photo ON jobs(stage, photo_id) WHERE photo_id IS NOT NULL;
CREATE UNIQUE INDEX ux_jobs_file ON jobs(stage, file_id) WHERE file_id IS NOT NULL;
CREATE INDEX ix_jobs_claim ON jobs(stage, state, priority, id);

CREATE TABLE scan_runs (
  id            INTEGER PRIMARY KEY,
  root_id       INTEGER REFERENCES library_roots(id) ON DELETE CASCADE,
  state         TEXT NOT NULL,              -- running|done|cancelled|failed|offline
  files_seen    INTEGER NOT NULL DEFAULT 0,
  files_new     INTEGER NOT NULL DEFAULT 0,
  files_changed INTEGER NOT NULL DEFAULT 0,
  files_missing INTEGER NOT NULL DEFAULT 0,
  error         TEXT,
  started_at    INTEGER NOT NULL,
  finished_at   INTEGER
);

CREATE TABLE settings (
  key   TEXT PRIMARY KEY,
  value TEXT NOT NULL
);
