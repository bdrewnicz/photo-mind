"""Thumbnail derivatives (WebP), written atomically under the data dir."""

from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

SIZES = (256, 1024)
QUALITY = {256: 80, 1024: 85}


@dataclass
class ThumbInfo:
    size: int
    width: int
    height: int
    bytes: int


def atomic_save(img: Image.Image, dest: Path, **save_kwargs: object) -> int:
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=dest.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            img.save(f, **save_kwargs)  # type: ignore[arg-type]
        os.replace(tmp, dest)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return dest.stat().st_size


def make_thumbnails(img: Image.Image, path_for_size: dict[int, Path]) -> list[ThumbInfo]:
    """`img` must already be oriented sRGB. Generates largest first, then downsizes from it."""
    out: list[ThumbInfo] = []
    src = img
    for size in sorted(SIZES, reverse=True):
        t = src.copy()
        t.thumbnail((size, size), Image.Resampling.LANCZOS, reducing_gap=3.0)
        n = atomic_save(t, path_for_size[size], format="WEBP", quality=QUALITY[size], method=4)
        out.append(ThumbInfo(size=size, width=t.width, height=t.height, bytes=n))
        src = t
    return out
