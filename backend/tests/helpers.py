"""Shared test helpers: deterministic textured images."""
import cv2
import numpy as np

import config as cfg
from core.image_utils import encode_png

PASSWORD = "correct horse battery"
META = {"owner_name": "Alice Example", "email": "alice@example.org", "organization": "Example Studio"}


def textured(h=192, w=256, kind="bgr", seed=1):
    rng = np.random.default_rng(seed)
    y, x = np.mgrid[0:h, 0:w]
    base = 120 + 50 * np.sin(x / 23.0) * np.cos(y / 31.0)
    tex = cv2.GaussianBlur(rng.normal(0, 28, (h, w)).astype(np.float32), (0, 0), 1.3)
    chans = [np.clip(base + tex + o, 0, 255) for o in (0, 18, -12)]
    bgr = np.dstack(chans).astype(np.uint8)
    if kind == "gray":
        return np.ascontiguousarray(bgr[:, :, 1])
    if kind == "bgra":
        return np.dstack([bgr, np.full((h, w), 255, np.uint8)])
    return bgr


def png_bytes(img):
    return encode_png(img)
