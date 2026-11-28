"""SQLite-backed persistent job queue with leases (crash-safe)."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from photomind.core.timeutil import now_ms

MAX_ATTEMPTS = 3


@dataclass(frozen=True)
class Job:
    id: int
    stage: str
    photo_id: int | None
    file_id: int | None
    attempts: int


def enqueue_file_job(conn: sqlite3.Connection, stage: str, file_id: int, priority: int = 100) -> None:
    t = now_ms()
    conn.execute(
        """INSERT INTO jobs(stage, file_id, state, priority, attempts, created_at, updated_at)
           VALUES (?, ?, 'queued', ?, 0, ?, ?)
           ON CONFLICT(stage, file_id) WHERE file_id IS NOT NULL DO UPDATE SET
             state='queued', attempts=0, error=NULL, lease_until=NULL, updated_at=excluded.updated_at
             WHERE jobs.state NOT IN ('queued', 'leased')""",
        (stage, file_id, priority, t, t),
    )


def enqueue_photo_job(conn: sqlite3.Connection, stage: str, photo_id: int, priority: int = 100) -> None:
    t = now_ms()
    conn.execute(
        """INSERT INTO jobs(stage, photo_id, state, priority, attempts, created_at, updated_at)
           VALUES (?, ?, 'queued', ?, 0, ?, ?)
           ON CONFLICT(stage, photo_id) WHERE photo_id IS NOT NULL DO UPDATE SET
             state='queued', attempts=0, error=NULL, lease_until=NULL, updated_at=excluded.updated_at
             WHERE jobs.state NOT IN ('queued', 'leased')""",
        (stage, photo_id, priority, t, t),
    )


def claim(conn: sqlite3.Connection, stage: str, n: int, worker_id: str, ttl_ms: int = 600_000) -> list[Job]:
    t = now_ms()
    rows = conn.execute(
        """UPDATE jobs SET state='leased', lease_until=?, worker_id=?, attempts=attempts+1,
                          updated_at=?
           WHERE id IN (SELECT j.id FROM jobs j LEFT JOIN photos p ON p.id = j.photo_id
                        WHERE j.stage=? AND j.state='queued'
                        ORDER BY j.priority, p.sort_ts DESC, j.id LIMIT ?)
           RETURNING id, stage, photo_id, file_id, attempts""",
        (t + ttl_ms, worker_id, t, stage, n),
    ).fetchall()
    return [Job(r[0], r[1], r[2], r[3], r[4]) for r in rows]


def complete(conn: sqlite3.Connection, job_id: int) -> None:
    conn.execute("DELETE FROM jobs WHERE id=?", (job_id,))


def fail(conn: sqlite3.Connection, job: Job, error: str, *, retryable: bool) -> bool:
    """Record a failure. Returns True if the job is permanently failed."""
    permanent = not retryable or job.attempts >= MAX_ATTEMPTS
    conn.execute(
        "UPDATE jobs SET state=?, error=?, lease_until=NULL, updated_at=? WHERE id=?",
        ("failed" if permanent else "queued", error[:2000], now_ms(), job.id),
    )
    return permanent


def release(conn: sqlite3.Connection, job_ids: list[int]) -> None:
    """Return leased jobs to the queue without counting an attempt (e.g. on pause/shutdown)."""
    conn.executemany(
        "UPDATE jobs SET state='queued', attempts=MAX(attempts-1,0), lease_until=NULL "
        "WHERE id=? AND state='leased'",
        [(i,) for i in job_ids],
    )


def recover_expired(conn: sqlite3.Connection, *, all_leases: bool = False) -> int:
    """Re-queue leases that expired (crash recovery). On startup, pass all_leases=True."""
    if all_leases:
        cur = conn.execute("UPDATE jobs SET state='queued', lease_until=NULL WHERE state='leased'")
    else:
        cur = conn.execute(
            "UPDATE jobs SET state='queued', lease_until=NULL WHERE state='leased' AND lease_until < ?",
            (now_ms(),),
        )
    return cur.rowcount


def cancel_stage(conn: sqlite3.Connection, stage: str) -> int:
    cur = conn.execute(
        "UPDATE jobs SET state='cancelled', updated_at=? WHERE stage=? AND state='queued'",
        (now_ms(), stage),
    )
    return cur.rowcount


def retry_stage(conn: sqlite3.Connection, stage: str) -> int:
    cur = conn.execute(
        "UPDATE jobs SET state='queued', attempts=0, error=NULL, updated_at=? "
        "WHERE stage=? AND state IN ('failed','cancelled')",
        (now_ms(), stage),
    )
    return cur.rowcount


def summary(conn: sqlite3.Connection) -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = {}
    for stage, state, n in conn.execute("SELECT stage, state, COUNT(*) FROM jobs GROUP BY stage, state"):
        out.setdefault(stage, {})[state] = n
    return out
