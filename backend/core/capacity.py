"""Embedding-capacity arithmetic.

For an image with ``E`` eligible 8x8 blocks and ``n`` coefficients per block
(default 4):

    theoretical capacity (bits) = floor(H/8) * floor(W/8) * n        (ignores alpha)
    usable capacity (bits)      = E * n
    required bits               = 32 (length header) + 8 * (16 salt + 12 nonce + L + 16 tag)

where ``L`` is the UTF-8 JSON metadata length (AES-GCM ciphertext length == plaintext
length).  Utilisation is ``required / usable``.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np

import config as cfg
from .image_utils import eligible_block_mask, grid_shape

CRYPTO_OVERHEAD_BYTES = cfg.SALT_BYTES + cfg.NONCE_BYTES + cfg.TAG_BYTES  # 44


@dataclass
class CapacityReport:
    height: int
    width: int
    geometric_blocks: int
    eligible_blocks: int
    skipped_blocks: int
    bits_per_block: int
    theoretical_capacity_bits: int
    usable_capacity_bits: int
    usable_capacity_bytes: float
    header_bits: int
    crypto_overhead_bytes: int
    max_metadata_bytes: int           # largest plaintext JSON that still fits
    required_payload_bytes: int | None
    required_bits: int | None
    remaining_bits: int | None
    utilisation_percent: float | None
    blocks_needed: int | None
    fits: bool | None

    def to_dict(self) -> dict:
        return asdict(self)


def required_bits_for(metadata_bytes: int) -> int:
    return cfg.HEADER_BITS + 8 * (CRYPTO_OVERHEAD_BYTES + metadata_bytes)


def compute_capacity(image: np.ndarray, metadata_bytes: int | None = None,
                     bits_per_block: int | None = None) -> CapacityReport:
    n = bits_per_block or len(cfg.MID_FREQUENCY_COORDINATES)
    h, w = image.shape[:2]
    gr, gc = grid_shape(h, w)
    geometric = gr * gc
    eligible = int(eligible_block_mask(image).sum())
    usable = eligible * n
    max_meta = max(0, (usable - cfg.HEADER_BITS) // 8 - CRYPTO_OVERHEAD_BYTES)
    req_bits = req_bytes = remaining = util = blocks = fits = None
    if metadata_bytes is not None:
        req_bytes = CRYPTO_OVERHEAD_BYTES + metadata_bytes
        req_bits = required_bits_for(metadata_bytes)
        remaining = usable - req_bits
        util = round(100.0 * req_bits / usable, 4) if usable else float("inf")
        blocks = -(-req_bits // n)
        fits = req_bits <= usable
    return CapacityReport(
        height=h, width=w, geometric_blocks=geometric, eligible_blocks=eligible,
        skipped_blocks=geometric - eligible, bits_per_block=n,
        theoretical_capacity_bits=geometric * n, usable_capacity_bits=usable,
        usable_capacity_bytes=usable / 8, header_bits=cfg.HEADER_BITS,
        crypto_overhead_bytes=CRYPTO_OVERHEAD_BYTES, max_metadata_bytes=max_meta,
        required_payload_bytes=req_bytes, required_bits=req_bits, remaining_bits=remaining,
        utilisation_percent=util, blocks_needed=blocks, fits=fits,
    )
