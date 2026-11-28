"""Vector index + search service with a deterministic fake encoder (no model download)."""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path
from typing import ClassVar

import numpy as np
import pytest

from photomind.core.paths import DataPaths
from photomind.db.connection import transaction
from photomind.jobs import queue
from photomind.pipeline.stages import embed_image
from photomind.scanner.scan import scan_root
from photomind.search.service import AIService, Filters
from photomind.search.vector_index import VectorIndex
from tests.conftest import add_root, drain_ingest

DIM = 768


def unit(v: np.ndarray) -> np.ndarray:
    return v / np.linalg.norm(v)


def test_vector_index_filters_and_order() -> None:
    rng = np.random.default_rng(0)
    idx = VectorIndex(DIM)
    vecs = np.stack([unit(rng.normal(size=DIM)) for _ in range(100)]).astype(np.float32)
    idx.add(list(range(1, 101)), vecs)
    q = vecs[41]  # photo 42
    ids, scores = idx.search(q, None, -1.0, 5)
    assert ids[0] == 42 and scores[0] == pytest.approx(1.0, abs=1e-2)
    assert list(scores) == sorted(scores, reverse=True)
    ids, _ = idx.search(q, np.array([1, 2, 3, 999]), -1.0, 10)
    assert set(ids) <= {1, 2, 3}
    ids, _ = idx.search(q, None, 0.9, 10)
    assert list(ids) == [42]
    # update in place
    idx.add([42], -vecs[41:42])
    ids, _ = idx.search(q, None, 0.9, 10)
    assert 42 not in ids


def test_vector_index_scales(benchmark_n: int = 200_000) -> None:
    rng = np.random.default_rng(1)
    idx = VectorIndex(DIM)
    idx.add(list(range(benchmark_n)), rng.standard_normal((benchmark_n, DIM), dtype=np.float32) / 28)
    q = unit(rng.normal(size=DIM)).astype(np.float32)
    idx.search(q, None, -1, 200)  # compact
    t = time.perf_counter()
    for _ in range(5):
        idx.search(q, None, -1, 200)
    per_query_ms = (time.perf_counter() - t) / 5 * 1000
    assert per_query_ms < 150, per_query_ms
    # filtered search over half the library
    t = time.perf_counter()
    idx.search(q, np.arange(0, benchmark_n, 2), -1, 200)
    assert (time.perf_counter() - t) * 1000 < 150


class FakeImageEncoder:
    """Colour-coded 'embedding': mean RGB projected into a fixed random basis."""

    provider = "fake"

    def __init__(self) -> None:
        self.basis = np.random.default_rng(7).normal(size=(3, DIM)).astype(np.float32)

    def preprocess(self, img):  # type: ignore[no-untyped-def]
        a = np.asarray(img.convert("RGB").resize((8, 8)), dtype=np.float32) / 255.0
        return a.reshape(-1, 3).mean(axis=0)

    def encode(self, batch: np.ndarray) -> np.ndarray:
        v = (batch - 0.4) @ self.basis
        return v / np.linalg.norm(v, axis=1, keepdims=True)


class FakeTextEncoder:
    COLORS: ClassVar[dict[str, tuple[float, float, float]]] = {
        "red": (0.8, 0.12, 0.12),
        "czerwony": (0.8, 0.12, 0.12),
        "green": (0.12, 0.78, 0.12),
    }

    def __init__(self, img: FakeImageEncoder) -> None:
        self.img = img

    def encode_query(self, q: str) -> np.ndarray:
        rgb = np.array(self.COLORS[q.split()[0]], dtype=np.float32)
        return self.img.encode(rgb[None])[0]


@pytest.fixture
def ai(paths: DataPaths, monkeypatch: pytest.MonkeyPatch) -> AIService:
    svc = AIService(paths)
    img = FakeImageEncoder()
    monkeypatch.setattr(svc, "ready", lambda: True)
    monkeypatch.setattr(svc, "image_encoder", lambda: img)
    monkeypatch.setattr(svc, "text_encoder", lambda: FakeTextEncoder(img))
    return svc


def _embed_all(conn: sqlite3.Connection, paths: DataPaths, ai: AIService) -> int:
    n = 0
    while True:
        with transaction(conn):
            jobs = queue.claim(conn, "embed_image", 8, "t")
        if not jobs:
            return n
        ids, vecs = embed_image.run_batch(
            conn, paths, ai.image_encoder(), ai.model_row(conn), ai.model_id, jobs
        )
        ai.on_embedded(ids, vecs)
        n += len(ids)


def test_search_end_to_end_with_fake_model(
    conn: sqlite3.Connection, paths: DataPaths, library: Path, ai: AIService
) -> None:
    root_id = add_root(conn, library)
    scan_root(conn, root_id)
    drain_ingest(conn, paths)
    assert _embed_all(conn, paths, ai) == 6  # embed jobs were queued by ingest
    assert (
        conn.execute(
            "SELECT COUNT(*) FROM stage_status WHERE stage='embed_image' AND state='done'"
        ).fetchone()[0]
        == 6
    )

    hits, _ = ai.search(conn, "red car", Filters())
    red_pid = conn.execute("SELECT photo_id FROM files WHERE rel_path='2023/IMG_0001.jpg'").fetchone()[0]
    assert hits and hits[0].photo_id == red_pid
    # Polish query hits the same photo (fake encoder maps both words to red)
    hits_pl, _ = ai.search(conn, "czerwony samochód", Filters())
    assert hits_pl[0].photo_id == red_pid

    # date filter excludes it (taken 2023-07-14)
    july = 1689292800000  # 2023-07-14T00:00Z
    hits_f, _ = ai.search(conn, "red", Filters(date_from=july + 86_400_000 * 2))
    assert red_pid not in [h.photo_id for h in hits_f]

    # index reload from SQLite reproduces results
    ai2 = AIService(paths)
    ai2.text_encoder = ai.text_encoder  # type: ignore[method-assign]
    hits2, _ = ai2.search(conn, "red", Filters())
    assert hits2[0].photo_id == red_pid

    # similar photos: the duplicate content is one photo, so nearest is a different photo
    sim = ai.similar(conn, red_pid, Filters())
    assert sim is not None and red_pid not in [h.photo_id for h in sim]


def test_enqueue_missing_backfills(conn: sqlite3.Connection, paths: DataPaths, library: Path) -> None:
    root_id = add_root(conn, library)
    scan_root(conn, root_id)
    drain_ingest(conn, paths)
    conn.execute("DELETE FROM jobs WHERE stage='embed_image'")
    assert embed_image.enqueue_missing(conn, "siglip2-b16-256") == 6
    assert embed_image.enqueue_missing(conn, "siglip2-b16-256") == 0  # already queued


def test_best_count_splits_at_clear_gap() -> None:
    from photomind.search.service import best_count

    # four clearly better results, then a cluster of similar ones
    s = np.array([0.144, 0.142, 0.139, 0.139, 0.096, 0.092, 0.092, 0.091, 0.090])
    assert best_count(s, median=0.045) == 4
    # smooth decline: no split
    s2 = np.linspace(0.12, 0.09, 12)
    assert best_count(s2, median=0.05) == 12
    assert best_count(np.array([0.2, 0.1]), median=0.0) == 2
