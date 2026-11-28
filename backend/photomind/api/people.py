"""People & faces API. Identities are user-defined labels; nothing is looked up externally."""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from photomind.api.deps import AppState, db, state
from photomind.api.schemas import Ok
from photomind.faces import people as ops
from photomind.faces.clustering import similar_people
from photomind.faces.export import export_people, import_people
from photomind.models.manifest import MODELS
from photomind.pipeline.stages import faces as faces_stage

router = APIRouter(prefix="/api", tags=["people"])
Conn = Annotated[sqlite3.Connection, Depends(db)]
St = Annotated[AppState, Depends(state)]


@contextmanager
def _user_errors() -> Iterator[None]:
    try:
        yield
    except ops.PeopleError as e:
        raise HTTPException(404 if "not found" in str(e) else 400, str(e)) from e


class PersonOut(BaseModel):
    id: int
    name: str | None
    is_me: bool
    hidden: bool
    face_count: int
    photo_count: int
    cover_face_id: int | None
    suggestion_count: int


class FaceOut(BaseModel):
    id: int
    photo_id: int
    photo_hash: str
    bbox: tuple[float, float, float, float]
    quality: float
    status: str
    person_id: int | None
    person_name: str | None
    source: str | None
    suggested_person_id: int | None = None
    suggested_person_name: str | None = None
    suggestion_score: float | None = None


class PersonPatch(BaseModel):
    name: str | None = Field(None, max_length=120)
    clear_name: bool = False
    is_me: bool | None = None
    hidden: bool | None = None
    cover_face_id: int | None = None


class MergeIn(BaseModel):
    target_id: int
    source_ids: list[int] = Field(min_length=1)


class SplitIn(BaseModel):
    face_ids: list[int] = Field(min_length=1)
    name: str | None = Field(None, max_length=120)


class AssignIn(BaseModel):
    person_id: int | None = None
    new_person_name: str | None = Field(None, max_length=120)


class StatusIn(BaseModel):
    status: Literal["auto", "ignored", "not_face"]


class FaceSettings(BaseModel):
    backend: str
    available: list[str]
    installed: dict[str, bool]


class FaceSettingsIn(BaseModel):
    backend: str


_PEOPLE_SQL = """
SELECT p.id, p.name, p.is_me, p.hidden, p.cover_face_id,
       COUNT(pf.face_id) AS face_count,
       COUNT(DISTINCT f.photo_id) AS photo_count,
       (SELECT COUNT(*) FROM face_suggestions s WHERE s.person_id = p.id) AS suggestion_count
FROM people p
LEFT JOIN person_faces pf ON pf.person_id = p.id
LEFT JOIN faces f ON f.id = pf.face_id AND f.status != 'not_face'
{where}
GROUP BY p.id
ORDER BY p.is_me DESC, (p.name IS NULL), face_count DESC, p.id
"""


def _person_rows(conn: sqlite3.Connection, where: str = "", args: tuple[Any, ...] = ()) -> list[PersonOut]:
    return [
        PersonOut(
            id=r["id"],
            name=r["name"],
            is_me=bool(r["is_me"]),
            hidden=bool(r["hidden"]),
            face_count=r["face_count"],
            photo_count=r["photo_count"],
            cover_face_id=r["cover_face_id"],
            suggestion_count=r["suggestion_count"],
        )
        for r in conn.execute(_PEOPLE_SQL.format(where=where), args)
    ]


@router.get("/people", response_model=list[PersonOut])
def list_people(conn: Conn, include_hidden: bool = False) -> list[PersonOut]:
    return _person_rows(conn, "" if include_hidden else "WHERE p.hidden = 0")


@router.get("/people/{person_id}", response_model=PersonOut)
def get_person(person_id: int, conn: Conn) -> PersonOut:
    rows = _person_rows(conn, "WHERE p.id = ?", (person_id,))
    if not rows:
        raise HTTPException(404, "person not found")
    return rows[0]


