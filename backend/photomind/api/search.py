from __future__ import annotations

import json
import sqlite3
import time
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from photomind.api.deps import AppState, db, state
from photomind.api.schemas import PhotoItem
from photomind.core.timeutil import now_ms
from photomind.search.service import Filters, Hit

router = APIRouter(prefix="/api", tags=["search"])
Conn = Annotated[sqlite3.Connection, Depends(db)]
St = Annotated[AppState, Depends(state)]


class SearchIn(BaseModel):
    q: str = Field("", max_length=500)
    date_from: int | None = None
    date_to: int | None = None
    root_id: int | None = None
    person_ids: list[int] = Field(default_factory=list)
    person_mode: Literal["all", "any"] = "all"
    min_people: int | None = Field(None, ge=0)
    offset: int = Field(0, ge=0)
    limit: int = Field(200, ge=1, le=500)


class SearchHit(PhotoItem):
    score: float
    probability: float
    best: bool = True


class SearchOut(BaseModel):
    items: list[SearchHit]
    total: int
    next_offset: int | None
    latency_ms: int
    indexed: int  # photos with an embedding (search coverage)
    best_count: int = 0  # leading results that are clearly better than the rest


def _hydrate(conn: sqlite3.Connection, hits: list[Hit]) -> list[SearchHit]:
    if not hits:
        return []
    ids = [h.photo_id for h in hits]
    rows = conn.execute(
        f"SELECT id, content_hash, width, height, aspect, taken_at, taken_offset FROM photos "
        f"WHERE id IN ({','.join('?' * len(ids))})",
        ids,
    ).fetchall()
    by_id = {r["id"]: r for r in rows}
    out = []
    for h in hits:
        r = by_id.get(h.photo_id)
        if r is None:
            continue
        out.append(
            SearchHit(
                id=r["id"],
                hash=r["content_hash"].hex(),
                width=r["width"],
                height=r["height"],
                aspect=r["aspect"],
                taken_at=r["taken_at"],
                taken_offset=r["taken_offset"],
                score=round(h.score, 4),
                probability=round(h.probability, 4),
                best=h.best,
            )
        )
    return out


def _require_model(st: AppState) -> None:
    if not st.ai.ready():
        raise HTTPException(409, "search model is not installed")


@router.post("/search", response_model=SearchOut)
def search(body: SearchIn, conn: Conn, st: St) -> SearchOut:
    f = Filters(
        date_from=body.date_from,
        date_to=body.date_to,
        root_id=body.root_id,
        person_ids=body.person_ids,
        person_mode=body.person_mode,
        min_people=body.min_people,
    )
    if body.q.strip():
        _require_model(st)
        hits, ms = st.ai.search(conn, body.q, f)
    elif body.person_ids or body.min_people is not None:
        t0 = time.perf_counter()
        hits = st.ai.browse(conn, f)
        ms = int((time.perf_counter() - t0) * 1000)
    else:
        raise HTTPException(422, "enter a description or choose people")
    page = hits[body.offset : body.offset + body.limit]
    end = body.offset + len(page)
    if body.offset == 0:
        conn.execute(
            "INSERT INTO search_history(query, plan_json, result_count, latency_ms, created_at) "
            "VALUES (?,?,?,?,?)",
            (body.q, json.dumps({"filters": f.key()}), len(hits), ms, now_ms()),
        )
    return SearchOut(
        items=_hydrate(conn, page),
        total=len(hits),
        next_offset=end if end < len(hits) else None,
        latency_ms=ms,
        indexed=len(st.ai.index),
        best_count=sum(1 for h in hits if h.best),
    )


@router.get("/photos/{photo_id}/similar", response_model=SearchOut)
def similar(photo_id: int, conn: Conn, st: St, limit: Annotated[int, Query(ge=1, le=500)] = 200) -> SearchOut:
    _require_model(st)
    hits = st.ai.similar(conn, photo_id, Filters())
    if hits is None:
        raise HTTPException(404, "photo has no embedding yet")
    return SearchOut(
        items=_hydrate(conn, hits[:limit]),
        total=len(hits),
        next_offset=None,
        latency_ms=0,
        indexed=len(st.ai.index),
    )
