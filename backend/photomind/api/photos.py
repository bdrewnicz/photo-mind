"""Photo listing (keyset paging), details, thumbnails and originals."""

from __future__ import annotations

import base64
import json
import sqlite3
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse

from photomind.api.deps import AppState, db, state
from photomind.api.schemas import DescriptionOut, FileInfo, PhotoDetail, PhotoItem, PhotoPage, Place
from photomind.core import settings as app_settings
from photomind.media.thumbs import SIZES
from photomind.search.filters import people_clause

router = APIRouter(prefix="/api", tags=["photos"])
Conn = Annotated[sqlite3.Connection, Depends(db)]
St = Annotated[AppState, Depends(state)]


def _enc_cursor(sort_ts: int, pid: int) -> str:
    return base64.urlsafe_b64encode(f"{sort_ts}:{pid}".encode()).decode()


def _dec_cursor(c: str) -> tuple[int, int]:
    try:
        a, b = base64.urlsafe_b64decode(c.encode()).decode().split(":")
        return int(a), int(b)
    except (ValueError, UnicodeDecodeError) as e:
        raise HTTPException(400, "bad cursor") from e


@router.get("/photos", response_model=PhotoPage)
def list_photos(
    conn: Conn,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 200,
    order: Literal["desc", "asc"] = "desc",
    root_id: int | None = None,
    date_from: int | None = None,
    date_to: int | None = None,
    person: Annotated[list[int] | None, Query()] = None,
    person_mode: Literal["all", "any"] = "all",
    min_people: int | None = None,
    with_total: bool = False,
) -> PhotoPage:
    where = ["p.status='active'"]
    args: list[object] = []
    if person:
        sql, a = people_clause(person, person_mode)
        where.append(sql)
        args += a
    if min_people is not None:
        where.append("p.face_count >= ?")
        args.append(min_people)
    if root_id is not None:
        where.append(
            "EXISTS (SELECT 1 FROM files f WHERE f.photo_id=p.id AND f.root_id=? AND f.status='present')"
        )
        args.append(root_id)
    if date_from is not None:
        where.append("p.sort_ts >= ?")
        args.append(date_from)
    if date_to is not None:
        where.append("p.sort_ts < ?")
        args.append(date_to)
    filter_sql = " AND ".join(where)
    filter_args = list(args)
    if cursor:
        ts, pid = _dec_cursor(cursor)
        op = "<" if order == "desc" else ">"
        where.append(f"(p.sort_ts, p.id) {op} (?, ?)")
        args += [ts, pid]
    direction = "DESC" if order == "desc" else "ASC"
    rows = conn.execute(
        f"""SELECT p.id, p.content_hash, p.width, p.height, p.aspect, p.taken_at, p.taken_offset,
                   p.sort_ts
            FROM photos p WHERE {" AND ".join(where)}
            ORDER BY p.sort_ts {direction}, p.id {direction} LIMIT ?""",
        (*args, limit + 1),
    ).fetchall()
    has_more = len(rows) > limit
    rows = rows[:limit]
    items = [
        PhotoItem(
            id=r["id"],
            hash=r["content_hash"].hex(),
            width=r["width"],
            height=r["height"],
            aspect=r["aspect"],
            taken_at=r["taken_at"],
            taken_offset=r["taken_offset"],
        )
        for r in rows
    ]
    nxt = _enc_cursor(rows[-1]["sort_ts"], rows[-1]["id"]) if has_more and rows else None
    total = None
    if with_total:
        total = conn.execute(f"SELECT COUNT(*) FROM photos p WHERE {filter_sql}", filter_args).fetchone()[0]
    return PhotoPage(items=items, next_cursor=nxt, total=total)


