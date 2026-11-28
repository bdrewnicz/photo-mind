"""EXIF extraction and capture-date resolution.

Date priority (FR-META-03): DateTimeOriginal -> DateTimeDigitized -> DateTime
-> filename pattern -> file mtime. The chosen source is recorded.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta, timezone
from typing import Any

from PIL import Image, TiffImagePlugin
from PIL.ExifTags import GPSTAGS, IFD, TAGS

_EXIF_DT = "%Y:%m:%d %H:%M:%S"

# e.g. IMG_20230714_153012, PXL_20230714_153012345, 2023-07-14 15.30.12, IMG-20230714-WA0001
_FILENAME_PATTERNS = [
    re.compile(r"(?<!\d)(20\d{2}|19\d{2})(\d{2})(\d{2})[_\-T ]?(\d{2})(\d{2})(\d{2})"),
    re.compile(r"(?<!\d)(20\d{2}|19\d{2})-(\d{2})-(\d{2})[ _T](\d{2})[.:\-](\d{2})[.:\-](\d{2})"),
    re.compile(r"(?<!\d)(20\d{2}|19\d{2})[-_]?(\d{2})[-_]?(\d{2})(?!\d)"),
]


@dataclass
class ExifInfo:
    camera_make: str | None = None
    camera_model: str | None = None
    lens: str | None = None
    focal_mm: float | None = None
    aperture: float | None = None
    exposure_s: float | None = None
    iso: int | None = None
    orientation: int | None = None
    gps_lat: float | None = None
    gps_lon: float | None = None
    gps_alt: float | None = None
    rating: int | None = None
    taken_at: int | None = None  # UTC ms
    taken_offset: int | None = None  # minutes
    taken_source: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["raw_json"] = json.dumps(self.raw, ensure_ascii=False, default=str)
        del d["raw"]
        return d


def _num(v: Any) -> float | None:
    try:
        if isinstance(v, TiffImagePlugin.IFDRational):
            return None if v.denominator == 0 else float(v)
        if isinstance(v, tuple) and len(v) == 2:
            return None if v[1] == 0 else v[0] / v[1]
        return float(v)  # type: ignore[arg-type]
    except (TypeError, ValueError, ZeroDivisionError):
        return None


def _str(v: Any) -> str | None:
    if v is None:
        return None
    if isinstance(v, bytes):
        v = v.decode("utf-8", "replace")
    s = str(v).strip("\x00 ").strip()
    return s or None


def _jsonable(v: Any) -> Any:
    if isinstance(v, bytes):
        return None if len(v) > 64 else v.hex()
    if isinstance(v, TiffImagePlugin.IFDRational):
        return _num(v)
    if isinstance(v, tuple):
        return [_jsonable(x) for x in v]
    if isinstance(v, (int, float, str)) or v is None:
        return v
    return str(v)


def _dms(values: Any, ref: Any) -> float | None:
    try:
        d, m, s = (_num(x) for x in values)
        if d is None or m is None or s is None:
            return None
        deg = d + m / 60 + s / 3600
        if _str(ref) in ("S", "W"):
            deg = -deg
        return deg
    except (TypeError, ValueError):
        return None


def _parse_offset(s: str | None) -> int | None:
    if not s:
        return None
    m = re.fullmatch(r"([+-])(\d{2}):?(\d{2})", s.strip())
    if not m:
        return None
    mins = int(m.group(2)) * 60 + int(m.group(3))
    return mins if m.group(1) == "+" else -mins


def _to_utc_ms(local: datetime, offset_min: int | None) -> int:
    # Without an offset we treat local time as UTC: stable, sortable, displayed as-is.
    tz = timezone(timedelta(minutes=offset_min or 0))
    return int(local.replace(tzinfo=tz).timestamp() * 1000)


def date_from_filename(name: str) -> datetime | None:
    for pat in _FILENAME_PATTERNS:
        m = pat.search(name)
        if not m:
            continue
        parts = [int(x) for x in m.groups()]
        try:
            hms = parts[3:6] if len(parts) >= 6 else [0, 0, 0]
            dt = datetime(parts[0], parts[1], parts[2], hms[0], hms[1], hms[2])
        except ValueError:
            continue
        if 1990 <= dt.year <= datetime.now().year + 1:
            return dt
    return None


def extract(img: Image.Image, filename: str, mtime_ns: int) -> ExifInfo:
    info = ExifInfo()
    try:
        exif = img.getexif()
    except Exception:
        exif = Image.Exif()

    base = {TAGS.get(k, str(k)): v for k, v in exif.items()}
    try:
        sub = {TAGS.get(k, str(k)): v for k, v in exif.get_ifd(IFD.Exif).items()}
    except Exception:
        sub = {}
    try:
        gps = {GPSTAGS.get(k, str(k)): v for k, v in exif.get_ifd(IFD.GPSInfo).items()}
    except Exception:
        gps = {}

    info.raw = {
        k: _jsonable(v)
        for k, v in {**base, **sub, **{f"GPS{k}": v for k, v in gps.items()}}.items()
        if k not in ("MakerNote", "UserComment", "PrintImageMatching")
    }
    info.camera_make = _str(base.get("Make"))
    info.camera_model = _str(base.get("Model"))
    info.lens = _str(sub.get("LensModel"))
    info.focal_mm = _num(sub.get("FocalLength"))
    info.aperture = _num(sub.get("FNumber"))
    info.exposure_s = _num(sub.get("ExposureTime"))
    iso = sub.get("ISOSpeedRatings") or sub.get("PhotographicSensitivity")
    if isinstance(iso, tuple):
        iso = iso[0] if iso else None
    info.iso = int(iso) if isinstance(iso, (int, float)) else None
    o = base.get("Orientation")
    info.orientation = int(o) if isinstance(o, int) else None
    rating = base.get("Rating")
    info.rating = int(rating) if isinstance(rating, int) else None

    if gps:
        info.gps_lat = _dms(gps.get("GPSLatitude"), gps.get("GPSLatitudeRef"))
        info.gps_lon = _dms(gps.get("GPSLongitude"), gps.get("GPSLongitudeRef"))
        alt = _num(gps.get("GPSAltitude"))
        if alt is not None and gps.get("GPSAltitudeRef") in (1, b"\x01"):
            alt = -alt
        info.gps_alt = alt
        if info.gps_lat == 0 and info.gps_lon == 0:  # common "no fix" garbage
            info.gps_lat = info.gps_lon = None

    for tag, src, off_tag in (
        ("DateTimeOriginal", sub, "OffsetTimeOriginal"),
        ("DateTimeDigitized", sub, "OffsetTimeDigitized"),
        ("DateTime", base, "OffsetTime"),
    ):
        raw_dt = _str(src.get(tag))
        if not raw_dt:
            continue
        try:
            local = datetime.strptime(raw_dt[:19], _EXIF_DT)
        except ValueError:
            continue
        if local.year < 1900:
            continue
        info.taken_offset = _parse_offset(_str(sub.get(off_tag)))
        info.taken_at = _to_utc_ms(local, info.taken_offset)
        info.taken_source = "exif"
        break

    if info.taken_at is None:
        fn_dt = date_from_filename(filename)
        if fn_dt is not None:
            info.taken_at = _to_utc_ms(fn_dt, None)
            info.taken_source = "filename"
        else:
            info.taken_at = mtime_ns // 1_000_000
            info.taken_source = "mtime"
    return info


def utc_ms_to_iso(ms: int, offset_min: int | None) -> str:
    tz = timezone(timedelta(minutes=offset_min or 0)) if offset_min is not None else UTC
    return datetime.fromtimestamp(ms / 1000, tz=tz).isoformat()
