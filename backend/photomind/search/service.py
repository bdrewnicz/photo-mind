"""Semantic search (M2): SigLIP 2 text->image KNN over the in-memory index + SQL filters.

Ranking/thresholds:
- absolute floor on cosine similarity (drop clearly unrelated photos), plus
- a relative cut-off below the best match, so "red sports car" returns the cars and not
  the whole library. Both are tunable via the evaluation harness (tools/eval).
"""

from __future__ import annotations

import logging
import sqlite3
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from photomind.core.paths import DataPaths
from photomind.db.connection import connect
from photomind.models.manager import ModelManager
from photomind.models.manifest import DEFAULT_IMAGE_TEXT, MODELS
from photomind.models.runtime import Device
from photomind.models.siglip import SiglipImageEncoder, SiglipTextEncoder, match_probability
from photomind.search.filters import PersonMode, people_clause
from photomind.search.vector_index import VectorIndex, ensure_model_row

log = logging.getLogger(__name__)

ABS_FLOOR = 0.05
# Adaptive cut-off: keep photos scoring above median + SPREAD_BETA * (top - median) of this
# query's score distribution. Works for narrow ("airplane") and broad ("woman wearing
# glasses") queries, and for Polish, whose scores are lower and flatter than English.
# Tuned with tools/eval/lang_parity.py (see docs/eval/history.md).
SPREAD_BETA = 0.35
# Within the kept results, a score gap of at least ELBOW_FRAC * (top - median) splits
# "best matches" from "other possible matches" (nothing is hidden). Fixes queries like
# "selfie in the car" in a library of selfies: car selfies stand apart, other selfies follow.
ELBOW_FRAC = 0.2
SIMILAR_FLOOR = 0.35
MAX_RESULTS = 2000


def best_count(sorted_scores: np.ndarray, median: float) -> int:
    """Index of the clearest gap in descending scores, if it is significant."""
    n = len(sorted_scores)
    if n < 3:
        return n
    gaps = sorted_scores[:-1] - sorted_scores[1:]
    k = int(np.argmax(gaps))
    return k + 1 if gaps[k] >= ELBOW_FRAC * (float(sorted_scores[0]) - median) else n


@dataclass
class Filters:
    date_from: int | None = None
    date_to: int | None = None
    root_id: int | None = None
    person_ids: list[int] = field(default_factory=list)
    person_mode: PersonMode = "all"
    min_people: int | None = None

    def key(self) -> tuple[object, ...]:
        return (
            self.date_from,
            self.date_to,
            self.root_id,
            tuple(sorted(self.person_ids)),
            self.person_mode,
            self.min_people,
        )


@dataclass
class Hit:
    photo_id: int
    score: float
    probability: float
    best: bool = True  # above the clearest score gap ("Best matches" vs "Other matches")


