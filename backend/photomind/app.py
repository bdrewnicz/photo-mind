from __future__ import annotations

import asyncio
import hmac
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from starlette.middleware.base import RequestResponseEndpoint

from photomind import __version__
from photomind.api import events, library, models, people, photos, search, settings
from photomind.api.deps import AppState
from photomind.api.schemas import Health
from photomind.core.events import EventBus
from photomind.core.paths import DataPaths
from photomind.db.connection import connect
from photomind.db.migrate import migrate
from photomind.faces.service import FaceService
from photomind.jobs.scheduler import Scheduler
from photomind.search.service import AIService

log = logging.getLogger(__name__)

OPEN_PATHS = {"/api/health", "/docs", "/openapi.json"}


def create_app(
    paths: DataPaths,
    token: str | None,
    *,
    workers: int | None = None,
    start_scheduler: bool = True,
    cors_origins: list[str] | None = None,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        paths.ensure()
        conn = connect(paths.db)
        try:
            migrate(conn)
        finally:
            conn.close()
        bus = EventBus()
        bus.bind_loop(asyncio.get_running_loop())
        ai = AIService(paths)
        faces = FaceService(paths)
        scheduler = Scheduler(paths, bus, ai, faces, workers=workers)
        app.state.pm = AppState(paths=paths, bus=bus, scheduler=scheduler, ai=ai, faces=faces, token=token)
        if start_scheduler:
            scheduler.start()
        try:
            yield
        finally:
            scheduler.stop()

    app = FastAPI(title="PhotoMind", version=__version__, lifespan=lifespan)

    if cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=cors_origins,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    @app.middleware("http")
    async def auth(request: Request, call_next: RequestResponseEndpoint) -> Response:
        if token and request.method != "OPTIONS" and request.url.path not in OPEN_PATHS:
            supplied = request.query_params.get("token") or ""
            header = request.headers.get("authorization", "")
            if header.lower().startswith("bearer "):
                supplied = header[7:]
            if not hmac.compare_digest(supplied, token):
                return JSONResponse({"detail": "unauthorized"}, status_code=401)
        return await call_next(request)

    @app.get("/api/health", response_model=Health, tags=["system"])
    def health() -> Health:
        return Health(status="ok", version=__version__)

    app.include_router(library.router)
    app.include_router(photos.router)
    app.include_router(events.router)
    app.include_router(search.router)
    app.include_router(models.router)
    app.include_router(people.router)
    app.include_router(settings.router)
    return app
