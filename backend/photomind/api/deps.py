from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from dataclasses import dataclass

from fastapi import Request

from photomind.core.events import EventBus
from photomind.core.paths import DataPaths
from photomind.db.connection import connect
from photomind.faces.service import FaceService
from photomind.jobs.scheduler import Scheduler
from photomind.search.service import AIService


@dataclass
class AppState:
    paths: DataPaths
    bus: EventBus
    scheduler: Scheduler
    ai: AIService
    faces: FaceService
    token: str | None


def state(request: Request) -> AppState:
    return request.app.state.pm  # type: ignore[no-any-return]


def db(request: Request) -> Iterator[sqlite3.Connection]:
    conn = connect(state(request).paths.db)
    try:
        yield conn
    finally:
        conn.close()
