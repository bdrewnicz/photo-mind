"""Roots, scanning, jobs, stats."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException

from photomind.api.deps import AppState, db, state
from photomind.api.schemas import JobsSummary, Ok, Root, RootIn, Stats
from photomind.core.timeutil import now_ms
from photomind.jobs import queue
from photomind.jobs.scheduler import STAGES

router = APIRouter(prefix="/api", tags=["library"])
Conn = Annotated[sqlite3.Connection, Depends(db)]
St = Annotated[AppState, Depends(state)]


def _root_rows(conn: sqlite3.Connection) -> list[Root]:
    rows = conn.execute(
        """SELECT r.id, r.path, r.label, r.enabled, r.last_scan_at,
                  (SELECT COUNT(*) FROM files f WHERE f.root_id=r.id AND f.status!='missing') AS fc,
                  (SELECT COUNT(DISTINCT f.photo_id) FROM files f
                     WHERE f.root_id=r.id AND f.status='present') AS pc
           FROM library_roots r ORDER BY r.path"""
    ).fetchall()
    return [
        Root(
            id=r["id"],
            path=r["path"],
            label=r["label"],
            enabled=bool(r["enabled"]),
            last_scan_at=r["last_scan_at"],
            online=Path(r["path"]).is_dir(),
            file_count=r["fc"],
            photo_count=r["pc"],
        )
        for r in rows
    ]


@router.get("/roots", response_model=list[Root])
def list_roots(conn: Conn) -> list[Root]:
    return _root_rows(conn)


@router.post("/roots", response_model=Root)
def add_root(body: RootIn, conn: Conn, st: St) -> Root:
    p = Path(body.path).expanduser()
    if not p.is_absolute() or not p.is_dir():
        raise HTTPException(400, "path must be an existing absolute directory")
    p = p.resolve()
    if str(p).startswith(str(st.paths.root)):
        raise HTTPException(400, "cannot index the PhotoMind data directory")
    for r in _root_rows(conn):
        rp = Path(r.path)
        if p == rp or p.is_relative_to(rp) or rp.is_relative_to(p):
            raise HTTPException(409, f"overlaps existing library folder: {r.path}")
    cur = conn.execute(
        "INSERT INTO library_roots(path, label, created_at) VALUES (?,?,?)",
        (str(p), body.label, now_ms()),
    )
    root_id = int(cur.lastrowid or 0)
    st.scheduler.request_scan(root_id)
    return next(r for r in _root_rows(conn) if r.id == root_id)


@router.delete("/roots/{root_id}", response_model=Ok)
def remove_root(root_id: int, conn: Conn, st: St) -> Ok:
    """Removes the folder from the library and its index rows. Never touches the files."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        photo_ids = [
            r[0]
            for r in conn.execute(
                "SELECT DISTINCT photo_id FROM files WHERE root_id=? AND photo_id IS NOT NULL", (root_id,)
            )
        ]
        cur = conn.execute("DELETE FROM library_roots WHERE id=?", (root_id,))
        # Photos no longer referenced by any file are removed with their derived rows.
        conn.executemany(
            "DELETE FROM photos WHERE id=? AND NOT EXISTS (SELECT 1 FROM files WHERE photo_id=?)",
            [(p, p) for p in photo_ids],
        )
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    if cur.rowcount == 0:
        raise HTTPException(404, "root not found")
    st.bus.publish("library.changed", {})
    return Ok(affected=cur.rowcount)


@router.post("/roots/{root_id}/scan", response_model=Ok)
def scan_one(root_id: int, conn: Conn, st: St) -> Ok:
    if conn.execute("SELECT 1 FROM library_roots WHERE id=?", (root_id,)).fetchone() is None:
        raise HTTPException(404, "root not found")
    st.scheduler.request_scan(root_id)
    return Ok()


@router.post("/scan", response_model=Ok)
def scan_all(conn: Conn, st: St) -> Ok:
    ids = [r[0] for r in conn.execute("SELECT id FROM library_roots WHERE enabled=1")]
    for i in ids:
        st.scheduler.request_scan(i)
    return Ok(affected=len(ids))


@router.post("/scan/cancel", response_model=Ok)
def scan_cancel(st: St) -> Ok:
    st.scheduler.cancel_scan()
    return Ok()


@router.get("/jobs", response_model=JobsSummary)
def jobs_summary(conn: Conn, st: St) -> JobsSummary:
    return JobsSummary(
        jobs=queue.summary(conn), paused=st.scheduler.paused_stages, scan=st.scheduler.current_scan
    )


def _check_stage(stage: str) -> None:
    if stage not in STAGES and stage != "all":
        raise HTTPException(404, f"unknown stage {stage}")


@router.post("/jobs/{stage}/pause", response_model=Ok)
def pause(stage: str, st: St) -> Ok:
    _check_stage(stage)
    for s in STAGES if stage == "all" else (stage,):
        st.scheduler.set_paused(s, True)
    return Ok()


@router.post("/jobs/{stage}/resume", response_model=Ok)
def resume(stage: str, st: St) -> Ok:
    _check_stage(stage)
    for s in STAGES if stage == "all" else (stage,):
        st.scheduler.set_paused(s, False)
    return Ok()


@router.post("/jobs/{stage}/cancel", response_model=Ok)
def cancel(stage: str, conn: Conn, st: St) -> Ok:
    _check_stage(stage)
    n = sum(queue.cancel_stage(conn, s) for s in (STAGES if stage == "all" else (stage,)))
    st.scheduler.wake()
    return Ok(affected=n)


@router.post("/jobs/{stage}/retry", response_model=Ok)
def retry(stage: str, conn: Conn, st: St) -> Ok:
    _check_stage(stage)
    n = sum(queue.retry_stage(conn, s) for s in (STAGES if stage == "all" else (stage,)))
    conn.execute("UPDATE files SET status='pending', error=NULL WHERE status='unreadable'")
    st.scheduler.wake()
    return Ok(affected=n)


@router.get("/stats", response_model=Stats)
def stats(conn: Conn) -> Stats:
    one = lambda sql: int(conn.execute(sql).fetchone()[0] or 0)  # noqa: E731
    return Stats(
        photos=one("SELECT COUNT(*) FROM photos WHERE status='active'"),
        photos_missing=one("SELECT COUNT(*) FROM photos WHERE status='missing'"),
        files=one("SELECT COUNT(*) FROM files WHERE status!='missing'"),
        files_unreadable=one("SELECT COUNT(*) FROM files WHERE status='unreadable'"),
        roots=one("SELECT COUNT(*) FROM library_roots"),
        thumbs_bytes=one("SELECT SUM(bytes) FROM thumbnails"),
        places=one("SELECT COUNT(DISTINCT place_id) FROM photo_metadata WHERE place_id IS NOT NULL"),
    )
