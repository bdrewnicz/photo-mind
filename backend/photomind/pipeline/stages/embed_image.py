"""`embed_image` GPU stage: SigLIP 2 vectors from the 1024 px preview (never the original)."""

from __future__ import annotations

import sqlite3

import numpy as np
from PIL import Image

from photomind.core.paths import DataPaths
from photomind.core.timeutil import now_ms
from photomind.db.connection import transaction
from photomind.jobs import queue
from photomind.models.siglip import SiglipImageEncoder
from photomind.search.vector_index import to_blob

NAME = "embed_image"
VERSION = "1"
BATCH = 32


def stage_version(model_id: str) -> str:
    return f"{VERSION}:{model_id}"


def enqueue_missing(conn: sqlite3.Connection, model_id: str) -> int:
    """Queue every active photo without a current embedding (backfill after model install)."""
    ver = stage_version(model_id)
    t = now_ms()
    cur = conn.execute(
        """INSERT INTO jobs(stage, photo_id, state, priority, attempts, created_at, updated_at)
           SELECT 'embed_image', p.id, 'queued', 100, 0, ?, ? FROM photos p
           WHERE p.status='active' AND NOT EXISTS (
             SELECT 1 FROM stage_status s WHERE s.photo_id=p.id AND s.stage='embed_image'
               AND s.stage_version=? AND s.state='done')
           ON CONFLICT(stage, photo_id) WHERE photo_id IS NOT NULL DO UPDATE SET
             state='queued', attempts=0, error=NULL, updated_at=excluded.updated_at
             WHERE jobs.state NOT IN ('queued','leased')""",
        (t, t, ver),
    )
    return cur.rowcount


def run_batch(
    conn: sqlite3.Connection,
    paths: DataPaths,
    encoder: SiglipImageEncoder,
    model_row: int,
    model_id: str,
    jobs: list[queue.Job],
) -> tuple[list[int], np.ndarray]:
    """Embed a batch and persist it. Returns (photo_ids, vectors) of the successes."""
    ver = stage_version(model_id)
    ok_jobs: list[queue.Job] = []
    arrays: list[np.ndarray] = []
    failures: list[tuple[queue.Job, str]] = []
    for job in jobs:
        row = conn.execute("SELECT content_hash FROM photos WHERE id=?", (job.photo_id,)).fetchone()
        if row is None:
            failures.append((job, "photo gone"))
            continue
        p = paths.thumb_path(row[0].hex(), 1024)
        try:
            with Image.open(p) as im:
                arrays.append(encoder.preprocess(im))
            ok_jobs.append(job)
        except OSError as e:
            failures.append((job, f"thumbnail unreadable: {e}"))

    vecs = encoder.encode(np.stack(arrays)) if arrays else np.zeros((0, 0), dtype=np.float32)
    t = now_ms()
    with transaction(conn):
        for job, err in failures:
            if err == "photo gone":
                queue.complete(conn, job.id)
            else:
                queue.fail(conn, job, err, retryable=False)
        for job, v in zip(ok_jobs, vecs, strict=True):
            conn.execute(
                "INSERT OR REPLACE INTO image_embeddings(photo_id, model, vec) VALUES (?,?,?)",
                (job.photo_id, model_row, to_blob(v)),
            )
            conn.execute(
                "INSERT OR REPLACE INTO stage_status(photo_id, stage, stage_version, state, updated_at) "
                "VALUES (?, 'embed_image', ?, 'done', ?)",
                (job.photo_id, ver, t),
            )
            queue.complete(conn, job.id)
    return [int(j.photo_id or 0) for j in ok_jobs], vecs
