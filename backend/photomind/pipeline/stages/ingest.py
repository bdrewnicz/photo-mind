"""`ingest` CPU stage: read the file ONCE, then hash + metadata + thumbnails.

Runs inside a worker process and never touches the database: it returns a plain
dict that the scheduler (single DB writer) persists. Thumbnails are addressed by
content hash, so a duplicate or moved file finds its thumbnails already on disk.
"""

from __future__ import annotations

import traceback
from pathlib import Path
from typing import Any

from blake3 import blake3
from PIL import Image

from photomind.core.paths import DataPaths
from photomind.media import decode, exif, thumbs
from photomind.media.formats import is_raw, mime_for

NAME = "ingest"
VERSION = "1"
# Sub-stages recorded in stage_status for the UI/progress model.
RECORDS = {"metadata": "1", "thumbs": "1"}

MAX_FILE_BYTES = 512 * 1024 * 1024


def ingest_file(abs_path: str, mtime_ns: int, data_root: str) -> dict[str, Any]:
    """Process a single file. Never raises; failures are returned as {'error': ...}."""
    try:
        p = Path(abs_path)
        size = p.stat().st_size
        if size > MAX_FILE_BYTES:
            return {"error": f"file too large ({size} bytes)"}
        with open(p, "rb") as f:  # read-only, originals are never written
            data = f.read()
        content_hash = blake3(data).digest()
        hex_hash = content_hash.hex()
        mime = mime_for(p) or "application/octet-stream"
        paths = DataPaths(Path(data_root))

        result: dict[str, Any] = {"content_hash": content_hash, "mime": mime}

        if is_raw(p):
            pixel_source = decode.open_image(decode.raw_preview_bytes(data))
            # Many RAWs are TIFF containers Pillow can read EXIF from; else use the preview's.
            try:
                exif_source = decode.open_image(data)
            except decode.DecodeError:
                exif_source = pixel_source
        else:
            exif_source = pixel_source = decode.open_image(data)
        try:
            info = exif.extract(exif_source, p.name, mtime_ns)
        except Exception:
            info = exif.extract(pixel_source, p.name, mtime_ns)
        result["exif"] = info.to_dict()

        width, height = decode.oriented_size(pixel_source)
        result["width"], result["height"] = width, height

        thumb_paths = {s: paths.thumb_path(hex_hash, s) for s in thumbs.SIZES}
        if all(tp.exists() for tp in thumb_paths.values()):
            # Already present (duplicate / move / re-index): read dims from headers only.
            existing = []
            for s, tp in thumb_paths.items():
                with Image.open(tp) as t:
                    existing.append(
                        {"size": s, "width": t.width, "height": t.height, "bytes": tp.stat().st_size}
                    )
            result["thumbs"] = existing
        else:
            img = decode.decode_for_preview(pixel_source, max(thumbs.SIZES))
            result["thumbs"] = [t.__dict__ for t in thumbs.make_thumbnails(img, thumb_paths)]
        return result
    except decode.DecodeError as e:
        return {"error": f"decode: {e}"}
    except OSError as e:
        return {"error": f"io: {e}"}
    except Exception as e:  # never kill the worker
        return {"error": f"{type(e).__name__}: {e}", "trace": traceback.format_exc(limit=5)}
