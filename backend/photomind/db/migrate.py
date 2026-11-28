"""Forward-only SQL migrations: db/migrations/NNNN_name.sql, applied in order."""

from __future__ import annotations

import logging
import re
import sqlite3
from pathlib import Path

from photomind.core.timeutil import now_ms

log = logging.getLogger(__name__)
MIGRATIONS_DIR = Path(__file__).parent / "migrations"
_NAME = re.compile(r"^(\d{4})_[a-z0-9_]+\.sql$")


def available_migrations() -> list[tuple[int, Path]]:
    out: list[tuple[int, Path]] = []
    for p in sorted(MIGRATIONS_DIR.iterdir()):
        m = _NAME.match(p.name)
        if m:
            out.append((int(m.group(1)), p))
    return out


def migrate(conn: sqlite3.Connection) -> int:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations "
        "(version INTEGER PRIMARY KEY, applied_at INTEGER NOT NULL)"
    )
    applied = {r[0] for r in conn.execute("SELECT version FROM schema_migrations")}
    count = 0
    for version, path in available_migrations():
        if version in applied:
            continue
        sql = path.read_text(encoding="utf-8")
        log.info("applying migration %s", path.name)
        # executescript commits implicitly; wrap the whole file in one transaction.
        conn.executescript(
            f"BEGIN;\n{sql}\nINSERT INTO schema_migrations(version, applied_at) "
            f"VALUES ({version}, {now_ms()});\nCOMMIT;"
        )
        count += 1
    return count
