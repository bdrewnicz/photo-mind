# Search Engine

Goal: turn a natural-language query (Polish or English) into cheap, indexed operations. **No LLM or VLM ever looks at photos at query time.** Target latency at 200k photos: p95 < 300 ms (≤ 800 ms with the optional LLM parser).

## 1. Pipeline overview

```mermaid
flowchart LR
  Q[User query] --> N[Normalise<br/>lowercase, strip diacritics copy,<br/>detect lang]
  N --> R[Rule parser<br/>dates, seasons, holidays,<br/>counts, people names, places]
  R --> L{Residual ambiguity?<br/>LLM parser enabled?}
  L -- yes --> LLM[Local LLM → QueryPlan JSON<br/>constrained schema]
  L -- no --> P
  LLM --> P[QueryPlan<br/>validated + merged]
  P --> F[Filter stage<br/>SQL → candidate set]
  F --> RET[Retrievers in parallel<br/>SigLIP KNN · Desc KNN · FTS5]
  RET --> FU[Fusion<br/>weighted RRF + boosts]
  FU --> EX[Explanations]
  EX --> UI[Result grid]
```

## 2. QueryPlan

```json
{
  "semantic_text": "at the beach",            // what remains for vector/FTS search
  "semantic_text_en": "at the beach",          // optional EN rendering for FTS on EN descriptions
  "persons": [{"person_id": 12, "name": "John", "matched_from": "johna"}],
  "person_mode": "all",                         // all | any
  "exclude_persons": [],
  "include_me": true,
  "date": {"from": null, "to": null, "months": [6,7,8], "years": null, "holiday": null},
  "place": {"place_ids": [], "text": null, "near": null},
  "people_count": {"min": null, "max": null},
  "camera": null,
  "tags": [],
  "folder_root_ids": [],
  "negations": ["snow"],
  "sort": "relevance",                          // relevance | date_desc | date_asc
  "unparsed": []                                // tokens neither parser could explain
}
```

UI filter chips map to the same fields. When the user edits chips, the plan is edited directly, without re-parsing.

## 3. Query understanding

### 3.1 Rule parser (always on, deterministic, < 5 ms)

| Signal | Examples (EN / PL) | Output |
|---|---|---|
| Person names | "John", "Johna", "z Anną", "with Alex and Sarah" | `persons` via fuzzy match against `people.name` + `person_aliases`; Polish declension handled by stemming lists + edit distance ≤ 2 on stems; ambiguous → candidate chips |
| Me | "me", "I", "my", "ja", "mnie", "mną", "moje" | `include_me=true` → resolves to the `is_me` person |
| Together | "together", "razem", "X and Y" | `person_mode=all` |
| Dates | "2023", "last summer", "in July 2021", "zeszłej zimy", "w 2019", "between March and May" | date range / months |
| Seasons | summer/lato, winter/zima… | months, hemisphere-aware from photo GPS latitude, falling back to a locale setting |
| Holidays | Christmas/Boże Narodzenie/Wigilia, New Year/Sylwester, Easter/Wielkanoc (computed per year) | a date window as a **soft** boost + the semantic text kept ("christmas") |
| Counts | "three or more people", "co najmniej 3 osoby", "alone/sam", "group photo" | `people_count` |
| Places | names matching `places` (city, country, PL alternates) | `place_ids` |
| Negation | "without snow", "bez śniegu", "not at night" | `negations` |
| Camera | "taken with iPhone", "Canon" | `camera` |

The text matched by structured filters is removed from `semantic_text`. Everything else is passed on as `semantic_text`. Example: "photos of John at the beach in summer" → `persons=[John]`, `months=6–8`, `semantic_text="at the beach"`.

### 3.2 Optional LLM parser

- Used when the rule parser leaves meaningful `unparsed` tokens, the query is long or complex, or the user enables "smart parsing".
- Runs a small local text model via Ollama (e.g. Qwen3.5-2B/4B, the same family already pulled for the VLM, so there is no extra download) with structured output = the QueryPlan schema. The prompt includes the list of known person names and aliases (names only, local).
- The output is **validated and merged**: person names must resolve to existing people, and dates must parse. The rule parser wins on conflicts because it is deterministic.
- Timeout is 1.5 s. On timeout or error, the rule plan is used and the search runs anyway.
- The LLM never sees photos or descriptions at query time.

## 4. Filter stage (hard constraints)

Builds one SQL query producing the candidate photo IDs:

```sql
SELECT p.id FROM photos p
JOIN photo_metadata m ON m.photo_id = p.id
WHERE p.status = 'active'
  AND (:from IS NULL OR p.taken_at >= :from) AND (:to IS NULL OR p.taken_at < :to)
  AND (:months IS NULL OR CAST(strftime('%m', p.taken_at/1000 + p.taken_offset*60, 'unixepoch') AS INT) IN (...))
  AND (:min_people IS NULL OR p.face_count >= :min_people)
  AND p.id IN (SELECT photo_id FROM photo_people WHERE person_id IN (:A,:B)
               GROUP BY photo_id HAVING COUNT(DISTINCT person_id) = :n_required)
  AND (:place IS NULL OR m.place_id IN (...))
  ...
```

- People, explicit dates, places, camera and folder are **hard filters**.
- Seasons inferred from words, and holidays, are **soft**: they add a ranking boost and become hard only if the user pins the chip. Many photos lack correct EXIF dates, and "Christmas" photos can be recognised visually.
- The candidate set size `|C|` decides the retrieval strategy below.

## 5. Retrieval

All retrievers run concurrently (thread pool; SQLite readers are concurrent in WAL).

