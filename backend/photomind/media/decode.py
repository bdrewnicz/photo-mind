"""Decode any supported file (from bytes already in memory) into an oriented sRGB PIL image.

Large JPEGs use DCT-domain downscaling (`draft`) so we never fully decode a 50 MP image
just to produce a 1024 px preview. RAW files use the embedded JPEG preview when present.
"""

from __future__ import annotations

import io

import pillow_heif
from PIL import Image, ImageCms, ImageOps

pillow_heif.register_heif_opener()

Image.MAX_IMAGE_PIXELS = 250_000_000  # decompression-bomb guard (~250 MP)

_SRGB = ImageCms.createProfile("sRGB")


class DecodeError(Exception):
    pass


def _to_srgb(img: Image.Image) -> Image.Image:
    icc = img.info.get("icc_profile")
    if icc:
        try:
            src = ImageCms.ImageCmsProfile(io.BytesIO(icc))
            mode = "RGB" if img.mode not in ("RGB", "RGBA") else img.mode
            if img.mode != mode:
                img = img.convert(mode)
            converted = ImageCms.profileToProfile(img, src, _SRGB, outputMode=mode)
            if converted is not None:
                img = converted
        except (ImageCms.PyCMSError, OSError, ValueError):
            pass  # fall back to treating pixels as sRGB
    if img.mode == "RGBA" or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        bg = Image.new("RGB", rgba.size, (255, 255, 255))
        bg.paste(rgba, mask=rgba.getchannel("A"))
        return bg
    if img.mode != "RGB":
        img = img.convert("RGB")
    return img


def open_image(data: bytes) -> Image.Image:
    """Open (lazily) a raster image from bytes. Raises DecodeError."""
    try:
        img = Image.open(io.BytesIO(data))
        img.seek(0)  # first frame for GIF / multi-page TIFF
        return img
    except (OSError, ValueError, Image.DecompressionBombError, SyntaxError) as e:
        raise DecodeError(str(e)) from e


def raw_preview_bytes(data: bytes) -> bytes:
    """Return a JPEG/bitmap preview for a RAW file: embedded thumbnail, else full demosaic."""
    import rawpy

    try:
        with rawpy.imread(io.BytesIO(data)) as raw:  # type: ignore[arg-type]
            try:
                thumb = raw.extract_thumb()
                if thumb.format == rawpy.ThumbFormat.JPEG:
                    return bytes(thumb.data)
                buf = io.BytesIO()
                Image.fromarray(thumb.data).save(buf, format="PNG")  # type: ignore[arg-type]
                return buf.getvalue()
            except (rawpy.LibRawNoThumbnailError, rawpy.LibRawUnsupportedThumbnailError):
                rgb = raw.postprocess(use_camera_wb=True, half_size=True)
                buf = io.BytesIO()
                Image.fromarray(rgb).save(buf, format="PNG")
                return buf.getvalue()
    except Exception as e:  # rawpy raises a variety of LibRaw errors
        raise DecodeError(f"raw decode failed: {e}") from e


def decode_for_preview(img: Image.Image, max_side: int) -> Image.Image:
    """Decode `img` (opened lazily) to an oriented sRGB image no larger than ~2x max_side."""
    try:
        if img.format == "JPEG":
            img.draft("RGB", (max_side, max_side))
        img.load()
        img = ImageOps.exif_transpose(img) or img
        img = _to_srgb(img)
    except (OSError, ValueError, Image.DecompressionBombError, SyntaxError) as e:
        raise DecodeError(str(e)) from e
    return img


def oriented_size(img: Image.Image) -> tuple[int, int]:
    """Full-resolution size after EXIF orientation, without decoding pixels."""
    w, h = img.size
    try:
        orientation = img.getexif().get(0x0112, 1)
    except Exception:
        orientation = 1
    if orientation in (5, 6, 7, 8):
        return h, w
    return w, h
