from __future__ import annotations

from typing import Any

from pydantic import BaseModel


class Health(BaseModel):
    status: str
    version: str


class RootIn(BaseModel):
    path: str
    label: str | None = None


class Root(BaseModel):
    id: int
    path: str
    label: str | None
    enabled: bool
    last_scan_at: int | None
    online: bool
    file_count: int
    photo_count: int


class PhotoItem(BaseModel):
    id: int
    hash: str
    width: int | None
    height: int | None
    aspect: float | None
    taken_at: int | None
    taken_offset: int | None


class PhotoPage(BaseModel):
    items: list[PhotoItem]
    next_cursor: str | None
    total: int | None = None


class FileInfo(BaseModel):
    id: int
    root_id: int
    path: str
    size: int
    status: str


class Place(BaseModel):
    country_code: str | None
    admin1: str | None
    admin2: str | None
    city: str | None


class DescriptionOut(BaseModel):
    lang: str  # language of caption/tags actually returned
    caption: str
    tags: list[str]
    model_id: str
    translation_pending: bool  # requested language not available yet (shown in English)
    details: dict[str, Any]  # structured English description


class PhotoDetail(BaseModel):
    id: int
    hash: str
    mime: str
    width: int | None
    height: int | None
    taken_at: int | None
    taken_offset: int | None
    taken_source: str | None
    status: str
    added_at: int
    camera_make: str | None = None
    camera_model: str | None = None
    lens: str | None = None
    focal_mm: float | None = None
    aperture: float | None = None
    exposure_s: float | None = None
    iso: int | None = None
    gps_lat: float | None = None
    gps_lon: float | None = None
    place: Place | None = None
    files: list[FileInfo]
    stages: dict[str, str]
    description: DescriptionOut | None = None
    description_state: str = "none"  # none|queued|done|failed


class JobsSummary(BaseModel):
    jobs: dict[str, dict[str, int]]
    paused: list[str]
    scan: dict[str, Any] | None


class Stats(BaseModel):
    photos: int
    photos_missing: int
    files: int
    files_unreadable: int
    roots: int
    thumbs_bytes: int
    places: int


class Ok(BaseModel):
    ok: bool = True
    affected: int | None = None
