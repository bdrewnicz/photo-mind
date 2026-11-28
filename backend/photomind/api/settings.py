"""General settings (language, descriptions) and the local VLM server."""

from __future__ import annotations

import logging
import sqlite3
import threading
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from photomind.api.deps import AppState, db, state
from photomind.api.schemas import Ok
from photomind.core import settings as app_settings
from photomind.models.ollama import Ollama, OllamaError, check_local
from photomind.pipeline.stages import describe as describe_stage

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["settings"])
Conn = Annotated[sqlite3.Connection, Depends(db)]
St = Annotated[AppState, Depends(state)]

_pull: dict[str, Any] = {"state": "idle"}


class VlmStatus(BaseModel):
    reachable: bool
    version: str | None = None
    model_present: bool
    error: str | None = None
    server: str = "unknown"  # external|started|starting|not_installed|failed|disabled|unknown
    binary: str | None = None
    pull_state: str = "idle"  # idle|running|done|failed
    pull_completed: int = 0
    pull_total: int = 0
    pull_error: str | None = None


class SettingsOut(BaseModel):
    settings: app_settings.AppSettings
    languages: dict[str, str]
    vlm: VlmStatus
    described: int
    to_describe: int


class SettingsPatch(BaseModel):
    language: app_settings.Language | None = None
    describe_enabled: bool | None = None
    vlm_url: str | None = Field(None, max_length=200)
    vlm_model: str | None = Field(None, max_length=200)
    ollama_autostart: bool | None = None
    ollama_path: str | None = Field(None, max_length=500)


def _vlm_status(st: AppState) -> VlmStatus:
    s = st.scheduler.vlm_status
    return VlmStatus(
        reachable=bool(s.get("reachable")),
        version=s.get("version"),
        model_present=bool(s.get("model_present")),
        error=s.get("error"),
        server=s.get("server", "unknown"),
        binary=s.get("binary"),
        pull_state=_pull.get("state", "idle"),
        pull_completed=_pull.get("completed", 0),
        pull_total=_pull.get("total", 0),
        pull_error=_pull.get("error"),
    )


@router.get("/settings", response_model=SettingsOut)
def get_settings(conn: Conn, st: St) -> SettingsOut:
    jobs = conn.execute(
        "SELECT COUNT(*) FROM jobs WHERE stage='describe' AND state IN ('queued','leased')"
    ).fetchone()[0]
    return SettingsOut(
        settings=app_settings.load(conn),
        languages=app_settings.LANGUAGE_NAMES,
        vlm=_vlm_status(st),
        described=conn.execute("SELECT COUNT(*) FROM descriptions").fetchone()[0],
        to_describe=jobs,
    )


@router.patch("/settings", response_model=SettingsOut)
def patch_settings(body: SettingsPatch, conn: Conn, st: St) -> SettingsOut:
    s = app_settings.load(conn)
    data = s.model_dump()
    for k, v in body.model_dump(exclude_none=True).items():
        data[k] = v
    if body.vlm_url is not None:
        try:
            data["vlm_url"] = check_local(body.vlm_url)
        except OllamaError as e:
            raise HTTPException(400, str(e)) from e
    if body.ollama_path is not None:
        path = body.ollama_path.strip()
        if path and not Path(path).expanduser().is_file():
            raise HTTPException(400, "no Ollama program at that path")
        data["ollama_path"] = path or None
    new = app_settings.AppSettings.model_validate(data)
    app_settings.save(conn, new)
    if s.describe_enabled and not new.describe_enabled:
        # turned off: drop queued work so nothing shows as pending; turning it back on re-queues
        conn.execute(
            "UPDATE jobs SET state='cancelled' WHERE stage IN ('describe','localize') AND state='queued'"
        )
    if new.language != s.language:
        n = describe_stage.enqueue_localize(conn, new.language)
        log.info("language -> %s: %d captions to translate", new.language, n)
        st.bus.publish("settings.changed", {"language": new.language})
    st.scheduler.wake()
    return get_settings(conn, st)


@router.post("/vlm/pull", response_model=Ok)
def pull_model(conn: Conn, st: St) -> Ok:
    """User-initiated download of the description model into the local Ollama server."""
    s = app_settings.load(conn)
    try:
        vlm = Ollama(s.vlm_url)
    except OllamaError as e:
        raise HTTPException(400, str(e)) from e
    if vlm.version() is None:
        raise HTTPException(409, "Ollama is not running")
    if _pull.get("state") == "running":
        return Ok()
    _pull.clear()
    _pull.update(state="running", completed=0, total=0)

    def run() -> None:
        def progress(done: int, total: int, status: str) -> None:
            _pull.update(completed=done, total=total, status=status)

        try:
            vlm.pull(s.vlm_model, progress)
            _pull["state"] = "done"
            st.scheduler.wake()
        except OllamaError as e:
            _pull.update(state="failed", error=str(e))

    threading.Thread(target=run, name="pm-vlm-pull", daemon=True).start()
    return Ok()
