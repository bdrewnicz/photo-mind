"""Persist `ingest` results. Called only from the single DB-writer (scheduler thread)."""

from __future__ import annotations

import sqlite3
from typing import Any

from photomind.core.timeutil import now_ms
from photomind.db.connection import transaction
from photomind.jobs import queue
from photomind.media import geocode
from photomind.pipeline.stages import ingest

# Errors that will not change on retry.
_PERMANENT_PREFIXES = ("decode:", "file too large")


def refresh_photo_status(conn: sqlite3.Connection, photo_ids: list[int]) -> None:
    conn.executemany(
        """UPDATE photos SET status = CASE
             WHEN EXISTS (SELECT 1 FROM files f WHERE f.photo_id = photos.id AND f.status='present')
             THEN 'active' ELSE 'missing' END,
           updated_at = ?
           WHERE id = ?""",
        [(now_ms(), pid) for pid in photo_ids if pid is not None],
    )


def _insert_photo(conn: sqlite3.Connection, r: dict[str, Any]) -> int:
    t = now_ms()
    ex = r["exif"]
    w, h = r.get("width"), r.get("height")
    aspect = (w / h) if w and h else None
    taken_at = ex.get("taken_at")
    cur = conn.execute(
        """INSERT INTO photos(content_hash, mime, width, height, aspect, taken_at, taken_offset,
                              taken_source, sort_ts, status, added_at, updated_at)
           VALUES (?,?,?,?,?,?,?,?,?, 'active', ?, ?)""",
        (
            r["content_hash"],
            r["mime"],
            w,
            h,
            aspect,
            taken_at,
            ex.get("taken_offset"),
            ex.get("taken_source"),
            taken_at if taken_at is not None else t,
            t,
            t,
        ),
    )
    photo_id = int(cur.lastrowid or 0)
    place_id = geocode.place_id_for(conn, ex.get("gps_lat"), ex.get("gps_lon"))
    conn.execute(
        """INSERT INTO photo_metadata(photo_id, camera_make, camera_model, lens, focal_mm, aperture,
             exposure_s, iso, orientation, gps_lat, gps_lon, gps_alt, place_id, rating, raw_json)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            photo_id,
            ex.get("camera_make"),
            ex.get("camera_model"),
            ex.get("lens"),
            ex.get("focal_mm"),
            ex.get("aperture"),
            ex.get("exposure_s"),
            ex.get("iso"),
            ex.get("orientation"),
            ex.get("gps_lat"),
            ex.get("gps_lon"),
            ex.get("gps_alt"),
            place_id,
            ex.get("rating"),
            ex.get("raw_json"),
        ),
    )
    conn.executemany(
        "INSERT OR REPLACE INTO thumbnails(photo_id, size, width, height, bytes) VALUES (?,?,?,?,?)",
        [(photo_id, th["size"], th["width"], th["height"], th["bytes"]) for th in r["thumbs"]],
    )
    conn.executemany(
        "INSERT OR REPLACE INTO stage_status(photo_id, stage, stage_version, state, updated_at) "
        "VALUES (?,?,?, 'done', ?)",
        [(photo_id, stage, ver, t) for stage, ver in ingest.RECORDS.items()],
    )
    # Downstream stages wait in the queue (embed_image runs once its model is installed).
    queue.enqueue_photo_job(conn, "embed_image", photo_id)
    queue.enqueue_photo_job(conn, "faces", photo_id)
    return photo_id


def apply_ingest(conn: sqlite3.Connection, job: queue.Job, result: dict[str, Any]) -> tuple[int | None, bool]:
    """Write one ingest result. Returns (photo_id, is_new_photo)."""
    assert job.file_id is not None
    with transaction(conn):
        prev = conn.execute("SELECT photo_id FROM files WHERE id=?", (job.file_id,)).fetchone()
        if prev is None:  # file row deleted meanwhile (root removed)
            queue.complete(conn, job.id)
            return None, False
        old_photo_id = prev[0]

        err = result.get("error")
        if err:
            permanent = queue.fail(conn, job, err, retryable=not err.startswith(_PERMANENT_PREFIXES))
            if permanent:
                conn.execute(
                    "UPDATE files SET status='unreadable', error=? WHERE id=?",
                    (err[:500], job.file_id),
                )
            return None, False

        row = conn.execute("SELECT id FROM photos WHERE content_hash=?", (result["content_hash"],)).fetchone()
        is_new = row is None
        photo_id = _insert_photo(conn, result) if is_new else int(row[0])
        conn.execute(
            "UPDATE files SET photo_id=?, status='present', error=NULL WHERE id=?",
            (photo_id, job.file_id),
        )
        refresh_photo_status(conn, [photo_id] + ([old_photo_id] if old_photo_id else []))
        queue.complete(conn, job.id)
        return photo_id, is_new