| Retriever | Query encoding | Index | Strength |
|---|---|---|---|
| **Visual** | SigLIP2 text tower (multilingual) on `semantic_text`; prompt-ensembled: "a photo of {q}" | `vec_image` | Objects, scenes, colours, style; works without descriptions; PL directly |
| **Description semantic** | e5 `query: {q}` | `vec_desc` | Attributes, relations, counts, actions ("woman wearing sunglasses near the sea") |
| **Lexical** | FTS5 MATCH on `semantic_text` (+ `semantic_text_en` if produced) with BM25 and prefix matching | `fts_photos` | Exact terms, visible text, place and person names, rare words |

**Filtered KNN strategy:**
- `|C|` small (≤ 20k): exact KNN restricted to candidates (`vec0` with `photo_id IN (...)`, or loading the candidate vectors into NumPy for a dot product, which takes ~5 ms for 20k).
- `|C|` large or no filter: global KNN with over-fetch (k' = 4k … 1000), then intersect with the filter. If too few results remain, widen k' adaptively.
- **Person-only query** (no `semantic_text`): skip the vector stages and sort by date.

**Relevance floor:** SigLIP's sigmoid score (`logit_scale * cos + logit_bias`) gives a calibrated probability-like value. Results below a floor are dropped, so "red sports car" doesn't return 1,000 random photos. The floor is tuned on the golden set.

**Negations:** apply a penalty when `cos(image, neg_text)` exceeds a threshold, and exclude FTS matches of the negated term.

## 6. Fusion and ranking

**Weighted Reciprocal Rank Fusion:**

```
score(p) = Σ_r  w_r / (k + rank_r(p))        k = 60
         + β_season · season_match(p)
         + β_holiday · in_window(p)
         + β_people · face_count_match(p)
         + β_fav · user_rating(p)
```

Default weights before tuning: `w_visual = 1.0`, `w_desc = 1.0` (0 if no description exists), `w_fts = 0.7`.

- **Coverage-aware:** photos without a VLM description are not penalised. For them, `w_visual` is renormalised so early in indexing the ranking is effectively visual-only.
- Weights are stored in settings and tuned by the offline evaluation harness (see [TESTING_STRATEGY.md](TESTING_STRATEGY.md)).
- Optional (L): rerank the top 100 by cross-checking VLM JSON fields, e.g. `people.count`, `expression == smiling` for "everyone is smiling", colour + object pairs for "red car".

## 7. Explanations

Each result carries signals used by the UI tooltip or details panel:

```json
{"photo_id": 123, "score": 0.081,
 "why": [
   {"type": "person", "text": "John"},
   {"type": "date", "text": "July 2022 (summer)"},
   {"type": "visual", "text": "strong visual match", "value": 0.71},
   {"type": "description", "text": "…walking on a sandy beach at sunset…"},
   {"type": "keyword", "text": "beach"}]}
```

The description snippet comes from FTS5 `snippet()` or from the description sentence with the highest similarity.

## 8. Worked examples

**"Find pictures of John at the beach in summer"**
1. Rules: `John` → person 12; `summer` → months 6–8 (soft, hemisphere N); `semantic_text = "at the beach"`.
2. Filter: `photo_people` contains 12 → 1,840 candidates.
3. Visual KNN restricted to the candidates, plus description KNN, plus FTS for "beach".
4. RRF + summer boost → top results, each explained.

**"Zdjęcia z Alexem i Sarą razem na plaży"**
1. Normalise. "Alexem" → stem "alex" → person Alex; "Sarą" → "sara" → Sarah (alias match). "razem" → `person_mode=all`. Semantic text: "na plaży".
2. Visual: the SigLIP2 multilingual text tower encodes "na plaży" directly. Description: e5 is cross-lingual. FTS: an EN rendering ("on the beach") is used only if the LLM parser produced one; otherwise FTS gets a low weight for non-EN text.

**"Photos from Christmas where everyone is smiling"**
- Holiday window Dec 20 – Jan 6 (soft) + semantic "christmas, everyone smiling".
- `people_count.min = 2` is inferred from "everyone" (soft).
- Description retrieval carries most of the signal (`expression: smiling`). An optional rerank checks that all `persons[].expression == "smiling"`.

**"Photos with three or more people"** → pure filter `face_count >= 3`, sorted by date. Photos with low face counts but `descriptions.people_count >= 3` are included as a fallback.

**"A dog sleeping on a sofa"** → no filters. Visual + description retrieval dominate.

**"Pictures where I am wearing a blue shirt"** → `include_me` → filter by the Me person. Semantic "wearing a blue shirt". Description KNN on `persons[].clothing`. (L: person-crop embeddings make the "who wears what" attribution precise.)

## 9. Performance budget (200k photos)

| Step | Budget |
|---|---|
| Rule parse | 5 ms |
| LLM parse (optional, warm) | 300–800 ms |
| SigLIP2 + e5 text encode (GPU warm / CPU) | 10 / 60 ms |
| SQL filter | 10–50 ms |
| Vector KNN (int8 brute force, global) | 30–80 ms |
| FTS5 | 5–20 ms |
| Fusion + explanation + page 1 metadata | 10 ms |
| **Total without LLM** | **~100–250 ms** |

Caching: an LRU cache of query-text embeddings, plus a result-ID cache keyed by the plan hash for paging.

## 10. Future improvements

- "More like this" / image-to-image search using `vec_image`.
- Relevance feedback: thumbs up or down re-weights results in the session.
- Person-crop and region embeddings for attribute–person binding.
- Saved searches and smart albums.
- ANN index (sqlite-vec DiskANN, or usearch) if libraries grow past ~1M photos.
