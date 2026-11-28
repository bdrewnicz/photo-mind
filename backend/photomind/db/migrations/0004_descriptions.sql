-- M4: VLM photo descriptions. The structured description is English (one consistent
-- language for search); the human-readable caption + tags are localised per UI language.

CREATE TABLE descriptions (
  photo_id       INTEGER PRIMARY KEY REFERENCES photos(id) ON DELETE CASCADE,
  model_id       TEXT NOT NULL,             -- e.g. 'ollama:qwen3.5:9b'
  prompt_version TEXT NOT NULL,
  data_json      TEXT NOT NULL,             -- validated DescriptionV1 (English)
  caption        TEXT NOT NULL,             -- English caption
  people_count   INTEGER,
  created_at     INTEGER NOT NULL
);

CREATE TABLE description_i18n (
  photo_id   INTEGER NOT NULL REFERENCES photos(id) ON DELETE CASCADE,
  lang       TEXT NOT NULL,                 -- 'pl', ...  ('en' lives in descriptions)
  caption    TEXT NOT NULL,
  tags_json  TEXT NOT NULL,
  model_id   TEXT NOT NULL,
  source_at  INTEGER NOT NULL,              -- descriptions.created_at it was translated from
  created_at INTEGER NOT NULL,
  PRIMARY KEY(photo_id, lang)
);
