"""Block-level inspection used by /api/inspect and `cli.py inspect` (real computed values only)."""
import struct

import numpy as np

from . import config
from .core.errors import ValidationError
from .core.image_utils import as_image, bgr_to_ycrcb, luminance, opaque_block_mask
from .core.qim import qim_decode, qim_encode, qim_index
from .core.transforms import (all_transforms, block_transform_kind, forward_blocks, idct2, idst2, ihybrid2,
                              split_blocks)
from .core.validation import validate_alpha, validate_mode
from .core.watermark import _read_bits, bits_to_bytes


def _m(a):
    return np.asarray(a, dtype=np.float64).round(6).tolist()


def inspect_block(original, watermarked, row, col, mode, alpha):
    o, w = as_image(original), as_image(watermarked)
    mode, alpha = validate_mode(mode), validate_alpha(alpha)
    if o.shape != w.shape:
        raise ValidationError(f"Original ({o.shape[1]}x{o.shape[0]}) and watermarked ({w.shape[1]}x{w.shape[0]}) images differ in size.")
    R, C = o.shape[0] // 8, o.shape[1] // 8
    if not (0 <= row < R and 0 <= col < C):
        raise ValidationError(f"Block ({row}, {col}) is outside the {R}x{C} block grid.")
    ys, xs = slice(row * 8, row * 8 + 8), slice(col * 8, col * 8 + 8)

    yo, yw = luminance(o), luminance(w)
    bo, bw = yo[ys, xs], yw[ys, xs]
    mats = all_transforms(bo)
    # mode-aware transform of this block *at its grid position* (checkerboard depends on (row+col))
    co_grid = forward_blocks(split_blocks(yo), mode)[row, col]
    cw_grid = forward_blocks(split_blocks(yw), mode)[row, col]

    mask = opaque_block_mask(o)
    eligible_flat = np.flatnonzero(mask.reshape(-1))
    flat_index = row * C + col
    eligible = bool(mask[row, col])
    rank = int(np.searchsorted(eligible_flat, flat_index)) if eligible else None

    # Does this block carry payload bits?  Decide from the watermark header in the watermarked image.
    carries, stream_bits = False, None
    cwa = forward_blocks(split_blocks(yw), mode)
    wmask = opaque_block_mask(w)
    wflat = np.flatnonzero(wmask.reshape(-1))
    header_ok = False
    if len(wflat) * 4 >= config.HEADER_BITS + 8 * config.MIN_PAYLOAD_BYTES:
        length = struct.unpack(">I", bits_to_bytes(_read_bits(cwa, wflat, config.HEADER_BITS, alpha)))[0]
        if config.MIN_PAYLOAD_BYTES <= length <= min(config.MAX_PAYLOAD_BYTES, (len(wflat) * 4 - 32) // 8):
            header_ok = True
            total_bits = 32 + 8 * length
            if eligible and rank is not None and rank * 4 < total_bits:
                carries = True
                stream_bits = [rank * 4 + j for j in range(4) if rank * 4 + j < total_bits]

    coords = []
    ideal_modified = co_grid.copy()
    for j, (u, v) in enumerate(config.MID_FREQUENCY_COORDINATES):
        c0, cm = float(co_grid[u, v]), float(cw_grid[u, v])
        bit_extracted = int(qim_decode(cm, alpha))
        ideal = float(qim_encode(c0, bit_extracted, alpha))
        ideal_modified[u, v] = ideal
        coords.append({
            "coordinate": [u, v], "stream_bit_index": (rank * 4 + j) if (carries and rank * 4 + j in (stream_bits or [])) else None,
            "original_coefficient": c0, "embedded_bit": bit_extracted, "alpha": alpha,
            "quantization_index": int(qim_index(c0, bit_extracted, alpha)),
            "ideal_modified_coefficient": ideal, "measured_coefficient": cm,
            "extracted_bit": bit_extracted, "rounding_disturbance": cm - ideal,
            "reconstruction_difference": cm - c0,
        })

    out = {
        "block": {"row": row, "col": col, "grid": [R, C], "pixel_origin": [row * 8, col * 8],
                  "eligible": eligible, "carries_payload": carries, "watermark_header_valid": header_ok,
                  "transform_applied": block_transform_kind(mode, row, col), "mode": mode, "alpha": alpha},
        "original_block": _m(bo), "watermarked_block": _m(bw), "difference_matrix": _m(bw - bo),
        "original_coefficients": {"selected_mode": _m(co_grid), "dct": _m(mats["dct"]), "dst": _m(mats["dst"]),
                                  "hybrid": _m(mats["hybrid"])},
        "modified_coefficients": _m(cw_grid),
        "ideal_modified_coefficients": _m(ideal_modified),
        "reconstructed_ideal_block": _m(_recon_block(ideal_modified, mode, row, col)),
        "embedded_bits": coords, "mid_frequency_coordinates": [list(c) for c in config.MID_FREQUENCY_COORDINATES],
    }
    if o.kind != "gray":
        yo_c, cro, cbo = bgr_to_ycrcb(o.pixels[:, :, :3])
        yw_c, crw, cbw = bgr_to_ycrcb(w.pixels[:, :, :3])
        out["colour"] = {
            "original_bgr": o.pixels[ys, xs, :3].tolist(), "watermarked_bgr": w.pixels[ys, xs, :3].tolist(),
            "original_ycrcb": {"Y": _m(yo_c[ys, xs]), "Cr": _m(cro[ys, xs]), "Cb": _m(cbo[ys, xs])},
            "watermarked_ycrcb": {"Y": _m(yw_c[ys, xs]), "Cr": _m(crw[ys, xs]), "Cb": _m(cbw[ys, xs])},
            "max_abs_chroma_change_after_8bit_rounding": float(max(np.abs(crw[ys, xs] - cro[ys, xs]).max(), np.abs(cbw[ys, xs] - cbo[ys, xs]).max())),
        }
    else:
        out["colour"] = None
    return out


def _recon_block(coeff_block, mode, row, col):
    """Inverse transform of ONE block, using the transform its mode / grid position prescribes."""
    kind = block_transform_kind(mode, row, col)
    if kind == "dst":
        return idst2(coeff_block)
    if kind == "hybrid":
        return ihybrid2(coeff_block)
    return idct2(coeff_block)
