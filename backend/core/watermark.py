"""Watermark embedding / extraction engine.

Bit layout and traversal (identical for embedding, extraction and inspection)
-----------------------------------------------------------------------------
* The framed bitstream is ``HEADER(32 bits) || PAYLOAD bits``.  The header is the
  payload length in **bytes** as a big-endian ``uint32``.  Bytes are unpacked
  **MSB first** (``numpy.unpackbits``), so bit 0 of the stream is the most
  significant bit of the first header byte.
* *Eligible blocks* are complete 8x8 luminance blocks (all 64 alpha values == 255 for
  BGRA).  They are visited in row-major order (left→right, top→bottom).
* Stream bit ``i`` goes to eligible block ``i // n`` (``n`` = number of coordinates,
  default 4) and coefficient ``coords[i % n]``.  Each stream bit is written exactly
  once.  Coefficients of the last used block that receive no bit are left untouched.
  Blocks after the last used block are left untouched.
* Transform per block follows the selected mode (see transforms.py).

Reliability measures
--------------------
* Saturation guard: pixels of *used* blocks are clamped into ``[⌈Δ⌉+1, 254-⌈Δ⌉]``
  before the transform.  QIM moves each coefficient by at most Δ, so a block's pixels
  move by at most ``n·Δ·max|basis|`` ≤ Δ (basis amplitude ≤ 1/4 per coefficient);
  with the guard, 8-bit saturation cannot occur.
* Closed loop: the embedder renders the 8-bit output, re-extracts the stream from it
  and compares with what it meant to embed.  For colour images the YCrCb→BGR
  conversion rounds and may clip, so up to ``MAX_REFINE`` correction passes feed the
  luminance error back.  If any bit is still wrong the embed is *refused* (never a
  silently unreadable watermark).
* Only the pixels of used blocks are replaced in the output; every other pixel and the
  alpha channel are bit-identical to the input.
"""
from __future__ import annotations

import math
import struct
import time
from dataclasses import dataclass, field

import numpy as np

import config as cfg
from . import crypto_utils
from .capacity import CRYPTO_OVERHEAD_BYTES, CapacityReport, compute_capacity, required_bits_for
from .image_utils import (block_pixel_mask, difference_heatmap, eligible_block_mask, grid_shape, image_kind,
                          luminance, merge_channels, safe_uint8, split_channels)
from .metrics import compare_images, json_safe
from .qim import qim_decode, qim_encode, qim_index
from .transforms import (block_kind, dct2, dst2, forward_block, forward_blocks, frequency_band,
                         frequency_map, hybrid_forward, inverse_block, inverse_blocks)
from .validation import (AuthenticationError, EmbeddingVerificationError, InsufficientCapacityError,
                         InvalidImageError, InkSealError, MalformedPayloadError, validate_alpha,
                         validate_coordinates, validate_image_array, validate_metadata, validate_mode,
                         validate_password, serialize_metadata)

MAX_REFINE = 6
MIN_PAYLOAD = crypto_utils.MIN_PAYLOAD_BYTES


# --------------------------------------------------------------------- framing
def frame_payload(payload: bytes) -> np.ndarray:
    """``uint32_be(len) || payload`` as a uint8 bit array (MSB first)."""
    if len(payload) > cfg.MAX_PAYLOAD_BYTES:
        raise InvalidImageError("Encrypted payload exceeds the configured size limit.")
    return np.unpackbits(np.frombuffer(struct.pack(">I", len(payload)) + payload, dtype=np.uint8))


def bits_to_bytes(bits: np.ndarray) -> bytes:
    if len(bits) % 8:
        raise MalformedPayloadError("Bit count is not a multiple of 8.")
    return np.packbits(bits.astype(np.uint8)).tobytes()


# ------------------------------------------------------------------ block I/O
def _block_index_grids(rows: np.ndarray, cols: np.ndarray):
    n = cfg.BLOCK_SIZE
    ii = rows[:, None, None] * n + np.arange(n)[None, :, None]
    jj = cols[:, None, None] * n + np.arange(n)[None, None, :]
    return ii, jj


