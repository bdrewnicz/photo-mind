"""Model manager API: list models, install (user-initiated, with licence acceptance)."""

from __future__ import annotations

import logging
import threading
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from photomind.api.deps import AppState, state
from photomind.api.schemas import Ok
from photomind.models.manager import ModelError
from photomind.models.manifest import MODELS

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["models"])
St = Annotated[AppState, Depends(state)]

_installing: dict[str, dict[str, int | str | None]] = {}
_lock = threading.Lock()


class ModelOut(BaseModel):
    id: str
    title: str
    task: str
    license: str
    license_url: str
    requires_acceptance: bool
    accepted: bool
    installed: bool
    size: int
    installing: bool
    downloaded: int | None = None
    error: str | None = None
    active: bool


class InstallIn(BaseModel):
    accept_license: bool = False


@router.get("/models", response_model=list[ModelOut])
def list_models(st: St) -> list[ModelOut]:
    out = []
    for mid in MODELS:
        s = st.ai.models.status(mid)
        prog = _installing.get(mid, {})
        out.append(
            ModelOut(
                **s.__dict__,
                installing=prog.get("state") == "running",
                downloaded=prog.get("done"),  # type: ignore[arg-type]
                error=prog.get("error"),  # type: ignore[arg-type]
                active=mid in (st.ai.model_id, st.faces.model_id),
            )
        )
    return out


@router.post("/models/{model_id}/install", response_model=Ok)
def install(model_id: str, body: InstallIn, st: St) -> Ok:
    if model_id not in MODELS:
        raise HTTPException(404, "unknown model")
    spec = MODELS[model_id]
    if spec.requires_acceptance and not body.accept_license:
        raise HTTPException(400, f"licence acceptance required ({spec.license})")
    with _lock:
        if _installing.get(model_id, {}).get("state") == "running":
            return Ok()
        _installing[model_id] = {"state": "running", "done": 0, "error": None}

    def run() -> None:
        last = [0]

        def progress(done: int, total: int) -> None:
            _installing[model_id]["done"] = done
            if done - last[0] >= 5_000_000 or done == total:
                last[0] = done
                st.bus.publish("model.progress", {"id": model_id, "done": done, "total": total})

        try:
            st.ai.models.install(model_id, accept_license=body.accept_license, on_progress=progress)
            _installing[model_id] = {"state": "done", "done": spec.total_size, "error": None}
            st.bus.publish("model.installed", {"id": model_id})
            if model_id in (st.ai.model_id, st.faces.model_id):
                st.scheduler.on_model_installed()
        except (ModelError, OSError) as e:
            log.warning("model install failed: %s", e)
            _installing[model_id] = {"state": "failed", "done": None, "error": str(e)}
            st.bus.publish("model.failed", {"id": model_id, "error": str(e)})

    threading.Thread(target=run, name=f"pm-install-{model_id}", daemon=True).start()
    return Ok()
