-- M3: faces, people, user-managed identities. Names come only from the user.

CREATE TABLE faces (
  id          INTEGER PRIMARY KEY,
  photo_id    INTEGER NOT NULL REFERENCES photos(id) ON DELETE CASCADE,
  model_id    TEXT NOT NULL,                 -- face backend that produced it
  bbox_x      REAL NOT NULL,                 -- normalised 0..1 on the oriented image
  bbox_y      REAL NOT NULL,
  bbox_w      REAL NOT NULL,
  bbox_h      REAL NOT NULL,
  landmarks   TEXT,                          -- JSON [[x,y] x5], normalised
  det_score   REAL NOT NULL,
  quality     REAL NOT NULL,
  face_px     REAL NOT NULL,                 -- short side in preview pixels
  clusterable INTEGER NOT NULL,              -- passes the quality gate
  status      TEXT NOT NULL DEFAULT 'auto',  -- auto|confirmed|ignored|not_face
  created_at  INTEGER NOT NULL
);
CREATE INDEX ix_faces_photo ON faces(photo_id);
CREATE INDEX ix_faces_model_status ON faces(model_id, status, clusterable);

CREATE TABLE face_embeddings (
  face_id INTEGER PRIMARY KEY REFERENCES faces(id) ON DELETE CASCADE,
  vec     BLOB NOT NULL                      -- float32, L2-normalised
);

CREATE TABLE people (
  id            INTEGER PRIMARY KEY,
  name          TEXT,                        -- NULL = unnamed cluster
  is_me         INTEGER NOT NULL DEFAULT 0,
  hidden        INTEGER NOT NULL DEFAULT 0,
  cover_face_id INTEGER REFERENCES faces(id) ON DELETE SET NULL,
  cover_by_user INTEGER NOT NULL DEFAULT 0,
  created_at    INTEGER NOT NULL,
  updated_at    INTEGER NOT NULL
);
CREATE UNIQUE INDEX ux_people_me ON people(is_me) WHERE is_me = 1;
CREATE INDEX ix_people_name ON people(name COLLATE NOCASE);

CREATE TABLE person_aliases (
  person_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
  alias     TEXT NOT NULL COLLATE NOCASE,
  PRIMARY KEY(person_id, alias)
);

CREATE TABLE person_faces (
  face_id     INTEGER PRIMARY KEY REFERENCES faces(id) ON DELETE CASCADE,
  person_id   INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
  source      TEXT NOT NULL,                 -- cluster|user
  confidence  REAL,
  assigned_at INTEGER NOT NULL
);
CREATE INDEX ix_pf_person ON person_faces(person_id, source);

-- "this face is NOT this person": automatic assignment must never violate it
CREATE TABLE face_constraints (
  face_id    INTEGER NOT NULL REFERENCES faces(id) ON DELETE CASCADE,
  person_id  INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
  created_at INTEGER NOT NULL,
  PRIMARY KEY(face_id, person_id)
);

CREATE TABLE face_suggestions (
  face_id    INTEGER PRIMARY KEY REFERENCES faces(id) ON DELETE CASCADE,
  person_id  INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
  score      REAL NOT NULL,
  created_at INTEGER NOT NULL
);
CREATE INDEX ix_fs_person ON face_suggestions(person_id, score);

CREATE TABLE cluster_runs (
  id           INTEGER PRIMARY KEY,
  kind         TEXT NOT NULL,                -- incremental|cluster|reset
  model_id     TEXT NOT NULL,
  faces_in     INTEGER NOT NULL DEFAULT 0,
  assigned     INTEGER NOT NULL DEFAULT 0,
  new_people   INTEGER NOT NULL DEFAULT 0,
  started_at   INTEGER NOT NULL,
  finished_at  INTEGER
);

-- Photos <-> people, for filtering ("John and Sarah together").
CREATE VIEW photo_people AS
  SELECT DISTINCT f.photo_id, pf.person_id
  FROM person_faces pf JOIN faces f ON f.id = pf.face_id
  WHERE f.status != 'not_face';
