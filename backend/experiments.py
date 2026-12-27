"""Robustness experiment behind /api/experiment. Reuses the benchmark's distortions."""
import hashlib
import platform
import time
from datetime import datetime, timezone

import cv2
import numpy as np

import config as cfg
from benchmark import ATTACKS
from core import crypto_utils
from core.validation import InkSealError
from core.image_utils import encode_png, image_kind, make_preview, to_data_uri
from core.metrics import json_safe
from core.validation import validate_metadata
from core.watermark import embed_payload, extract_raw_bits, extract_watermark, frame_payload


WINDOW = 96        # side of the magnified detail window, source pixels
ZOOM = 4           # nearest-neighbour magnification, so each source pixel stays a sharp square
CLIP_PERCENTILE = 99


def absolute_difference(a, b):
    """Per-pixel |a - b| averaged over colour channels (HxW). Alpha is not a colour and is excluded."""
    if a.ndim == 3:
        return np.abs(a[:, :, :3].astype(np.float64) - b[:, :, :3].astype(np.float64)).mean(axis=2)
    return np.abs(a.astype(np.float64) - b.astype(np.float64))


def difference_stats(d):
    changed = d > 0
    ys, xs = np.nonzero(changed)
    return {"max": float(d.max()), "mean": float(d.mean()),
            "mean_of_changed": float(d[changed].mean()) if ys.size else 0.0,
            "changed_pixels": int(ys.size),
            "bounding_box": {"top": int(ys.min()), "left": int(xs.min()), "bottom": int(ys.max()) + 1,
                             "right": int(xs.max()) + 1} if ys.size else None}


def display_scale(diffs):
    """Shared colour-scale maximum: a percentile of CHANGED pixels only, pooled across modes.

    A percentile over every pixel would be 0 whenever under 1 % of the image changes.
    """
    values = [d[d > 0] for d in diffs]
    values = np.concatenate(values) if values else np.array([])
    return float(np.percentile(values, CLIP_PERCENTILE)) if values.size else 1.0


def render_difference(d, scale_max):
    """Linear white (0) to crimson (>= scale_max), BGR."""
    t = np.clip(d / scale_max, 0.0, 1.0)[..., None]
    return np.rint(255.0 * (1 - t) + np.array([30.0, 30.0, 200.0]) * t).astype(np.uint8)


def _zoom(img, top, left):
    crop = img[top:top + WINDOW, left:left + WINDOW]
    return to_data_uri(encode_png(cv2.resize(crop, None, fx=ZOOM, fy=ZOOM, interpolation=cv2.INTER_NEAREST)))


def _preview(img):
    return to_data_uri(encode_png(make_preview(img)))


def _conditions(watermarked, bits, password, mode, alpha, opaque, embed_error):
    rows = []
    for name, distort in ATTACKS.items():
        row = {"condition": name, "ran": False, "bit_error_rate": None, "extraction_status": None,
               "authenticated": None, "note": None}
        rows.append(row)
        if watermarked is None:
            row["note"] = f"embedding failed: {embed_error}"
            continue
        if not opaque and name != "none (lossless)":
            row["note"] = "unsupported: distortions are not defined for images with an alpha channel"
            continue
        # Only expected image failures are caught. Programming errors must surface.
        try:
            distorted = distort(watermarked)
            ex = extract_watermark(distorted, password, mode, alpha)
        except (InkSealError, cv2.error) as exc:
            row["note"] = f"failed: {type(exc).__name__}"
            continue
        row.update(ran=True, extraction_status=ex.status, authenticated=ex.authenticated)
        try:
            row["bit_error_rate"] = float(np.mean(extract_raw_bits(distorted, len(bits), mode, alpha) != bits))
        except InkSealError:
            row["note"] = "BER unavailable: distorted image cannot hold the bitstream"
    return rows


def run_experiment(image, image_bytes, metadata, password, alpha):
    payload = crypto_utils.encrypt_metadata(validate_metadata(metadata), password)  # one payload, all modes
    bits = frame_payload(payload)
    opaque = image_kind(image) != "bgra"
    results, marked, diffs = [], {}, {}
    for mode in cfg.TRANSFORM_MODES:
        entry = {"mode": mode, "status": "embedded", "error": None, "metrics": None, "capacity_bits": None,
                 "embed_time_ms": None, "difference": None}
        results.append(entry)
        try:
            t0 = time.perf_counter()
            res = embed_payload(image, payload, mode, alpha)
            entry["embed_time_ms"] = round((time.perf_counter() - t0) * 1000, 2)
        except Exception as exc:  # report this mode and continue with the others
            entry.update(status="embed_failed", error=f"{type(exc).__name__}: {exc}")
        else:
            marked[mode] = res.image
            diffs[mode] = absolute_difference(image, res.image)
            entry.update(metrics=res.metrics, capacity_bits=res.capacity.usable_capacity_bits,
                         difference=difference_stats(diffs[mode]))
        entry["conditions"] = _conditions(marked.get(mode), bits, password, mode, alpha, opaque,
                                          entry["error"])

    scale_max = display_scale(list(diffs.values()))
    boxes = [r["difference"]["bounding_box"] for r in results if r["difference"] and r["difference"]["bounding_box"]]
    top = max(0, min(min((b["top"] for b in boxes), default=0), image.shape[0] - WINDOW))
    left = max(0, min(min((b["left"] for b in boxes), default=0), image.shape[1] - WINDOW))
    visuals = {"original": _preview(image), "original_detail": _zoom(image, top, left), "modes": {}}
    for mode, d in diffs.items():
        heat = render_difference(d, scale_max)
        outlined = cv2.rectangle(heat.copy(), (left, top), (left + WINDOW - 1, top + WINDOW - 1), (17, 17, 17),
                                 max(1, max(d.shape) // 400))
        visuals["modes"][mode] = {"watermarked": _preview(marked[mode]), "heatmap": _preview(outlined),
                                  "detail": _zoom(heat, top, left)}
    image_hash = hashlib.sha256(image_bytes).hexdigest()
    payload_hash = hashlib.sha256(payload).hexdigest()
    return json_safe({
        "experiment_id": hashlib.sha256(f"{image_hash}{payload_hash}{alpha}".encode()).hexdigest()[:16],
        "created_at": datetime.fromtimestamp(time.time(), timezone.utc).isoformat(timespec="seconds"),
        "image": {"sha256": image_hash, "width": image.shape[1], "height": image.shape[0], "kind": image_kind(image)},
        "configuration": {
            "embedding_strength": alpha, "coefficients": [list(c) for c in cfg.MID_FREQUENCY_COORDINATES],
            "payload_bytes": len(payload), "payload_bits_with_header": int(bits.size), "payload_sha256": payload_hash,
            "noise_seed": 1,
            "held_constant": ["source image", "encrypted payload bits", "password", "embedding strength",
                              "coefficient positions", "distortion parameters"],
        },
        "software": {"inkseal": cfg.VERSION, "python": platform.python_version(), "numpy": np.__version__,
                     "opencv": cv2.__version__},
        "reproducibility": "Salt and nonce are random, so a new run embeds different bits and values can differ slightly.",
        "results": results,
        "display": {"scale_max": scale_max, "clip_percentile": CLIP_PERCENTILE, "mapping": "linear, white to crimson",
                    "window": {"top": top, "left": left, "width": min(WINDOW, image.shape[1]),
                               "height": min(WINDOW, image.shape[0]), "zoom": ZOOM}},
        "visuals": visuals,
    })
