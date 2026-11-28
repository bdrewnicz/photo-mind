"""`faces` GPU stage: detect + embed faces on the 1024 px preview.

Re-running on a photo (new backend, new stage version) replaces its faces but carries
user decisions (assignments, confirmed / ignored / not-a-face) over to the new faces
by bounding-box overlap, so a backend switch never loses curated identities.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from dataclasses import dataclass

import numpy as np
from PIL import Image

from photomind.core.paths import DataPaths
from photomind.core.timeutil import now_ms
from photomind.db.connection import transaction
from photomind.faces.backends import DetectedFace, FaceBackend
from photomind.faces.quality import is_clusterable
from photomind.jobs import queue
from photomind.media.thumbs import atomic_save

log = logging.getLogger(__name__)

NAME = "faces"
VERSION = "1"
BATCH = 16
CROP_SIZE = 160
IOU_CARRY = 0.5


def stage_version(model_id: str) -> str:
    return f"{VERSION}:{model_id}"


def enqueue_missing(conn: sqlite3.Connection, model_id: str) -> int:
    ver = stage_version(model_id)
    t = now_ms()
    cur = conn.execute(
        """INSERT INTO jobs(stage, photo_id, state, priority, attempts, created_at, updated_at)
           SELECT 'faces', p.id, 'queued', 100, 0, ?, ? FROM photos p
           WHERE p.status='active' AND NOT EXISTS (
             SELECT 1 FROM stage_status s WHERE s.photo_id=p.id AND s.stage='faces'
               AND s.stage_version=? AND s.state='done')
           ON CONFLICT(stage, photo_id) WHERE photo_id IS NOT NULL DO UPDATE SET
             state='queued', attempts=0, error=NULL, updated_at=excluded.updated_at
             WHERE jobs.state NOT IN ('queued','leased')""",
        (t, t, ver),
    )
    return cur.rowcount


def iou(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
    ax2, ay2, bx2, by2 = a[0] + a[2], a[1] + a[3], b[0] + b[2], b[1] + b[3]
    iw = max(0.0, min(ax2, bx2) - max(a[0], b[0]))
    ih = max(0.0, min(ay2, by2) - max(a[1], b[1]))
    inter = iw * ih
    union = a[2] * a[3] + b[2] * b[3] - inter
    return inter / union if union > 0 else 0.0


def refresh_face_count(conn: sqlite3.Connection, photo_ids: list[int]) -> None:
    """face_count = faces that are real and either good enough to cluster or assigned."""
    conn.executemany(
        """UPDATE photos SET face_count = (
             SELECT COUNT(*) FROM faces f WHERE f.photo_id = photos.id AND f.status != 'not_face'
               AND f.status != 'ignored'
               AND (f.clusterable = 1 OR EXISTS (SELECT 1 FROM person_faces pf WHERE pf.face_id = f.id)))
           WHERE id = ?""",
        [(p,) for p in photo_ids],
    )


@dataclass
class _Carry:
    bbox: tuple[float, float, float, float]
    status: str
    person_id: int | None
    source: str | None
    not_people: list[int]


def _save_crop(img: Image.Image, f: DetectedFace, dest_path, scale: float) -> None:  # type: ignore[no-untyped-def]
    x, y, w, h = f.bbox
    m = 0.35 * max(w, h)
    cx, cy = x + w / 2, y + h / 2
    half = max(w, h) / 2 + m
    box = (
        int(max(0, cx - half)),
        int(max(0, cy - half)),
        int(min(img.width, cx + half)),
        int(min(img.height, cy + half)),
    )
    crop = img.crop(box)
    crop.thumbnail((CROP_SIZE, CROP_SIZE), Image.Resampling.LANCZOS)
    atomic_save(crop, dest_path, format="WEBP", quality=82)


def run_batch(
    conn: sqlite3.Connection, paths: DataPaths, backend: FaceBackend, jobs: list[queue.Job]
) -> list[int]:
    """Analyse a batch and persist it. Returns ids of newly inserted faces."""
    ver = stage_version(backend.model_id)
    new_face_ids: list[int] = []
    for job in jobs:
        row = conn.execute("SELECT content_hash FROM photos WHERE id=?", (job.photo_id,)).fetchone()
        if row is None:
            with transaction(conn):
                queue.complete(conn, job.id)
            continue
        try:
            with Image.open(paths.thumb_path(row[0].hex(), 1024)) as im:
                img = im.convert("RGB")
            detected = backend.analyze(np.asarray(img))
        except Exception as e:
            with transaction(conn):
                queue.fail(conn, job, f"faces: {type(e).__name__}: {e}", retryable=False)
            continue
        W, H = img.width, img.height
        t = now_ms()
        with transaction(conn):
            photo_id = int(job.photo_id or 0)
            old = conn.execute(
                """SELECT f.id, f.bbox_x, f.bbox_y, f.bbox_w, f.bbox_h, f.status, pf.person_id, pf.source
                   FROM faces f LEFT JOIN person_faces pf ON pf.face_id=f.id WHERE f.photo_id=?""",
                (photo_id,),
            ).fetchall()
            constraints: dict[int, list[int]] = {}
            for fid_old, pid in conn.execute(
                "SELECT c.face_id, c.person_id FROM face_constraints c JOIN faces f ON f.id=c.face_id "
                "WHERE f.photo_id=?",
                (photo_id,),
            ):
                constraints.setdefault(fid_old, []).append(pid)
            carry = [
                _Carry((r[1], r[2], r[3], r[4]), r[5], r[6], r[7], constraints.get(r[0], []))
                for r in old
                if r[5] != "auto" or r[7] == "user" or r[0] in constraints
            ]
            conn.execute("DELETE FROM faces WHERE photo_id=?", (photo_id,))
            inserted: list[tuple[int, DetectedFace]] = []
            for f in detected:
                nb = (f.bbox[0] / W, f.bbox[1] / H, f.bbox[2] / W, f.bbox[3] / H)
                lm = [[float(x) / W, float(y) / H] for x, y in f.landmarks]
                cur = conn.execute(
                    """INSERT INTO faces(photo_id, model_id, bbox_x, bbox_y, bbox_w, bbox_h, landmarks,
                         det_score, quality, face_px, clusterable, status, created_at)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?, 'auto', ?)""",
                    (
                        photo_id,
                        backend.model_id,
                        *nb,
                        json.dumps(lm),
                        f.det_score,
                        f.quality,
                        f.face_px,
                        int(is_clusterable(f.face_px, f.quality)),
                        t,
                    ),
                )
                fid = int(cur.lastrowid or 0)
                conn.execute(
                    "INSERT INTO face_embeddings(face_id, vec) VALUES (?, ?)",
                    (fid, f.embedding.astype("<f4").tobytes()),
                )
                best = max(carry, key=lambda c: iou(c.bbox, nb), default=None)
                if best is not None and iou(best.bbox, nb) >= IOU_CARRY:
                    carry.remove(best)
                    conn.execute("UPDATE faces SET status=? WHERE id=?", (best.status, fid))
                    conn.executemany(
                        "INSERT OR IGNORE INTO face_constraints(face_id, person_id, created_at) VALUES (?,?,?)",
                        [(fid, pid, t) for pid in best.not_people],
                    )
                    if best.person_id is not None and best.source == "user":
                        conn.execute(
                            "INSERT INTO person_faces(face_id, person_id, source, confidence, assigned_at) "
                            "VALUES (?,?, 'user', 1.0, ?)",
                            (fid, best.person_id, t),
                        )
                inserted.append((fid, f))
            refresh_face_count(conn, [photo_id])
            conn.execute(
                "INSERT OR REPLACE INTO stage_status(photo_id, stage, stage_version, state, updated_at) "
                "VALUES (?, 'faces', ?, 'done', ?)",
                (photo_id, ver, t),
            )
            queue.complete(conn, job.id)
        for fid, f in inserted:
            try:
                _save_crop(img, f, paths.face_crop_path(fid), 1.0)
            except OSError as e:  # crop is cosmetic; never fail the stage for it
                log.warning("could not write face crop %s: %s", fid, e)
            new_face_ids.append(fid)
    return new_face_ids
