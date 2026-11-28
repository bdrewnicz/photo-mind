from __future__ import annotations

from pathlib import PurePath

RASTER_EXTS = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".jpe": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".heic": "image/heic",
    ".heif": "image/heif",
    ".avif": "image/avif",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
    ".bmp": "image/bmp",
    ".gif": "image/gif",
}

RAW_EXTS = {
    ".cr2": "image/x-canon-cr2",
    ".cr3": "image/x-canon-cr3",
    ".nef": "image/x-nikon-nef",
    ".arw": "image/x-sony-arw",
    ".dng": "image/x-adobe-dng",
    ".orf": "image/x-olympus-orf",
    ".raf": "image/x-fuji-raf",
    ".rw2": "image/x-panasonic-rw2",
}

SUPPORTED_EXTS = RASTER_EXTS | RAW_EXTS


def mime_for(path: str | PurePath) -> str | None:
    return SUPPORTED_EXTS.get(PurePath(path).suffix.lower())


def is_raw(path: str | PurePath) -> bool:
    return PurePath(path).suffix.lower() in RAW_EXTS
