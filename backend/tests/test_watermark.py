import cv2
import numpy as np
import pytest

import config as cfg
from core.capacity import compute_capacity
from core.image_utils import decode_image, encode_jpeg, encode_png, eligible_block_mask
from core.validation import InsufficientCapacityError, InvalidImageError, InvalidParameterError
from core.watermark import (embed_watermark, extract_raw_bits, extract_watermark, frame_payload, inspect_block,
                            read_header)
from helpers import META, PASSWORD, textured

MODES = cfg.TRANSFORM_MODES


@pytest.mark.parametrize("mode", MODES)
def test_embed_extract_all_modes(mode):
    img = textured()
    res = embed_watermark(img, META, PASSWORD, mode, 15)
    ex = extract_watermark(res.image, PASSWORD, mode, 15)
    assert ex.status == "verified" and ex.authenticated
    assert ex.metadata["owner_name"] == META["owner_name"] and ex.metadata["organization"] == "Example Studio"
    assert res.image.shape == img.shape and res.image.dtype == np.uint8
    assert res.metrics["psnr_db"] > 35 and res.metrics["ssim"] > 0.95
    assert res.bit_errors_after_embed == 0


def test_result_statistics_are_consistent():
    img = textured()
    res = embed_watermark(img, META, PASSWORD, "checkerboard", 15)
    s = res.stats()
    assert s["total_embedded_bits"] == 32 + 8 * s["encrypted_payload_bytes"]
    assert s["used_blocks"] == -(-s["total_embedded_bits"] // 4)
    assert s["used_blocks"] + s["unused_blocks"] == s["total_eligible_blocks"] == 24 * 32
    assert np.isclose(s["capacity_percent"], 100 * s["total_embedded_bits"] / (24 * 32 * 4), atol=1e-3)
    assert s["processing_time_ms"] > 0


def test_only_used_blocks_change_and_each_bit_written_once():
    img = textured()
    res = embed_watermark(img, META, PASSWORD, "dct", 15)
    diff = np.any(res.image != img, axis=2)
    blocks = diff[:192, :256].reshape(24, 8, 32, 8).any(axis=(1, 3)).ravel()
    changed = np.flatnonzero(blocks)
    assert len(changed) <= res.used_blocks
    assert changed.max() < res.used_blocks          # nothing beyond the last used block (row-major)
    bits = frame_payload(res.payload)
    assert np.array_equal(extract_raw_bits(res.image, len(bits), "dct", 15), bits)


def test_header_is_big_endian_length_msb_first():
    bits = frame_payload(b"\xAA" * 300)
    assert bits[:32].tolist() == [0] * 23 + [1, 0, 0, 1, 0, 1, 1, 0, 0]   # 300 = 0x0000012C
    assert np.packbits(bits[32:40])[0] == 0xAA


def test_wrong_password_rejected_and_metadata_hidden():
    res = embed_watermark(textured(), META, PASSWORD, "hybrid", 15)
    ex = extract_watermark(res.image, "totally wrong pw", "hybrid", 15)
    assert ex.status == "authentication_failed" and not ex.authenticated and ex.metadata is None
    assert ex.to_dict()["metadata"] is None


@pytest.mark.parametrize("wrong_mode", ["dct", "hybrid"])
def test_incorrect_transform_configuration_is_reported(wrong_mode):
    res = embed_watermark(textured(), META, PASSWORD, "checkerboard", 15)
    ex = extract_watermark(res.image, PASSWORD, wrong_mode, 15)
    assert ex.status in ("extraction_failed", "authentication_failed") and not ex.authenticated
    if ex.status == "extraction_failed":
        assert ex.diagnostics["configuration_hint"] == {"transform_mode": "checkerboard", "embedding_strength": 15}


def test_wrong_strength_fails():
    res = embed_watermark(textured(), META, PASSWORD, "dct", 15)
    assert not extract_watermark(res.image, PASSWORD, "dct", 10).authenticated


def test_unwatermarked_image_reports_no_header():
    ex = extract_watermark(textured(), PASSWORD, "dct", 15)
    assert ex.status == "extraction_failed" and "No valid watermark header" in ex.message


def test_capacity_overflow_rejected_not_truncated():
    with pytest.raises(InsufficientCapacityError) as e:
        embed_watermark(textured(64, 64), META, PASSWORD)
    assert "bits required" in e.value.message


def test_small_image_rejected():
    with pytest.raises(InvalidImageError):
        embed_watermark(textured(7, 100), META, PASSWORD)
    assert extract_watermark(np.zeros((4, 4), np.uint8), PASSWORD).status == "invalid_image"
    assert extract_watermark(np.zeros((16, 16), np.uint8), PASSWORD).status == "insufficient_capacity"


def test_invalid_inputs_rejected():
    img = textured()
    with pytest.raises(InvalidImageError):
        embed_watermark(img.astype(np.float32), META, PASSWORD)
    with pytest.raises(InvalidParameterError):
        embed_watermark(img, META, PASSWORD, mode="bogus")
    with pytest.raises(InvalidParameterError):
        embed_watermark(img, META, PASSWORD, alpha=0.5)
    with pytest.raises(InvalidParameterError):
        embed_watermark(img, {"owner_name": ""}, PASSWORD)
    with pytest.raises(InvalidParameterError):
        embed_watermark(img, META, "short")


def test_grayscale():
    img = textured(kind="gray")
    res = embed_watermark(img, META, PASSWORD, "checkerboard", 15)
    assert res.image.ndim == 2
    assert extract_watermark(res.image, PASSWORD, "checkerboard", 15).status == "verified"


def test_rgb_chroma_nearly_preserved():
    img = textured()
    res = embed_watermark(img, META, PASSWORD, "dct", 15)
    a = cv2.cvtColor(img, cv2.COLOR_BGR2YCrCb).astype(int)
    b = cv2.cvtColor(res.image, cv2.COLOR_BGR2YCrCb).astype(int)
    assert np.abs(a[:, :, 1:] - b[:, :, 1:]).max() <= 3       # only 8-bit rounding differences


def test_rgba_alpha_preserved_exactly_and_transparent_blocks_skipped():
    img = textured(192, 256, "bgra")
    img[:, :, 3] = 255
    img[16:48, 32:96, 3] = 0           # transparent region (aligned to blocks)
    img[100, 150, 3] = 128             # one translucent pixel -> its block is skipped too
    res = embed_watermark(img, META, PASSWORD, "checkerboard", 15)
    assert np.array_equal(res.image[:, :, 3], img[:, :, 3])
    elig = eligible_block_mask(img)
    assert elig.sum() == 24 * 32 - (4 * 8) - 1
    skipped = ~np.repeat(np.repeat(elig, 8, 0), 8, 1)
    full = np.zeros(img.shape[:2], bool)
    full[: skipped.shape[0], : skipped.shape[1]] = skipped
    assert np.array_equal(res.image[full], img[full])                      # skipped blocks untouched
    assert extract_watermark(res.image, PASSWORD, "checkerboard", 15).status == "verified"
    assert res.eligible_blocks == int(elig.sum())


def test_rgba_extraction_uses_alpha_derived_traversal_even_after_png_roundtrip():
    img = textured(192, 256, "bgra")
    img[0:64, :, 3] = 0
    res = embed_watermark(img, META, PASSWORD, "hybrid", 15)
    back = decode_image(encode_png(res.image))
    assert back.shape[2] == 4
    assert extract_watermark(back, PASSWORD, "hybrid", 15).authenticated


@pytest.mark.parametrize("h,w", [(203, 157), (131, 250), (96, 301)])
def test_non_multiple_of_eight_dimensions(h, w):
    img = textured(h, w)
    res = embed_watermark(img, META, PASSWORD, "checkerboard", 15)
    assert res.image.shape == img.shape
    assert extract_watermark(res.image, PASSWORD, "checkerboard", 15).authenticated
    gh, gw = h // 8 * 8, w // 8 * 8
    assert np.array_equal(res.image[gh:], img[gh:]) and np.array_equal(res.image[:, gw:], img[:, gw:])


def test_lossless_png_roundtrip_all_kinds():
    for kind in ("gray", "bgr", "bgra"):
        res = embed_watermark(textured(kind=kind), META, PASSWORD, "checkerboard", 15)
        back = decode_image(encode_png(res.image))
        assert np.array_equal(back, res.image)
        assert extract_watermark(back, PASSWORD, "checkerboard", 15).status == "verified"


def test_saturated_regions_embed_or_refuse_but_never_silently_corrupt():
    img = textured()
    img[:, :100] = 255
    img[:, 100:130] = 0
    res = embed_watermark(img, META, PASSWORD, "checkerboard", 15)
    assert res.clamped_pixels > 0
    assert extract_watermark(res.image, PASSWORD, "checkerboard", 15).authenticated


def test_saturated_colours_roundtrip():
    img = textured()
    img[:96, :128] = (0, 0, 255)       # pure red
    img[96:, 128:] = (0, 255, 0)
    res = embed_watermark(img, META, PASSWORD, "dct", 15)       # raises if the closed loop cannot succeed
    assert extract_watermark(res.image, PASSWORD, "dct", 15).authenticated


def test_alpha_strength_tradeoff_measured():
    img = textured()
    lo = embed_watermark(img, META, PASSWORD, "dct", 6)
    hi = embed_watermark(img, META, PASSWORD, "dct", 40)
    assert lo.metrics["psnr_db"] > hi.metrics["psnr_db"]            # stronger = more visible distortion
    assert extract_watermark(lo.image, PASSWORD, "dct", 6).authenticated
    assert extract_watermark(hi.image, PASSWORD, "dct", 40).authenticated


def test_tampered_pixels_never_report_verified():
    res = embed_watermark(textured(), META, PASSWORD, "dct", 15)
    rng = np.random.default_rng(5)
    bad = res.image.copy()
    # heavy noise over the first blocks (where the header and ciphertext start)
    bad[0:16, 0:128] = np.clip(bad[0:16, 0:128].astype(int) + rng.integers(-40, 41, (16, 128, 3)), 0, 255)
    out = extract_watermark(bad, PASSWORD, "dct", 15)
    assert out.status != "verified" and not out.authenticated and out.metadata is None
    # a single flipped coefficient-sized change inside the ciphertext region must break authentication
    flip = res.image.copy()
    flip[40:48, 40:48] = np.clip(flip[40:48, 40:48].astype(int) + 14, 0, 255)       # ~one DC-sized shift
    # (DC is unused by DCT mode, so this particular edit is invisible to the watermark: it must still verify)
    assert extract_watermark(flip, PASSWORD, "dct", 15).status == "verified"
    # whereas an edit that moves a mid-frequency coefficient by more than delta/2 is detected, not accepted
    yy, xx = np.mgrid[0:8, 0:8]
    pattern = (20 * np.cos(np.pi * (2 * yy + 1) * 2 / 16) * np.cos(np.pi * (2 * xx + 1) * 3 / 16)).astype(int)
    hit = res.image.copy()
    hit[40:48, 40:48] = np.clip(hit[40:48, 40:48].astype(int) + pattern[:, :, None], 0, 255)
    assert extract_watermark(hit, PASSWORD, "dct", 15).status in ("authentication_failed", "extraction_failed")


def encode_and_jpeg(img, q):
    return decode_image(encode_jpeg(img, q))


def test_inspect_block_returns_consistent_real_data():
    img = textured()
    res = embed_watermark(img, META, PASSWORD, "checkerboard", 15)
    d = inspect_block(img, res.image, 0, 1, "checkerboard", 15)
    assert d["watermark_detected"] and d["used_for_payload"] and d["block_transform"] == "dst"
    assert np.array_equal(np.array(d["watermarked_block"]) - np.array(d["original_block"]), np.array(d["difference_matrix"]))
    assert len(d["coefficient_details"]) == 4 and all(c["embedded"] for c in d["coefficient_details"])
    for c in d["coefficient_details"]:
        assert abs(c["modified_coefficient"] - c["original_coefficient"]) <= 15 + 1e-9
        assert abs(c["watermarked_coefficient"] - c["modified_coefficient"]) < 2     # 8-bit rounding only
        assert c["extracted_bit"] == c["embedded_bit"]
    bits = frame_payload(res.payload)
    assert [c["embedded_bit"] for c in d["coefficient_details"]] == bits[4:8].tolist()   # block rank 1 -> bits 4..7
    last = inspect_block(img, res.image, 23, 31, "checkerboard", 15)
    assert last["used_for_payload"] is False
    with pytest.raises(InvalidParameterError):
        inspect_block(img, res.image, 99, 0)


def test_read_header_matches_payload_length():
    res = embed_watermark(textured(), META, PASSWORD, "hybrid", 15)
    length, why, usable = read_header(res.image, "hybrid", 15)
    assert length == res.encrypted_payload_bytes and why == "ok"


def test_configurable_coordinates():
    img = textured()
    coords = [(1, 2), (2, 1), (3, 3)]
    res = embed_watermark(img, META, PASSWORD, "dct", 15, coords=coords)
    assert extract_watermark(res.image, PASSWORD, "dct", 15, coords=coords).authenticated
    with pytest.raises(InvalidParameterError):
        embed_watermark(img, META, PASSWORD, "dct", 15, coords=[(0, 0), (1, 1)])    # DC forbidden