class AIService:
    """Owns the image-text model (lazy), the vector index and search."""

    def __init__(self, paths: DataPaths, device: Device = "auto") -> None:
        self.paths = paths
        self.device: Device = device
        self.models = ModelManager(paths.models)
        self.model_id = DEFAULT_IMAGE_TEXT
        spec = MODELS[self.model_id]
        self.dim = int(spec.params["dim"])  # type: ignore[arg-type]
        self.index = VectorIndex(self.dim)
        self._model_row: int | None = None
        self._image_enc: SiglipImageEncoder | None = None
        self._text_enc: SiglipTextEncoder | None = None
        self._index_loaded = False
        self._lock = threading.Lock()
        self._cache: OrderedDict[tuple[object, ...], list[Hit]] = OrderedDict()

    # ----- model lifecycle -----
    @property
    def model_dir(self) -> Path:
        return self.models.model_dir(self.model_id)

    def ready(self) -> bool:
        return self.models.is_installed(self.model_id)

    def model_row(self, conn: sqlite3.Connection) -> int:
        if self._model_row is None:
            self._model_row = ensure_model_row(conn, self.model_id, "image", self.dim)
        return self._model_row

    def image_encoder(self) -> SiglipImageEncoder:
        with self._lock:
            if self._image_enc is None:
                self._image_enc = SiglipImageEncoder(self.model_dir, device=self.device)
            return self._image_enc

    def text_encoder(self) -> SiglipTextEncoder:
        with self._lock:
            if self._text_enc is None:
                self._text_enc = SiglipTextEncoder(self.model_dir)
            return self._text_enc

    def ensure_index(self) -> None:
        with self._lock:
            if self._index_loaded:
                return
            conn = connect(self.paths.db)
            try:
                self.index.load(conn, self.model_row(conn))
            finally:
                conn.close()
            self._index_loaded = True
            log.info("vector index loaded: %d photos", len(self.index))

    def on_embedded(self, ids: list[int], vecs: np.ndarray) -> None:
        if self._index_loaded and ids:
            self.index.add(ids, vecs)
        self._cache.clear()

    def invalidate(self) -> None:
        self._cache.clear()

    # ----- search -----
    def _candidates(self, conn: sqlite3.Connection, f: Filters) -> np.ndarray:
        where = ["p.status='active'"]
        args: list[object] = []
        if f.date_from is not None:
            where.append("p.sort_ts >= ?")
            args.append(f.date_from)
        if f.date_to is not None:
            where.append("p.sort_ts < ?")
            args.append(f.date_to)
        if f.root_id is not None:
            where.append(
                "EXISTS (SELECT 1 FROM files fl WHERE fl.photo_id=p.id AND fl.root_id=? "
                "AND fl.status='present')"
            )
            args.append(f.root_id)
        if f.person_ids:
            sql, a = people_clause(f.person_ids, f.person_mode)
            where.append(sql)
            args += a
        if f.min_people is not None:
            where.append("p.face_count >= ?")
            args.append(f.min_people)
        rows = conn.execute(f"SELECT p.id FROM photos p WHERE {' AND '.join(where)}", args).fetchall()
        return np.fromiter((r[0] for r in rows), dtype=np.int64, count=len(rows))

    def _rank(self, q: np.ndarray, cands: np.ndarray, floor: float, adaptive: bool) -> list[Hit]:
        med = None
        if adaptive:
            _, all_scores = self.index.scores(q, cands)
            if len(all_scores):
                med = float(np.median(all_scores))
                floor = max(floor, med + SPREAD_BETA * (float(all_scores.max()) - med))
        ids, scores = self.index.search(q, cands, floor, MAX_RESULTS)
        probs = match_probability(scores)
        n_best = best_count(scores, med) if med is not None else len(scores)
        return [
            Hit(int(i), float(s), float(p), k < n_best)
            for k, (i, s, p) in enumerate(zip(ids, scores, probs, strict=True))
        ]

    def browse(self, conn: sqlite3.Connection, f: Filters) -> list[Hit]:
        """Filter-only search (e.g. "photos of Anna"): newest first, no model needed."""
        cands = self._candidates(conn, f)
        if len(cands) == 0:
            return []
        ids = cands.tolist()
        rows = (
            conn.execute(
                f"SELECT id FROM photos WHERE id IN ({','.join('?' * len(ids))}) ORDER BY sort_ts DESC, id DESC",
                ids,
            ).fetchall()
            if len(ids) <= 30_000
            else [(i,) for i in ids]
        )
        return [Hit(int(r[0]), 0.0, 1.0) for r in rows]

    def search(self, conn: sqlite3.Connection, query: str, f: Filters) -> tuple[list[Hit], int]:
        key = ("q", query.strip().lower(), *f.key())
        t0 = time.perf_counter()
        hits = self._cache.get(key)
        if hits is None:
            self.ensure_index()
            q = self.text_encoder().encode_query(query)
            hits = self._rank(q, self._candidates(conn, f), ABS_FLOOR, adaptive=True)
            self._remember(key, hits)
        ms = int((time.perf_counter() - t0) * 1000)
        return hits, ms

    def similar(self, conn: sqlite3.Connection, photo_id: int, f: Filters) -> list[Hit] | None:
        self.ensure_index()
        v = self.index.get(photo_id)
        if v is None:
            return None
        hits = self._rank(
            v / max(float(np.linalg.norm(v)), 1e-12), self._candidates(conn, f), SIMILAR_FLOOR, adaptive=False
        )
        return [h for h in hits if h.photo_id != photo_id]

    def _remember(self, key: tuple[object, ...], hits: list[Hit]) -> None:
        self._cache[key] = hits
        self._cache.move_to_end(key)
        while len(self._cache) > 32:
            self._cache.popitem(last=False)
