import numpy as np
import pytest

PW = "correct horse battery"
META = {"owner_name": "Alice Example", "organization": "Acme"}


def make_image(h=128, w=160, kind="bgr", seed=3):
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:h, 0:w]
    base = np.stack([xx * 255 / w, yy * 255 / h, (xx + yy) * 255 / (h + w)], -1) * 0.8 + 25
    base = np.clip(base + rng.normal(0, 5, base.shape), 0, 255).astype(np.uint8)
    if kind == "gray":
        return base[:, :, 0].copy()
    if kind == "bgra":
        return np.dstack([base, np.full((h, w), 255, np.uint8)])
    return base


@pytest.fixture
def img():
    return make_image()
