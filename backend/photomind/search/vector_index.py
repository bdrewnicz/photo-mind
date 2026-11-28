"""In-memory exact vector index backed by the `image_embeddings` table (fp16 BLOBs).

At 200k x 768 the in-memory fp32 matrix is ~600 MB and a full scan is one GEMV
(~20 ms); filters are applied as a mask over the scores. SQLite stays the source
of truth, so the index can always be rebuilt.
"""

from __future__ import annotations

import sqlite3
import threading

import numpy as np


def to_blob(v: np.ndarray) -> bytes:
    return np.asarray(v, dtype="<f2").tobytes()


def from_blob(b: bytes, dim: int) -> np.ndarray:
    return np.frombuffer(b, dtype="<f2", count=dim)


def ensure_model_row(conn: sqlite3.Connection, model_id: str, kind: str, dim: int) -> int:
    row = conn.execute("SELECT id FROM embedding_models WHERE model_id=?", (model_id,)).fetchone()
    if row:
        return int(row[0])
    cur = conn.execute(
        "INSERT INTO embedding_models(model_id, kind, dim, is_active) VALUES (?,?,?,1)",
        (model_id, kind, dim),
    )
    return int(cur.lastrowid or 0)


class VectorIndex:
    """Exact cosine search. fp16 on disk, fp32 in memory: NumPy has no fast fp16 GEMV, and
    scoring every row then masking is faster than gathering candidate rows."""

    def __init__(self, dim: int) -> None:
        self.dim = dim
        self._lock = threading.RLock()
        self._ids = np.zeros(0, dtype=np.int64)
        self._mat = np.zeros((0, dim), dtype=np.float32)
        self._pos: dict[int, int] = {}
        self._sorted_ids = np.zeros(0, dtype=np.int64)
        self._sorted_pos = np.zeros(0, dtype=np.int64)
        self._pending_ids: list[int] = []
        self._pending_vecs: list[np.ndarray] = []

    def __len__(self) -> int:
        with self._lock:
            return len(self._ids) + len(self._pending_ids)

    def load(self, conn: sqlite3.Connection, model_row: int) -> None:
        rows = conn.execute(
            "SELECT photo_id, vec FROM image_embeddings WHERE model=? ORDER BY photo_id", (model_row,)
        ).fetchall()
        ids = np.fromiter((r[0] for r in rows), dtype=np.int64, count=len(rows))
        mat = np.empty((len(rows), self.dim), dtype=np.float32)
        for i, r in enumerate(rows):
            mat[i] = from_blob(r[1], self.dim)
        with self._lock:
            self._ids, self._mat = ids, mat
            self._pos = {int(p): i for i, p in enumerate(ids)}
            self._pending_ids, self._pending_vecs = [], []
            self._reindex()

    def add(self, ids: list[int], vecs: np.ndarray) -> None:
        with self._lock:
            for pid, v in zip(ids, vecs, strict=True):
                if pid in self._pos:
                    self._mat[self._pos[pid]] = v
                else:
                    self._pending_ids.append(pid)
                    self._pending_vecs.append(np.asarray(v, dtype=np.float32))

    def _reindex(self) -> None:
        order = np.argsort(self._ids, kind="stable")
        self._sorted_ids = self._ids[order]
        self._sorted_pos = order

    def _compact(self) -> None:
        if not self._pending_ids:
            return
        start = len(self._ids)
        self._ids = np.concatenate([self._ids, np.array(self._pending_ids, dtype=np.int64)])
        self._mat = np.vstack([self._mat, np.stack(self._pending_vecs)])
        for i, pid in enumerate(self._pending_ids):
            self._pos[pid] = start + i
        self._pending_ids, self._pending_vecs = [], []
        self._reindex()

    def _positions(self, candidates: np.ndarray) -> np.ndarray:
        if len(self._sorted_ids) == 0 or len(candidates) == 0:
            return np.zeros(0, dtype=np.int64)
        at = np.searchsorted(self._sorted_ids, candidates)
        at = np.clip(at, 0, len(self._sorted_ids) - 1)
        hit = self._sorted_ids[at] == candidates
        return self._sorted_pos[at[hit]]

    def get(self, photo_id: int) -> np.ndarray | None:
        with self._lock:
            self._compact()
            i = self._pos.get(photo_id)
            return None if i is None else self._mat[i].copy()

    def scores(self, q: np.ndarray, candidates: np.ndarray | None) -> tuple[np.ndarray, np.ndarray]:
        """Unsorted (photo_ids, cosine scores) for all allowed photos."""
        with self._lock:
            self._compact()
            if len(self._ids) == 0:
                return np.zeros(0, dtype=np.int64), np.zeros(0, dtype=np.float32)
            all_scores = self._mat @ np.asarray(q, dtype=np.float32)
            if candidates is None:
                return self._ids, all_scores
            pos = self._positions(np.asarray(candidates, dtype=np.int64))
            return self._ids[pos], all_scores[pos]

    def search(
        self, q: np.ndarray, candidates: np.ndarray | None, min_score: float, limit: int
    ) -> tuple[np.ndarray, np.ndarray]:
        """Return (photo_ids, scores) sorted by score desc. `candidates`: allowed photo ids."""
        ids, scores = self.scores(q, candidates)
        keep = scores >= min_score
        ids, scores = ids[keep], scores[keep]
        if len(scores) > limit:
            top = np.argpartition(-scores, limit - 1)[:limit]
            ids, scores = ids[top], scores[top]
        order = np.argsort(-scores, kind="stable")
        return ids[order], scores[order]