@router.get("/photos/{photo_id}", response_model=PhotoDetail)
def photo_detail(photo_id: int, conn: Conn, st: St) -> PhotoDetail:
    r = conn.execute(
        """SELECT p.*, m.camera_make, m.camera_model, m.lens, m.focal_mm, m.aperture, m.exposure_s,
                  m.iso, m.gps_lat, m.gps_lon, pl.country_code, pl.admin1, pl.admin2, pl.city,
                  m.place_id
           FROM photos p LEFT JOIN photo_metadata m ON m.photo_id=p.id
           LEFT JOIN places pl ON pl.id=m.place_id WHERE p.id=?""",
        (photo_id,),
    ).fetchone()
    if r is None:
        raise HTTPException(404, "photo not found")
    files = [
        FileInfo(
            id=f["id"],
            root_id=f["root_id"],
            path=str(Path(f["path"]) / f["rel_path"]),
            size=f["size"],
            status=f["status"],
        )
        for f in conn.execute(
            "SELECT f.id, f.root_id, f.rel_path, f.size, f.status, r.path FROM files f "
            "JOIN library_roots r ON r.id=f.root_id WHERE f.photo_id=? ORDER BY f.status!='present', f.id",
            (photo_id,),
        )
    ]
    stages = {
        s: st for s, st in conn.execute("SELECT stage, state FROM stage_status WHERE photo_id=?", (photo_id,))
    }
    description, description_state = _description(conn, photo_id)
    # The photo the user is looking at jumps the description / translation queue.
    bumped = conn.execute(
        "UPDATE jobs SET priority=10 WHERE photo_id=? AND stage IN ('describe','localize') "
        "AND state='queued' AND priority > 10",
        (photo_id,),
    ).rowcount
    if bumped:
        st.scheduler.wake()
    place = None
    if r["place_id"] is not None:
        place = Place(country_code=r["country_code"], admin1=r["admin1"], admin2=r["admin2"], city=r["city"])
    return PhotoDetail(
        id=r["id"],
        hash=r["content_hash"].hex(),
        mime=r["mime"],
        width=r["width"],
        height=r["height"],
        taken_at=r["taken_at"],
        taken_offset=r["taken_offset"],
        taken_source=r["taken_source"],
        status=r["status"],
        added_at=r["added_at"],
        camera_make=r["camera_make"],
        camera_model=r["camera_model"],
        lens=r["lens"],
        focal_mm=r["focal_mm"],
        aperture=r["aperture"],
        exposure_s=r["exposure_s"],
        iso=r["iso"],
        gps_lat=r["gps_lat"],
        gps_lon=r["gps_lon"],
        place=place,
        files=files,
        stages=stages,
        description=description,
        description_state=description_state,
    )


def _description(conn: sqlite3.Connection, photo_id: int) -> tuple[DescriptionOut | None, str]:
    lang = app_settings.load(conn).language
    d = conn.execute(
        "SELECT caption, data_json, model_id, created_at FROM descriptions WHERE photo_id=?", (photo_id,)
    ).fetchone()
    if d is None:
        job = conn.execute(
            "SELECT state FROM jobs WHERE stage='describe' AND photo_id=?", (photo_id,)
        ).fetchone()
        state = "failed" if job and job[0] == "failed" else ("queued" if job else "none")
        return None, state
    details = json.loads(d["data_json"])
    out = DescriptionOut(
        lang="en",
        caption=d["caption"],
        tags=details.get("tags", []),
        model_id=d["model_id"],
        translation_pending=lang != "en",
        details=details,
    )
    if lang != "en":
        loc = conn.execute(
            "SELECT caption, tags_json, source_at FROM description_i18n WHERE photo_id=? AND lang=?",
            (photo_id, lang),
        ).fetchone()
        if loc is not None and loc["source_at"] == d["created_at"]:
            out.lang, out.caption, out.tags = lang, loc["caption"], json.loads(loc["tags_json"])
            out.translation_pending = False
    return out, "done"


_IMMUTABLE = {"Cache-Control": "public, max-age=31536000, immutable"}


@router.get("/thumbs/{content_hash}/{size}")
def thumbnail(content_hash: str, size: int, st: St) -> FileResponse:
    if size not in SIZES or len(content_hash) != 64 or any(c not in "0123456789abcdef" for c in content_hash):
        raise HTTPException(404)
    p = st.paths.thumb_path(content_hash, size)
    if not p.is_file():
        raise HTTPException(404)
    return FileResponse(p, media_type="image/webp", headers=_IMMUTABLE)


@router.get("/photos/{photo_id}/original")
def original(photo_id: int, conn: Conn) -> FileResponse:
    """Streams the original read-only. Only paths of indexed files inside a registered root."""
    rows = conn.execute(
        "SELECT r.path AS root, f.rel_path FROM files f JOIN library_roots r ON r.id=f.root_id "
        "WHERE f.photo_id=? AND f.status='present' ORDER BY f.id",
        (photo_id,),
    ).fetchall()
    for row in rows:
        root = Path(row["root"]).resolve()
        p = (root / row["rel_path"]).resolve()
        if p.is_relative_to(root) and p.is_file():
            mime = conn.execute("SELECT mime FROM photos WHERE id=?", (photo_id,)).fetchone()[0]
            return FileResponse(p, media_type=mime, filename=p.name, content_disposition_type="inline")
    raise HTTPException(404, "original not available")