def _eligible_positions(eligible: np.ndarray, count: int):
    idx = np.argwhere(eligible)[:count]          # np.argwhere is row-major ordered
    return idx[:, 0], idx[:, 1]


def _decode_bits(y: np.ndarray, eligible: np.ndarray, nbits: int, mode: str, alpha: float, coords) -> np.ndarray:
    """Decode the first ``nbits`` stream bits from luminance plane ``y``."""
    nc = len(coords)
    rows, cols = _eligible_positions(eligible, -(-nbits // nc))
    if len(rows) * nc < nbits:
        raise InsufficientCapacityError("Image does not contain enough eligible blocks for the requested bits.")
    ii, jj = _block_index_grids(rows, cols)
    coeffs = forward_blocks(y.astype(np.float64)[ii, jj], mode, rows, cols)
    cols_bits = [qim_decode(coeffs[:, u, v], alpha) for (u, v) in coords]
    return np.stack(cols_bits, axis=1).reshape(-1)[:nbits].astype(np.uint8)


def extract_raw_bits(image: np.ndarray, nbits: int, mode: str = cfg.DEFAULT_MODE,
                     alpha: float = cfg.DEFAULT_ALPHA, coords=None) -> np.ndarray:
    """Decode the first ``nbits`` framed-stream bits (no crypto). Used by experiments."""
    coords = validate_coordinates(coords or cfg.MID_FREQUENCY_COORDINATES)
    validate_image_array(image)
    return _decode_bits(luminance(image), eligible_block_mask(image), nbits,
                        validate_mode(mode), validate_alpha(alpha), coords)


def read_header(image: np.ndarray, mode: str, alpha: float, coords=None):
    """Return the plausible declared payload length (bytes) or ``(None, reason)`` pair."""
    coords = validate_coordinates(coords or cfg.MID_FREQUENCY_COORDINATES)
    eligible = eligible_block_mask(image)
    usable = int(eligible.sum()) * len(coords)
    if usable < cfg.HEADER_BITS:
        return None, "insufficient_capacity", usable
    hb = _decode_bits(luminance(image), eligible, cfg.HEADER_BITS, mode, alpha, coords)
    length = int.from_bytes(bits_to_bytes(hb), "big")
    if length < MIN_PAYLOAD:
        return None, "declared_length_too_small", usable
    if length > cfg.MAX_PAYLOAD_BYTES:
        return None, "declared_length_exceeds_safety_limit", usable
    if cfg.HEADER_BITS + 8 * length > usable:
        return None, "declared_length_exceeds_capacity", usable
    return length, "ok", usable


# ---------------------------------------------------------------------- embed
@dataclass
class EmbedResult:
    image: np.ndarray
    original: np.ndarray
    mode: str
    alpha: float
    encrypted_payload_bytes: int
    total_embedded_bits: int
    eligible_blocks: int
    used_blocks: int
    unused_blocks: int
    capacity_percent: float
    capacity: CapacityReport
    metrics: dict
    processing_time_s: float
    clamped_pixels: int
    refinement_passes: int
    bit_errors_after_embed: int = 0
    coords: list = field(default_factory=list)
    payload: bytes = b""

    def stats(self) -> dict:
        return json_safe({
            "transform_mode": self.mode, "embedding_strength": self.alpha,
            "encrypted_payload_bytes": self.encrypted_payload_bytes,
            "total_embedded_bits": self.total_embedded_bits,
            "total_eligible_blocks": self.eligible_blocks, "used_blocks": self.used_blocks,
            "unused_blocks": self.unused_blocks, "capacity_percent": self.capacity_percent,
            "psnr_db": self.metrics["psnr_db"], "ssim": self.metrics["ssim"], "mse": self.metrics["mse"],
            "processing_time_ms": round(self.processing_time_s * 1000, 2),
            "clamped_pixels": self.clamped_pixels, "refinement_passes": self.refinement_passes,
            "bit_errors_after_embed": self.bit_errors_after_embed,
            "coefficients_per_block": len(self.coords), "coefficient_coordinates": [list(c) for c in self.coords],
        })


def embed_watermark(image, metadata, password, mode=cfg.DEFAULT_MODE, alpha=cfg.DEFAULT_ALPHA,
                    coords=None) -> EmbedResult:
    """Encrypt ``metadata`` with ``password`` and embed it into ``image``.

    ``image``: uint8 array (gray / BGR / BGRA).  Raises :class:`InkSealError` subclasses
    for invalid input, insufficient capacity, or a failed closed-loop verification.
    """
    t0 = time.perf_counter()
    validate_image_array(image)
    mode, alpha = validate_mode(mode), validate_alpha(alpha)
    validate_password(password, for_embedding=True)
    payload = crypto_utils.encrypt_metadata(validate_metadata(metadata), password)
    res = embed_payload(image, payload, mode, alpha, coords)
    res.processing_time_s = time.perf_counter() - t0
    return res


def embed_payload(image, payload: bytes, mode=cfg.DEFAULT_MODE, alpha=cfg.DEFAULT_ALPHA, coords=None) -> EmbedResult:
    """Embed an already-encrypted payload (the crypto-free half of :func:`embed_watermark`)."""
    t0 = time.perf_counter()
    validate_image_array(image)
    mode, alpha = validate_mode(mode), validate_alpha(alpha)
    coords = validate_coordinates(coords or cfg.MID_FREQUENCY_COORDINATES)
    nc = len(coords)

    bits = frame_payload(payload)
    nbits = len(bits)
    meta_len = len(payload) - CRYPTO_OVERHEAD_BYTES
    cap = compute_capacity(image, metadata_bytes=meta_len, bits_per_block=nc)
    if not cap.fits:
        raise InsufficientCapacityError(
            f"Image cannot hold the watermark: {nbits} bits required but only {cap.usable_capacity_bits} bits "
            f"available ({cap.eligible_blocks} eligible blocks x {nc} bits"
            f"{', ' + str(cap.skipped_blocks) + ' skipped by transparency/size' if cap.skipped_blocks else ''}). "
            f"Use a larger image, fewer metadata fields, or a less transparent image."
        )

    kind, y, chroma, a = split_channels(image)
    eligible = eligible_block_mask(image)
    rows, cols = _eligible_positions(eligible, -(-nbits // nc))
    ii, jj = _block_index_grids(rows, cols)

    # --- saturation guard, forward transform, QIM, inverse transform --------------
    margin = math.ceil(alpha) + 1
    yf = y.astype(np.float64)
    sel = yf[ii, jj]
    clamped = int(np.count_nonzero((sel < margin) | (sel > 255 - margin)))
    sel = np.clip(sel, margin, 255 - margin)
    coeffs = forward_blocks(sel, mode, rows, cols)
    padded = np.full(len(rows) * nc, -1, dtype=np.int64)
    padded[:nbits] = bits
    padded = padded.reshape(len(rows), nc)
    for j, (u, v) in enumerate(coords):
        m = padded[:, j] >= 0
        coeffs[m, u, v] = qim_encode(coeffs[m, u, v], padded[m, j], alpha)
    target = yf.copy()
    target[ii, jj] = inverse_blocks(coeffs, mode, rows, cols)

    # --- closed-loop rendering to 8 bits ------------------------------------------
    pix = block_pixel_mask(y.shape, rows, cols)
    corr = np.zeros_like(yf)
    errors, passes, out = nbits, 0, image
    for passes in range(MAX_REFINE + 1):
        y_in = safe_uint8(target + corr)
        if kind == "gray":
            out = np.where(pix, y_in, image).astype(np.uint8)
        else:
            conv = merge_channels(kind, y_in, chroma, a)
            out = image.copy()
            out[pix] = conv[pix]
        y_out = out if kind == "gray" else luminance(out)
        errors = int(np.count_nonzero(_decode_bits(y_out, eligible, nbits, mode, alpha, coords) != bits))
        if errors == 0:
            break
        corr += (target - y_out.astype(np.float64)) * pix
    if errors:
        raise EmbeddingVerificationError(
            f"Could not render a watermark that reads back correctly ({errors} of {nbits} bits differ after "
            f"8-bit conversion; typically very saturated colours). Try a larger embedding strength or a different image."
        )
    if kind == "bgra":
        assert np.array_equal(out[:, :, 3], image[:, :, 3])

    metrics = compare_images(image, out)
    return EmbedResult(
        image=out, original=image, mode=mode, alpha=alpha, encrypted_payload_bytes=len(payload),
        total_embedded_bits=nbits, eligible_blocks=cap.eligible_blocks, used_blocks=len(rows),
        unused_blocks=cap.eligible_blocks - len(rows), capacity_percent=cap.utilisation_percent, capacity=cap,
        metrics=metrics, processing_time_s=time.perf_counter() - t0, clamped_pixels=clamped,
        refinement_passes=passes, bit_errors_after_embed=errors, coords=coords, payload=payload,
    )


# -------------------------------------------------------------------- extract
@dataclass
class ExtractResult:
    status: str            # verified | authentication_failed | extraction_failed | invalid_image | insufficient_capacity
    authenticated: bool
    message: str
    metadata: dict | None
    diagnostics: dict

    def to_dict(self) -> dict:
        return json_safe({"status": self.status, "authenticated": self.authenticated, "message": self.message,
                          "metadata": self.metadata if self.authenticated else None,
                          "diagnostics": self.diagnostics})


def _probe_configurations(image, exclude, coords):
    """Look for another (mode, alpha) under which the header looks like genuine QIM data.

    A candidate must (a) decode to a plausible length and (b) have its header coefficients
    sit close to multiples of Δ (a random image gives a mean residual of ~0.25Δ, a real QIM
    watermark ~0.02-0.1Δ).  The best candidate (lowest residual) is returned.  The probe
    reads only the unencrypted length header and reveals no secret.
    """
    eligible = eligible_block_mask(image)
    nc = len(coords)
    usable = int(eligible.sum()) * nc
    if usable < cfg.HEADER_BITS:
        return None
    y = luminance(image).astype(np.float64)
    rows, cols = _eligible_positions(eligible, -(-cfg.HEADER_BITS // nc))
    ii, jj = _block_index_grids(rows, cols)
    best = None
    for mode in cfg.TRANSFORM_MODES:
        co = forward_blocks(y[ii, jj], mode, rows, cols)
        flat = np.stack([co[:, u, v] for (u, v) in coords], axis=1).reshape(-1)[: cfg.HEADER_BITS]
        for a in range(int(cfg.ALPHA_MIN), int(cfg.ALPHA_MAX) + 1):
            if (mode, float(a)) == exclude:
                continue
            length = int.from_bytes(bits_to_bytes(qim_decode(flat, float(a)).astype(np.uint8)), "big")
            if not (MIN_PAYLOAD <= length <= cfg.MAX_PAYLOAD_BYTES and cfg.HEADER_BITS + 8 * length <= usable):
                continue
            resid = float(np.mean(np.abs(flat / a - np.round(flat / a))))
            if resid <= 0.18 and (best is None or resid < best[0]):
                best = (resid, mode, a)
    return {"transform_mode": best[1], "embedding_strength": best[2]} if best else None


def extract_watermark(watermarked_image, password, mode=cfg.DEFAULT_MODE, alpha=cfg.DEFAULT_ALPHA,
                      coords=None) -> ExtractResult:
    """Recover and authenticate the watermark. Never raises for expected failure modes."""
    t0 = time.perf_counter()
    diag: dict = {"transform_mode": mode, "embedding_strength": alpha}

    def done(status, auth, msg, meta=None, **extra):
        diag.update(extra)
        diag["processing_time_ms"] = round((time.perf_counter() - t0) * 1000, 2)
        return ExtractResult(status, auth, msg, meta, diag)

    try:
        validate_image_array(watermarked_image)
        mode, alpha = validate_mode(mode), validate_alpha(alpha)
        coords = validate_coordinates(coords or cfg.MID_FREQUENCY_COORDINATES)
        validate_password(password, for_embedding=False)
    except InkSealError as exc:
        return done("invalid_image" if isinstance(exc, InvalidImageError) else "invalid_parameters",
                    False, exc.message, reason=exc.code)
    diag.update(transform_mode=mode, embedding_strength=alpha, image_kind=image_kind(watermarked_image),
                width=int(watermarked_image.shape[1]), height=int(watermarked_image.shape[0]))

    eligible = eligible_block_mask(watermarked_image)
    usable = int(eligible.sum()) * len(coords)
    diag.update(eligible_blocks=int(eligible.sum()), usable_capacity_bits=usable)
    min_bits = cfg.HEADER_BITS + 8 * MIN_PAYLOAD
    if usable < min_bits:
        return done("insufficient_capacity", False,
                    f"Image has only {usable} usable bits; a watermark needs at least {min_bits}.",
                    reason="insufficient_capacity")

    length, reason, _ = read_header(watermarked_image, mode, alpha, coords)
    if length is None:
        hint = _probe_configurations(watermarked_image, (mode, float(alpha)), coords)
        msg = ("No valid watermark header found. The image may not be watermarked, the watermark may be damaged, "
               "or the transform mode / embedding strength differs from the ones used for embedding.")
        if hint:
            msg += (f" A plausible header exists with mode '{hint['transform_mode']}' and strength "
                    f"{hint['embedding_strength']}.")
        return done("extraction_failed", False, msg, reason=reason, configuration_hint=hint)

    nbits = cfg.HEADER_BITS + 8 * length
    bits = _decode_bits(luminance(watermarked_image), eligible, nbits, mode, alpha, coords)
    payload = bits_to_bytes(bits[cfg.HEADER_BITS:])
    diag.update(declared_payload_bytes=length, extracted_bits=nbits, blocks_read=-(-nbits // len(coords)))
    try:
        meta = crypto_utils.decrypt_payload(payload, password)
    except AuthenticationError as exc:
        return done("authentication_failed", False, exc.message + " Incorrect configuration or pixel damage can "
                    "also cause this.", reason="bad_tag_or_password")
    except MalformedPayloadError as exc:
        return done("extraction_failed", False, exc.message, reason="malformed_payload")
    return done("verified", True, "Watermark extracted and authenticated: the metadata was encrypted with this "
                "password and was not altered. This does not prove legal ownership or whole-image integrity.",
                meta, reason="ok")


# ------------------------------------------------------------------- compare
def compare_modes(image, metadata, password, alpha=cfg.DEFAULT_ALPHA, coords=None) -> list[dict]:
    """Embed + verify with every mode using ONE encrypted payload (identical bits) for a fair comparison."""
    payload = crypto_utils.encrypt_metadata(validate_metadata(metadata), password)
    out = []
    for mode in cfg.TRANSFORM_MODES:
        t0 = time.perf_counter()
        res = embed_payload(image, payload, mode, alpha, coords)
        embed_time = time.perf_counter() - t0
        ex = extract_watermark(res.image, password, mode, alpha, coords)
        out.append({"mode": mode, "result": res, "embed_time_s": embed_time, "extraction": ex})
    return out


# -------------------------------------------------------------------- inspect
def inspect_block(original, watermarked, block_row, block_col, mode=cfg.DEFAULT_MODE, alpha=cfg.DEFAULT_ALPHA,
                  coords=None) -> dict:
    """Real backend-computed data for one 8x8 block (used by the Transform Observatory)."""
    validate_image_array(original), validate_image_array(watermarked)
    if original.shape != watermarked.shape:
        raise InvalidImageError("Original and watermarked images must have identical dimensions and channels.")
    mode, alpha = validate_mode(mode), validate_alpha(alpha)
    coords = validate_coordinates(coords or cfg.MID_FREQUENCY_COORDINATES)
    gr, gc = grid_shape(*original.shape[:2])
    r, c = int(block_row), int(block_col)
    if not (0 <= r < gr and 0 <= c < gc):
        from .validation import InvalidParameterError
        raise InvalidParameterError(f"Block ({r}, {c}) is outside the {gr}x{gc} block grid.")
    n = cfg.BLOCK_SIZE
    sl = (slice(r * n, (r + 1) * n), slice(c * n, (c + 1) * n))
    yo, yw = luminance(original), luminance(watermarked)
    bo, bw = yo[sl].astype(np.float64), yw[sl].astype(np.float64)

    def colour_info(img):
        if image_kind(img) == "gray":
            return None
        bgr = img[sl][:, :, :3]
        _, yy, (cr, cb), _ = split_channels(img)
        ycc = np.dstack([yy, cr, cb])[sl]
        return {"rgb": bgr[:, :, ::-1].tolist(), "ycrcb": ycc.tolist()}

    eligible = eligible_block_mask(original)
    is_eligible = bool(eligible[r, c])
    c_o = forward_block(bo, mode, r, c)
    c_w = forward_block(bw, mode, r, c)
    length, reason, _ = read_header(watermarked, mode, alpha, coords)
    detected = length is not None
    nbits = cfg.HEADER_BITS + 8 * length if detected else 0
    used_blocks = -(-nbits // len(coords)) if detected else 0
    rank = int(eligible.ravel()[: r * gc + c].sum()) if is_eligible else None
    is_used = bool(detected and is_eligible and rank < used_blocks)

    qim_matrix = c_o.copy()
    cell_info = []
    for j, (u, v) in enumerate(coords):
        stream_bit_index = rank * len(coords) + j if rank is not None else None
        embedded = is_used and stream_bit_index < nbits
        extracted = int(qim_decode(c_w[u, v], alpha))
        k_mod = int(np.round(c_w[u, v] / alpha))
        entry = {"row": u, "col": v, "band": frequency_band(u, v), "original_coefficient": float(c_o[u, v]),
                 "watermarked_coefficient": float(c_w[u, v]), "embedding_strength": alpha,
                 "extracted_bit": extracted, "quantization_index": k_mod,
                 "stream_bit_index": stream_bit_index if embedded else None,
                 "embedded": bool(embedded), "embedded_bit": extracted if embedded else None,
                 "reconstruction_difference": float(c_w[u, v] - c_o[u, v])}
        if embedded:
            qim_matrix[u, v] = qim_encode(c_o[u, v], extracted, alpha)
            entry["qim_index_from_original"] = int(qim_index(c_o[u, v], extracted, alpha))
            entry["modified_coefficient"] = float(qim_matrix[u, v])
        else:
            entry["modified_coefficient"] = float(c_o[u, v])
        cell_info.append(entry)
    recon = inverse_block(qim_matrix, mode, r, c)
    kind_name = block_kind(mode, r, c)
    return json_safe({
        "block_row": r, "block_col": c, "grid_rows": gr, "grid_cols": gc, "pixel_origin": [r * n, c * n],
        "transform_mode": mode, "block_transform": kind_name, "embedding_strength": alpha,
        "eligible": is_eligible, "block_rank": rank, "watermark_detected": detected,
        "detection_reason": reason, "used_for_payload": is_used, "payload_blocks": used_blocks,
        "mid_frequency_coordinates": [list(x) for x in coords],
        "original_block": bo.tolist(), "watermarked_block": bw.tolist(),
        "original_coefficients": c_o.tolist(), "watermarked_coefficients": c_w.tolist(),
        "dct_coefficients": dct2(bo).tolist(), "dst_coefficients": dst2(bo).tolist(),
        "hybrid_coefficients": hybrid_forward(bo).tolist(),
        "qim_modified_coefficients": qim_matrix.tolist(), "reconstructed_block": recon.tolist(),
        "difference_matrix": (bw - bo).tolist(), "reconstruction_residual": (recon - bw).tolist(),
        "coefficient_details": cell_info,
        "original_colour": colour_info(original), "watermarked_colour": colour_info(watermarked),
    })


def spectrum_maps(original, watermarked, mode, coords=None) -> dict:
    """Mean |coefficient| per (u, v) over all eligible blocks, for both images (selected mode)."""
    eligible = eligible_block_mask(original)
    rows, cols = np.nonzero(eligible)
    out = {}
    for name, img in (("original", original), ("watermarked", watermarked)):
        ii, jj = _block_index_grids(rows, cols)
        co = forward_blocks(luminance(img).astype(np.float64)[ii, jj], mode, rows, cols)
        out[name] = frequency_map(co).tolist()
    out["mid_frequency_coordinates"] = [list(c) for c in (coords or cfg.MID_FREQUENCY_COORDINATES)]
    out["description"] = (f"Mean absolute coefficient per frequency index over {len(rows)} eligible blocks "
                          f"(mode '{mode}', luminance).")
    return out
