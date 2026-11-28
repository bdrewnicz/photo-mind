# Evaluation history

Aggregate metrics only. Evaluation photos and labels stay on the owner's machine.

## 2026-11-28 — Polish vs English search parity (`tools/eval/lang_parity.py`)

Library: 80 personal test photos. 20 EN/PL query pairs; the reference is the English query's ranking (fp32 text tower).

| Text tower / prompt | PL top-5 overlap with EN | Spearman ρ |
|---|---|---|
| int8, `{q}` + `a photo of {q}` (previous default) | 0.52 | 0.60 |
| int8, no template | 0.44 | 0.56 |
| int8, Polish template | 0.48 | 0.59 |
| **fp16, `{q}` + `a photo of {q}` (new default)** | **0.63** | **0.74** |
| fp32, same | 0.63 | 0.74 |

The int8 text tower mainly hurt non-English queries. fp16 equals fp32 at half the size, with ~60 ms per query on CPU.

**Result cut-off.** The old rule kept photos within 0.07 of the top score. Polish scores are lower and flatter, so "samolot" returned 64 of 80 photos ("plane": 5). The new rule keeps photos above `median + 0.35 × (top − median)` of the query's own score distribution:

| Rule | PL avg results | PL max | PL∩EN recall | precision | broad EN queries (counts) |
|---|---|---|---|---|---|
| top − 0.07 (old) | 17.6 | 64 | 0.66 | 0.79 | 19 / 47 / 14 |
| z-score ≥ 1.5 | 6.2 | 9 | 0.67 | 0.64 | (caps broad queries) |
| **spread β = 0.35 (new)** | 8.4 | 21 | 0.63 | 0.81 | 17 / 15 / 14 |

End to end with the real service (fp16 + spread): mean PL/EN top-5 overlap is **0.71**, and result counts are comparable in both languages. Remaining weak cases: ambiguous words ("łódź" is also a city) and some scene words ("zachód słońca"). Further gains would need local PL→EN query translation or the larger SigLIP 2 So400m model.

## 2026-11-28 — "Best matches" split for compositional queries

"selfie in the car" on a library of mostly selfies: SigLIP ranked the 4 car selfies first (cosine ≈ 0.14), but every other selfie also scored well (≈ 0.09–0.10) on the "selfie" part of the query, so 16 results were shown with no visible distinction.

A hard cut at the largest score gap fixed this query but cut good queries ("sunset", "a man with a beard", "noc") to a single result. So results are now **split, not cut**: a gap ≥ 0.2 × (top − median) separates "Best matches" from "Other possible matches".

| Query | Before | After |
|---|---|---|
| selfie in the car | 16 mixed | 4 best (all car selfies) + 12 other |
| selfie w samochodzie | 17 mixed | 5 best (4 car selfies + 1 screenshot) + 12 other |

The real fix for "X in/with Y" queries is M4: VLM descriptions plus hybrid text search.
