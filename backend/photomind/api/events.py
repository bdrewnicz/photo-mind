from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from sse_starlette.sse import EventSourceResponse

from photomind.api.deps import AppState, state

router = APIRouter(prefix="/api", tags=["events"])


@router.get("/events")
async def events(request: Request, st: Annotated[AppState, Depends(state)]) -> EventSourceResponse:
    q = st.bus.subscribe()

    async def gen() -> AsyncIterator[dict[str, str]]:
        try:
            while not await request.is_disconnected():
                try:
                    ev = await asyncio.wait_for(q.get(), timeout=15)
                except TimeoutError:
                    continue  # sse-starlette sends pings
                yield {"event": ev["type"], "data": json.dumps(ev["data"])}
        finally:
            st.bus.unsubscribe(q)

    return EventSourceResponse(gen(), ping=10)