_FACE_SQL = """
SELECT f.id, f.photo_id, ph.content_hash, f.bbox_x, f.bbox_y, f.bbox_w, f.bbox_h, f.quality, f.status,
       pf.person_id, pp.name AS person_name, pf.source,
       s.person_id AS s_pid, sp.name AS s_name, s.score AS s_score
FROM faces f JOIN photos ph ON ph.id = f.photo_id
LEFT JOIN person_faces pf ON pf.face_id = f.id
LEFT JOIN people pp ON pp.id = pf.person_id
LEFT JOIN face_suggestions s ON s.face_id = f.id
LEFT JOIN people sp ON sp.id = s.person_id
"""


def _faces(conn: sqlite3.Connection, where: str, args: tuple[Any, ...], tail: str = "") -> list[FaceOut]:
    return [
        FaceOut(
            id=r["id"],
            photo_id=r["photo_id"],
            photo_hash=r["content_hash"].hex(),
            bbox=(r["bbox_x"], r["bbox_y"], r["bbox_w"], r["bbox_h"]),
            quality=round(r["quality"], 3),
            status=r["status"],
            person_id=r["person_id"],
            person_name=r["person_name"],
            source=r["source"],
            suggested_person_id=r["s_pid"],
            suggested_person_name=r["s_name"],
            suggestion_score=None if r["s_score"] is None else round(r["s_score"], 3),
        )
        for r in conn.execute(_FACE_SQL + " WHERE " + where + " " + tail, args)
    ]


@router.get("/people/{person_id}/faces", response_model=list[FaceOut])
def person_faces(
    person_id: int, conn: Conn, limit: Annotated[int, Query(ge=1, le=2000)] = 500, offset: int = 0
) -> list[FaceOut]:
    return _faces(
        conn,
        "pf.person_id = ? AND f.status != 'not_face'",
        (person_id, limit, offset),
        "ORDER BY f.quality DESC LIMIT ? OFFSET ?",
    )


class SimilarPerson(PersonOut):
    similarity: float


@router.get("/people/{person_id}/similar", response_model=list[SimilarPerson])
def similar_people_route(person_id: int, conn: Conn, st: St) -> list[SimilarPerson]:
    ranked = similar_people(conn, st.faces.model_id, person_id)
    by_id = {p.id: p for p in _person_rows(conn, "WHERE p.hidden = 0")}
    return [
        SimilarPerson(**by_id[pid].model_dump(), similarity=round(s, 3)) for pid, s in ranked if pid in by_id
    ]


@router.get("/people/{person_id}/suggestions", response_model=list[FaceOut])
def person_suggestions(person_id: int, conn: Conn) -> list[FaceOut]:
    return _faces(conn, "s.person_id = ?", (person_id,), "ORDER BY s.score DESC LIMIT 200")


@router.get("/faces/unassigned", response_model=list[FaceOut])
def unassigned_faces(conn: Conn, st: St, limit: Annotated[int, Query(ge=1, le=1000)] = 300) -> list[FaceOut]:
    return _faces(
        conn,
        "pf.face_id IS NULL AND f.status = 'auto' AND f.model_id = ?",
        (st.faces.model_id, limit),
        "ORDER BY f.clusterable DESC, f.quality DESC LIMIT ?",
    )


@router.get("/photos/{photo_id}/faces", response_model=list[FaceOut])
def photo_faces(photo_id: int, conn: Conn) -> list[FaceOut]:
    return _faces(conn, "f.photo_id = ? AND f.status != 'not_face'", (photo_id,), "ORDER BY f.bbox_x")


@router.get("/faces/{face_id}/crop")
def face_crop(face_id: int, st: St) -> FileResponse:
    p = st.paths.face_crop_path(face_id)
    if not p.is_file():
        raise HTTPException(404)
    return FileResponse(
        p, media_type="image/webp", headers={"Cache-Control": "public, max-age=31536000, immutable"}
    )


def _changed(st: AppState) -> None:
    st.ai.invalidate()
    st.bus.publish("people.changed", {})


