"""Image-quality metrics (visual fidelity only — NOT integrity or robustness evidence).

    MSE  = mean((a - b)^2)
    PSNR = 10 * log10(255^2 / MSE)    (inf when MSE == 0)
    SSIM = skimage.metrics.structural_similarity (7x7 uniform window, data_range=255),
           averaged over colour channels when present.

For BGRA images, metrics use the colour channels only; alpha is preserved bit-exactly
and is reported separately by the pipeline.
"""
from __future__ import annotations

import math

import numpy as np
from skimage.metrics import structural_similarity

MAX_PIXEL = 255.0


def _colour(img: np.ndarray) -> np.ndarray:
    return img[:, :, :3] if img.ndim == 3 and img.shape[2] == 4 else img


def _check_pair(a: np.ndarray, b: np.ndarray) -> None:
    if a.shape != b.shape:
        raise ValueError(f"Image shapes differ: {a.shape} vs {b.shape}")


def mse(a: np.ndarray, b: np.ndarray) -> float:
    a, b = _colour(a), _colour(b)
    _check_pair(a, b)
    return float(np.mean((a.astype(np.float64) - b.astype(np.float64)) ** 2))


def psnr(a: np.ndarray, b: np.ndarray) -> float:
    m = mse(a, b)
    return math.inf if m == 0 else 10.0 * math.log10(MAX_PIXEL ** 2 / m)


def ssim(a: np.ndarray, b: np.ndarray) -> float:
    a, b = _colour(a), _colour(b)
    _check_pair(a, b)
    if min(a.shape[:2]) < 7:
        raise ValueError("SSIM needs images of at least 7x7 pixels.")
    ch = 2 if a.ndim == 3 else None
    return float(structural_similarity(a, b, channel_axis=ch, data_range=255))


def compare_images(original: np.ndarray, modified: np.ndarray) -> dict:
    """Full metric set: overall MSE/PSNR/SSIM plus per-channel PSNR (B, G, R) when colour."""
    out = {
        "mse": mse(original, modified),
        "psnr_db": psnr(original, modified),
        "ssim": ssim(original, modified),
    }
    a, b = _colour(original), _colour(modified)
    if a.ndim == 3:
        out["channel_psnr_db"] = {
            name: psnr(a[:, :, i], b[:, :, i]) for i, name in enumerate(("blue", "green", "red"))
        }
    out["max_abs_pixel_difference"] = int(np.max(np.abs(a.astype(np.int16) - b.astype(np.int16)))) if a.size else 0
    out["changed_pixel_percent"] = float(100.0 * np.mean(np.any(a != b, axis=-1) if a.ndim == 3 else a != b))
    return out


def json_safe(x):
    """Replace non-finite floats (JSON cannot represent inf/nan) with None, recursively."""
    if isinstance(x, float):
        return x if math.isfinite(x) else None
    if isinstance(x, dict):
        return {k: json_safe(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [json_safe(v) for v in x]
    if isinstance(x, np.generic):
        return json_safe(x.item())
    return x
