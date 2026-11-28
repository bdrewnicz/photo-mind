"""Diff a library root against the `files` table and enqueue ingest jobs.

- unchanged (same size + mtime): marked seen, nothing read
- new / changed: file row -> pending, `ingest` job queued (hash decides dedupe/move)
- not seen in a *complete* walk: marked missing (derived data kept; a move re-links by hash)
- root path absent (unplugged drive): scan aborted as 'offline', nothing marked missing
"""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from photomind.core.timeutil import now_ms
from photomind.db.connection import transaction
from photomind.jobs import queue
from photomind.pipeline.persist import refresh_photo_status
from photomind.scanner.walker import FoundFile, walk

log = logging.getLogger(__name__)
BATCH = 500


@dataclass
class ScanStats:
    scan_id: int
    state: str = "running"
    files_seen: int = 0
    files_new: int = 0
    files_changed: int = 0
    files_missing: int = 0


def _apply_batch(
    conn: sqlite3.Connection, root_id: int, scan_id: int, batch: list[FoundFile], st: ScanStats
) -> None:
    reappeared: list[int] = []
    with transaction(conn):
        for f in batch:
            row = conn.execute(
                "SELECT id, size, mtime_ns, status, photo_id FROM files WHERE root_id=? AND rel_path=?",
                (root_id, f.rel_path),
            ).fetchone()
            if row is None:
                cur = conn.execute(
                    "INSERT INTO files(root_id, rel_path, size, mtime_ns, status, last_seen_scan) "
                    "VALUES (?,?,?,?, 'pending', ?)",
                    (root_id, f.rel_path, f.size, f.mtime_ns, scan_id),
                )
                queue.enqueue_file_job(conn, "ingest", int(cur.lastrowid or 0))
                st.files_new += 1
            elif row["size"] != f.size or row["mtime_ns"] != f.mtime_ns:
                conn.execute(
                    "UPDATE files SET size=?, mtime_ns=?, status='pending', error=NULL, "
                    "last_seen_scan=? WHERE id=?",
                    (f.size, f.mtime_ns, scan_id, row["id"]),
                )
                queue.enqueue_file_job(conn, "ingest", row["id"])
                st.files_changed += 1
            else:
                new_status = row["status"]
                if row["status"] == "pending":  # e.g. previously cancelled or interrupted
                    queue.enqueue_file_job(conn, "ingest", row["id"])
                elif row["status"] == "missing":
                    new_status = "present" if row["photo_id"] else "pending"
                    if row["photo_id"]:
                        reappeared.append(row["photo_id"])
                    else:
                        queue.enqueue_file_job(conn, "ingest", row["id"])
                conn.execute(
                    "UPDATE files SET last_seen_scan=?, status=? WHERE id=?",
                    (scan_id, new_status, row["id"]),
                )
            st.files_seen += 1
        if reappeared:
            refresh_photo_status(conn, reappeared)
        conn.execute(
            "UPDATE scan_runs SET files_seen=?, files_new=?, files_changed=? WHERE id=?",
            (st.files_seen, st.files_new, st.files_changed, scan_id),
        )


def _mark_missing(conn: sqlite3.Connection, root_id: int, scan_id: int) -> int:
    with transaction(conn):
        rows = conn.execute(
            "UPDATE files SET status='missing' WHERE root_id=? AND status!='missing' "
            "AND (last_seen_scan IS NULL OR last_seen_scan != ?) RETURNING id, photo_id",
            (root_id, scan_id),
        ).fetchall()
        conn.executemany(
            "UPDATE jobs SET state='cancelled' WHERE file_id=? AND state='queued'",
            [(r[0],) for r in rows],
        )
        refresh_photo_status(conn, list({r[1] for r in rows if r[1] is not None}))
    return len(rows)


def scan_root(
    conn: sqlite3.Connection,
    root_id: int,
    should_stop: Callable[[], bool] = lambda: False,
    on_progress: Callable[[ScanStats], None] = lambda s: None,
) -> ScanStats:
    root = conn.execute("SELECT path FROM library_roots WHERE id=?", (root_id,)).fetchone()
    if root is None:
        raise ValueError(f"unknown root {root_id}")
    root_path = Path(root["path"])
    t = now_ms()
    cur = conn.execute(
        "INSERT INTO scan_runs(root_id, state, started_at) VALUES (?, 'running', ?)", (root_id, t)
    )
    st = ScanStats(scan_id=int(cur.lastrowid or 0))

    if not root_path.is_dir():
        st.state = "offline"
    else:
        batch: list[FoundFile] = []
        for f in walk(root_path, should_stop=should_stop):
            batch.append(f)
            if len(batch) >= BATCH:
                _apply_batch(conn, root_id, st.scan_id, batch, st)
                batch.clear()
                on_progress(st)
        if batch:
            _apply_batch(conn, root_id, st.scan_id, batch, st)
        if should_stop():
            st.state = "cancelled"  # incomplete walk: never mark anything missing
        else:
            st.files_missing = _mark_missing(conn, root_id, st.scan_id)
            st.state = "done"

    conn.execute(
        "UPDATE scan_runs SET state=?, files_seen=?, files_new=?, files_changed=?, "
        "files_missing=?, finished_at=? WHERE id=?",
        (st.state, st.files_seen, st.files_new, st.files_changed, st.files_missing, now_ms(), st.scan_id),
    )
    if st.state == "done":
        conn.execute("UPDATE library_roots SET last_scan_at=? WHERE id=?", (now_ms(), root_id))
    on_progress(st)
    log.info(
        "scan root=%s state=%s seen=%d new=%d changed=%d missing=%d",
        root_id,
        st.state,
        st.files_seen,
        st.files_new,
        st.files_changed,
        st.files_missing,
    )
    return st
