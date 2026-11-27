-- M2: image embeddings + search history.
-- Vectors are stored as little-endian float16 BLOBs, one row per (photo, model). The
-- search service keeps an in-memory matrix per model (see search/vector_index.py).

CREATE TABLE embedding_models (
  id        INTEGER PRIMARY KEY,
  model_id  TEXT NOT NULL UNIQUE,
  kind      TEXT NOT NULL,              -- image|text|face
  dim       INTEGER NOT NULL,
  is_active INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE image_embeddings (
  photo_id INTEGER NOT NULL REFERENCES photos(id) ON DELETE CASCADE,
  model    INTEGER NOT NULL REFERENCES embedding_models(id) ON DELETE CASCADE,
  vec      BLOB NOT NULL,
  PRIMARY KEY(photo_id, model)
) WITHOUT ROWID;

CREATE TABLE search_history (
  id           INTEGER PRIMARY KEY,
  query        TEXT NOT NULL,
  plan_json    TEXT,
  result_count INTEGER,
  latency_ms   INTEGER,
  created_at   INTEGER NOT NULL
);
