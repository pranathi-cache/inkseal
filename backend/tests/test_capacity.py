import numpy as np

import config as cfg
from core.capacity import CRYPTO_OVERHEAD_BYTES, compute_capacity, required_bits_for
from helpers import textured


def test_opaque_capacity_formula():
    img = textured(100, 203)               # 12 x 25 blocks
    cap = compute_capacity(img)
    assert cap.geometric_blocks == 12 * 25 == cap.eligible_blocks
    assert cap.usable_capacity_bits == 12 * 25 * 4 == cap.theoretical_capacity_bits
    assert cap.usable_capacity_bytes == 150.0
    assert cap.skipped_blocks == 0


def test_overhead_accounting():
    assert CRYPTO_OVERHEAD_BYTES == 16 + 12 + 16
    assert required_bits_for(100) == 32 + 8 * (44 + 100)
    cap = compute_capacity(textured(256, 256), metadata_bytes=100)
    assert cap.required_payload_bytes == 144 and cap.required_bits == 1184
    assert cap.remaining_bits == cap.usable_capacity_bits - 1184
    assert np.isclose(cap.utilisation_percent, 100 * 1184 / cap.usable_capacity_bits, atol=1e-3)
    assert cap.fits and cap.blocks_needed == 296


def test_does_not_fit_and_max_metadata():
    cap = compute_capacity(textured(64, 64), metadata_bytes=100)
    assert cap.fits is False and cap.remaining_bits < 0
    big = compute_capacity(textured(256, 256))
    m = big.max_metadata_bytes
    assert required_bits_for(m) <= big.usable_capacity_bits < required_bits_for(m + 1) + 8


def test_transparency_aware_capacity():
    img = textured(64, 64, "bgra")
    img[0:8, 0:8, 3] = 0           # fully transparent block
    img[8:16, 8:16, 3] = 254       # partially transparent block (one value is enough to skip... all 64 are 254)
    img[20, 40, 3] = 200           # single translucent pixel inside block (2, 5)
    cap = compute_capacity(img)
    assert cap.geometric_blocks == 64 and cap.eligible_blocks == 61 and cap.skipped_blocks == 3
    assert cap.usable_capacity_bits == 61 * 4 and cap.theoretical_capacity_bits == 64 * 4


def test_bits_per_block_follows_configuration():
    assert compute_capacity(textured(64, 64)).bits_per_block == len(cfg.MID_FREQUENCY_COORDINATES) == 4
