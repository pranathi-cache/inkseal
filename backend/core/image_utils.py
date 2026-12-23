"""Image decoding, colour handling, block geometry and rendering helpers.

Internal image representation (OpenCV convention, always ``uint8``):

=========  ===========  =============================================
kind       shape        notes
=========  ===========  =============================================
``gray``   (H, W)       Y == the image itself, no colour conversion
``bgr``    (H, W, 3)    BGR -> YCrCb for embedding
``bgra``   (H, W, 4)   colour as above, alpha carried through untouched
=========  ===========  =============================================

Colour-space conversions (documented per the specification)
-----------------------------------------------------------
1. ``BGR -> YCrCb`` (``cv2.COLOR_BGR2YCrCb``, ITU-R BT.601 full range): isolates
   luminance (Y) so only brightness detail is modified; the eye is less sensitive to
   small luminance changes in textured regions than to chroma shifts.  Done on
   every embed/extract call so both sides read exactly the same Y definition.
2. ``YCrCb -> BGR``: returns the modified Y with the *original* Cr/Cb to a displayable
   image.  The conversion is rounded to 8 bits, so the Y re-derived from the output
   differs slightly from the intended Y; embed.py closes this loop (see watermark.py).
3. Alpha (BGRA) is split off before conversion and re-attached bit-exactly.

Decoding policy
---------------
PNG and JPEG only (verified by Pillow's content sniffing, not the file name).  8-bit
only: 16-bit and float images are rejected.  Palette images become RGB(A); grey+alpha
('LA') becomes BGRA with the grey replicated; CMYK JPEG becomes RGB.  EXIF orientation
is *not* applied, so pixel coordinates always match the stored file.
"""
from __future__ import annotations

import base64
import io

import cv2
import numpy as np
from PIL import Image, UnidentifiedImageError

import config as cfg
from .validation import (InvalidImageError, UnsupportedFormatError, validate_image_array)

Image.MAX_IMAGE_PIXELS = cfg.MAX_IMAGE_PIXELS * 2  # Pillow's own bomb guard; we check exactly below


def image_kind(image: np.ndarray) -> str:
    if image.ndim == 2:
        return "gray"
    return "bgr" if image.shape[2] == 3 else "bgra"


# ---------------------------------------------------------------- decode/encode
def decode_image(data: bytes) -> np.ndarray:
    """Decode PNG/JPEG bytes into the internal uint8 representation."""
    try:
        img = Image.open(io.BytesIO(data))
        fmt = (img.format or "").upper()
        if fmt not in cfg.ALLOWED_IMAGE_FORMATS:
            raise UnsupportedFormatError(
                f"Unsupported image format {fmt or 'unknown'!r}. Only PNG and JPEG are accepted."
            )
        w, h = img.size
        if w * h > cfg.MAX_IMAGE_PIXELS:
            raise InvalidImageError(f"Image exceeds the {cfg.MAX_IMAGE_PIXELS // 1_000_000} megapixel limit.")
        mode = img.mode
        if mode in ("I", "I;16", "I;16B", "I;16L", "F"):
            raise InvalidImageError("Only 8-bit images are supported (16-bit/float rejected).")
        if mode == "P":
            mode = "RGBA" if "transparency" in img.info else "RGB"
        elif mode == "LA":
            mode = "RGBA"
        elif mode in ("CMYK", "YCbCr", "LAB", "HSV", "1", "PA", "RGBa", "La"):
            mode = "RGBA" if mode in ("PA", "RGBa", "La") else ("L" if mode == "1" else "RGB")
        img = img.convert(mode)
        arr = np.asarray(img)
    except (UnsupportedFormatError, InvalidImageError):
        raise
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError, SyntaxError) as exc:
        raise UnsupportedFormatError("File is not a readable PNG or JPEG image.") from exc
    if arr.dtype != np.uint8:
        raise InvalidImageError("Only 8-bit images are supported.")
    if arr.ndim == 3:
        arr = arr[:, :, [2, 1, 0]] if arr.shape[2] == 3 else arr[:, :, [2, 1, 0, 3]]  # RGB(A) -> BGR(A)
    arr = np.ascontiguousarray(arr)
    return validate_image_array(arr)


def encode_png(image: np.ndarray, compression: int = 3) -> bytes:
    ok, buf = cv2.imencode(".png", image, [cv2.IMWRITE_PNG_COMPRESSION, compression])
    if not ok:
        raise InvalidImageError("PNG encoding failed.")
    return buf.tobytes()


def encode_jpeg(image: np.ndarray, quality: int) -> bytes:
    """JPEG-encode (alpha dropped) — used by robustness experiments."""
    img = image[:, :, :3] if image.ndim == 3 else image
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, int(quality)])
    return buf.tobytes()


def to_data_uri(png_bytes: bytes, mime: str = "image/png") -> str:
    return f"data:{mime};base64,{base64.b64encode(png_bytes).decode('ascii')}"