@router.patch("/people/{person_id}", response_model=PersonOut)
def patch_person(person_id: int, body: PersonPatch, conn: Conn, st: St) -> PersonOut:
    with _user_errors():
        ops.update_person(
            conn,
            person_id,
            name=body.name,
            clear_name=body.clear_name,
            is_me=body.is_me,
            hidden=body.hidden,
            cover_face_id=body.cover_face_id,
        )
    _changed(st)
    return get_person(person_id, conn)


@router.post("/people/merge", response_model=Ok)
def merge_people(body: MergeIn, conn: Conn, st: St) -> Ok:
    with _user_errors():
        n = ops.merge(conn, body.target_id, body.source_ids)
    _changed(st)
    return Ok(affected=n)


@router.post("/people/{person_id}/split", response_model=PersonOut)
def split_person(person_id: int, body: SplitIn, conn: Conn, st: St) -> PersonOut:
    with _user_errors():
        new_id = ops.split(conn, person_id, body.face_ids, body.name)
    _changed(st)
    return get_person(new_id, conn)


@router.post("/faces/{face_id}/assign", response_model=Ok)
def assign(face_id: int, body: AssignIn, conn: Conn, st: St) -> Ok:
    with _user_errors():
        pid = body.person_id
        if pid is None:
            pid = ops.create_person(conn, body.new_person_name)
        ops.assign_face(conn, face_id, pid)
    _changed(st)
    return Ok(affected=pid)


@router.post("/faces/{face_id}/unassign", response_model=Ok)
def unassign(face_id: int, conn: Conn, st: St) -> Ok:
    with _user_errors():
        ops.unassign_face(conn, face_id)
    _changed(st)
    return Ok()


@router.post("/faces/{face_id}/status", response_model=Ok)
def face_status(face_id: int, body: StatusIn, conn: Conn, st: St) -> Ok:
    with _user_errors():
        ops.set_face_status(conn, face_id, body.status)
    _changed(st)
    return Ok()


@router.post("/faces/{face_id}/suggestion/{decision}", response_model=Ok)
def suggestion(face_id: int, decision: Literal["accept", "reject"], conn: Conn, st: St) -> Ok:
    with _user_errors():
        if decision == "accept":
            ops.accept_suggestion(conn, face_id)
        else:
            ops.reject_suggestion(conn, face_id)
    _changed(st)
    return Ok()


@router.post("/people/regroup", response_model=Ok)
def regroup(st: St, reset: bool = False) -> Ok:
    """Re-run grouping. `reset` rebuilds unnamed groups; names and user choices are kept."""
    if not st.faces.ready():
        raise HTTPException(409, "face model is not installed")
    threading.Thread(target=st.scheduler.regroup, kwargs={"reset": reset}, daemon=True).start()
    return Ok()


@router.get("/people-export")
def people_export(conn: Conn) -> dict[str, Any]:
    return export_people(conn)


@router.post("/people-import")
def people_import(body: dict[str, Any], conn: Conn, st: St) -> dict[str, int]:
    try:
        stats = import_people(conn, body)
    except (ValueError, KeyError) as e:
        raise HTTPException(400, f"invalid export file: {e}") from e
    _changed(st)
    return stats


@router.get("/settings/faces", response_model=FaceSettings)
def get_face_settings(st: St) -> FaceSettings:
    ids = [m.id for m in MODELS.values() if m.task == "face"]
    return FaceSettings(
        backend=st.faces.model_id, available=ids, installed={i: st.faces.models.is_installed(i) for i in ids}
    )


@router.put("/settings/faces", response_model=FaceSettings)
def put_face_settings(body: FaceSettingsIn, conn: Conn, st: St) -> FaceSettings:
    try:
        st.faces.set_backend(body.backend)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    if st.faces.ready():
        faces_stage.enqueue_missing(conn, st.faces.model_id)  # re-analyse with the new backend
        st.scheduler.wake()
    return get_face_settings(st)