def make_preview(image: np.ndarray, max_side: int = cfg.PREVIEW_MAX_SIDE) -> np.ndarray:
    h, w = image.shape[:2]
    s = max(h, w)
    if s <= max_side:
        return image
    f = max_side / s
    return cv2.resize(image, (max(1, int(w * f)), max(1, int(h * f))), interpolation=cv2.INTER_AREA)


# ---------------------------------------------------------------- colour split
def split_channels(image: np.ndarray):
    """Return (kind, Y uint8, (Cr, Cb) or None, alpha or None)."""
    kind = image_kind(image)
    if kind == "gray":
        return kind, image, None, None
    bgr = np.ascontiguousarray(image[:, :, :3])
    ycrcb = cv2.cvtColor(bgr, cv2.COLOR_BGR2YCrCb)
    alpha = np.ascontiguousarray(image[:, :, 3]) if kind == "bgra" else None
    return kind, np.ascontiguousarray(ycrcb[:, :, 0]), (ycrcb[:, :, 1].copy(), ycrcb[:, :, 2].copy()), alpha


def luminance(image: np.ndarray) -> np.ndarray:
    return split_channels(image)[1]


def merge_channels(kind: str, y: np.ndarray, chroma, alpha) -> np.ndarray:
    if kind == "gray":
        return y.copy()
    ycrcb = np.dstack([y, chroma[0], chroma[1]])
    bgr = cv2.cvtColor(ycrcb, cv2.COLOR_YCrCb2BGR)
    return np.dstack([bgr, alpha]) if kind == "bgra" else bgr


def alpha_plane(image: np.ndarray):
    return image[:, :, 3] if image_kind(image) == "bgra" else None


# ------------------------------------------------------------------ geometry
def grid_shape(h: int, w: int) -> tuple[int, int]:
    return h // cfg.BLOCK_SIZE, w // cfg.BLOCK_SIZE


def to_blocks(plane: np.ndarray) -> np.ndarray:
    """(H, W) -> (R, C, 8, 8) non-overlapping blocks; edge remainder (H%8, W%8) is ignored."""
    n = cfg.BLOCK_SIZE
    r, c = grid_shape(*plane.shape)
    return plane[: r * n, : c * n].reshape(r, n, c, n).swapaxes(1, 2)


def block_pixel_mask(shape: tuple[int, int], rows: np.ndarray, cols: np.ndarray) -> np.ndarray:
    """Boolean (H, W) mask covering the pixels of the listed blocks."""
    n = cfg.BLOCK_SIZE
    grid = np.zeros(grid_shape(*shape), dtype=bool)
    grid[rows, cols] = True
    mask = np.zeros(shape, dtype=bool)
    r, c = grid.shape
    mask[: r * n, : c * n] = np.repeat(np.repeat(grid, n, axis=0), n, axis=1)
    return mask


def eligible_block_mask(image: np.ndarray) -> np.ndarray:
    """(R, C) bool: full 8x8 blocks that may carry data.

    Opaque images: every complete block.  BGRA: only blocks whose 64 alpha values are
    all 255 (partially/fully transparent blocks are skipped).
    """
    h, w = image.shape[:2]
    r, c = grid_shape(h, w)
    a = alpha_plane(image)
    if a is None:
        return np.ones((r, c), dtype=bool)
    return np.all(to_blocks(a) == 255, axis=(2, 3))


# ----------------------------------------------------------------- safe casts
def safe_uint8(x: np.ndarray) -> np.ndarray:
    """Float -> uint8 with NaN handling, rounding to nearest and saturation."""
    return np.clip(np.rint(np.nan_to_num(x, nan=0.0, posinf=255.0, neginf=0.0)), 0, 255).astype(np.uint8)


def difference_heatmap(original: np.ndarray, modified: np.ndarray):
    """Return (heatmap BGR uint8, gain, max_abs_diff, abs_diff HxW float).

    The absolute difference (mean over colour channels, alpha ignored) is amplified so
    that its maximum maps to full scale, then coloured white (no change) to crimson (largest change).  ``gain`` is reported so
    the amplification is never hidden.
    """
    a = original[:, :, :3] if original.ndim == 3 else original
    b = modified[:, :, :3] if modified.ndim == 3 else modified
    d = np.abs(a.astype(np.float64) - b.astype(np.float64))
    if d.ndim == 3:
        d = d.mean(axis=2)
    mx = float(d.max()) if d.size else 0.0
    gain = 255.0 / mx if mx > 0 else 1.0
    t = np.clip(d * gain / 255.0, 0.0, 1.0)[..., None] ** 0.6   # gamma < 1 keeps small changes visible
    paper = np.array([255.0, 255.0, 255.0])            # BGR: no difference
    crimson = np.array([30.0, 30.0, 200.0])            # BGR of #C81E1E: largest difference
    heat = safe_uint8(paper * (1.0 - t) + crimson * t)
    return heat, gain, mx, d
