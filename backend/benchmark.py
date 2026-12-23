"""Experimental evaluation of the three transform modes.

Two clearly separated experiments:

1. **Lossless verification** – embed into each test image with every mode (identical metadata,
   password and strength), record PSNR / SSIM / capacity / time and whether the *unmodified*
   PNG verifies.
2. **Robustness probing** – apply common distortions to the watermarked image and report the
   raw bit-error rate (BER) of the framed bitstream and whether authenticated extraction still
   succeeds.  These are *experiments*, not guarantees: QIM with Δ=15 is a fragile watermark and
   most of these operations are expected to break it.  Results are reported as measured.

Outputs (``outputs/benchmark`` by default): ``lossless_results.csv``, ``robustness_results.csv``,
``benchmark_report.md`` and PNG charts.  The password used here is a throw-away benchmark string.
"""
from __future__ import annotations

import csv
import time
from pathlib import Path

import cv2
import numpy as np

import config as cfg
from core import crypto_utils
from core.image_utils import decode_image, encode_png, image_kind
from core.metrics import json_safe
from core.watermark import embed_payload, extract_raw_bits, extract_watermark, frame_payload

BENCH_PASSWORD = "benchmark-only-password"
BENCH_METADATA = {"owner_name": "INKSEAL Benchmark", "organization": "Benchmark Lab",
                  "title": "Test image", "email": "bench@example.org", "created_at": "2026-01-01T00:00:00Z"}


# ------------------------------------------------------------------ samples
def _synthetic(h=384, w=512, seed=7) -> np.ndarray:
    rng = np.random.default_rng(seed)
    y, x = np.mgrid[0:h, 0:w]
    base = 110 + 60 * np.sin(x / 37.0) * np.cos(y / 29.0) + 0.15 * x
    tex = cv2.GaussianBlur(rng.normal(0, 25, (h, w)).astype(np.float32), (0, 0), 1.6)
    ch = [np.clip(base + tex + off, 0, 255) for off in (0, 20, -15)]
    return np.dstack(ch).astype(np.uint8)


def ensure_samples(directory: Path = cfg.SAMPLES_DIR) -> list[Path]:
    """Create deterministic sample images (skimage's bundled test images + synthetic ones)."""
    directory.mkdir(parents=True, exist_ok=True)
    wanted = {}
    try:
        from skimage import data
        wanted["astronaut.png"] = data.astronaut()[:, :, ::-1].copy()
        wanted["camera_gray.png"] = data.camera()
        wanted["coffee.png"] = data.coffee()[:, :, ::-1].copy()
    except Exception:  # bundled data unavailable offline: synthetic images still work
        pass
    syn = _synthetic()
    wanted["synthetic_texture.png"] = syn
    alpha = np.full(syn.shape[:2], 255, np.uint8)
    cv2.circle(alpha, (syn.shape[1] // 2, syn.shape[0] // 2), 90, 0, -1)               # transparent hole
    rgba = np.dstack([syn, alpha])
    wanted["synthetic_rgba.png"] = rgba
    for name, arr in wanted.items():
        p = directory / name
        if not p.exists():
            p.write_bytes(encode_png(arr))
    return sorted(p for p in directory.iterdir() if p.suffix.lower() in (".png", ".jpg", ".jpeg"))


# ---------------------------------------------------------------- distortions
def _colour(img):
    return img[:, :, :3] if img.ndim == 3 and img.shape[2] == 4 else img


def _noise(sigma):
    def f(img):
        rng = np.random.default_rng(1)
        return np.clip(img.astype(np.float64) + rng.normal(0, sigma, img.shape), 0, 255).round().astype(np.uint8)
    return f


def _jpeg(q):
    def f(img):
        ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, q])
        return cv2.imdecode(buf, cv2.IMREAD_UNCHANGED)
    return f


def _resize(scale):
    def f(img):
        h, w = img.shape[:2]
        small = cv2.resize(img, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
        return cv2.resize(small, (w, h), interpolation=cv2.INTER_LINEAR)
    return f


ATTACKS = {
    "none (lossless)": lambda im: im,
    "gaussian noise sigma=1": _noise(1), "gaussian noise sigma=2": _noise(2), "gaussian noise sigma=5": _noise(5),
    "JPEG q=95": _jpeg(95), "JPEG q=90": _jpeg(90), "JPEG q=75": _jpeg(75), "JPEG q=50": _jpeg(50),
    "resize 0.9 and back": _resize(0.9), "resize 0.5 and back": _resize(0.5),
    "crop 3px top-left": lambda im: im[3:, 3:].copy(),
    "crop 8px top-left (grid-aligned)": lambda im: im[8:, 8:].copy(),
    "crop 16px bottom/right (grid-aligned)": lambda im: im[:-16, :-16].copy(),
    "brightness +10": lambda im: np.clip(im.astype(np.int16) + 10, 0, 255).astype(np.uint8),
    "brightness +30": lambda im: np.clip(im.astype(np.int16) + 30, 0, 255).astype(np.uint8),
    "contrast x1.1": lambda im: np.clip(im.astype(np.float64) * 1.1, 0, 255).round().astype(np.uint8),
    "contrast x1.3": lambda im: np.clip(im.astype(np.float64) * 1.3, 0, 255).round().astype(np.uint8),
}


# ------------------------------------------------------------------ runner
def run_benchmark(image_paths: list[Path], out_dir: Path, alpha: float = cfg.DEFAULT_ALPHA,
                  robustness: bool = True, log=print) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    payload = crypto_utils.encrypt_metadata(BENCH_METADATA, BENCH_PASSWORD)   # identical bits for all modes
    bits = frame_payload(payload)
    lossless, robust = [], []
    for path in image_paths:
        img = decode_image(path.read_bytes())
        log(f"[{path.name}] {img.shape[1]}x{img.shape[0]} {image_kind(img)}")
        for mode in cfg.TRANSFORM_MODES:
            t0 = time.perf_counter()
            try:
                res = embed_payload(img, payload, mode, alpha)
            except Exception as exc:  # record and continue
                lossless.append({"image": path.name, "mode": mode, "error": str(exc)})
                log(f"   {mode}: embed failed: {exc}")
                continue
            t_embed = time.perf_counter() - t0
            t0 = time.perf_counter()
            ex = extract_watermark(res.image, BENCH_PASSWORD, mode, alpha)
            t_ext = time.perf_counter() - t0
            m = res.metrics
            lossless.append({
                "image": path.name, "kind": image_kind(img), "width": img.shape[1], "height": img.shape[0],
                "mode": mode, "alpha": alpha, "psnr_db": round(m["psnr_db"], 3), "ssim": round(m["ssim"], 5),
                "mse": round(m["mse"], 5), "capacity_bits": res.capacity.usable_capacity_bits,
                "eligible_blocks": res.eligible_blocks, "used_blocks": res.used_blocks,
                "payload_bits": res.total_embedded_bits, "capacity_percent": round(res.capacity_percent, 3),
                "embed_time_ms": round(t_embed * 1000, 1), "extract_time_ms": round(t_ext * 1000, 1),
                "extraction_status": ex.status, "authenticated": ex.authenticated,
                "metadata_matches": bool(ex.metadata and ex.metadata.get("owner_name") == BENCH_METADATA["owner_name"]),
            })
            log(f"   {mode}: PSNR {m['psnr_db']:.2f} dB  SSIM {m['ssim']:.4f}  {ex.status}")
            if robustness and image_kind(img) != "bgra":
                for name, fn in ATTACKS.items():
                    dist = fn(res.image)
                    try:
                        raw = extract_raw_bits(dist, len(bits), mode, alpha)
                        ber = float(np.mean(raw != bits))
                    except Exception:
                        ber = float("nan")
                    exr = extract_watermark(dist, BENCH_PASSWORD, mode, alpha)
                    robust.append({"image": path.name, "mode": mode, "distortion": name,
                                   "bit_error_rate": round(ber, 5) if ber == ber else "",
                                   "extraction_status": exr.status, "authenticated": exr.authenticated})
    _write_csv(out_dir / "lossless_results.csv", lossless)
    _write_csv(out_dir / "robustness_results.csv", robust)
    _charts(out_dir, lossless, robust)
    _report(out_dir, lossless, robust, alpha)
    return {"lossless": lossless, "robustness": robust}


def _write_csv(path: Path, rows: list[dict]) -> None:
    if not rows:
        return
    keys = list(dict.fromkeys(k for r in rows for k in r))
    with open(path, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)


def _charts(out_dir: Path, lossless, robust) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    ok = [r for r in lossless if "psnr_db" in r]
    if ok:
        images = list(dict.fromkeys(r["image"] for r in ok))
        fig, axes = plt.subplots(1, 3, figsize=(15, 4.2))
        for ax, (key, label) in zip(axes, (("psnr_db", "PSNR (dB)"), ("ssim", "SSIM"), ("embed_time_ms", "Embed time (ms)"))):
            wdt = 0.26
            for i, mode in enumerate(cfg.TRANSFORM_MODES):
                vals = [next((r[key] for r in ok if r["image"] == im and r["mode"] == mode), np.nan) for im in images]
                ax.bar(np.arange(len(images)) + (i - 1) * wdt, vals, wdt, label=mode)
            ax.set_xticks(range(len(images)))
            ax.set_xticklabels([im.replace(".png", "") for im in images], rotation=25, ha="right", fontsize=8)
            ax.set_title(label)
            if key == "ssim":
                lo = min(r["ssim"] for r in ok)
                ax.set_ylim(max(0.0, lo - 0.01), 1.0)
        axes[0].legend(fontsize=8)
        fig.tight_layout()
        fig.savefig(out_dir / "quality_comparison.png", dpi=130)
        plt.close(fig)
    if robust:
        dist = list(ATTACKS)
        fig, axes = plt.subplots(1, 3, figsize=(15, 6), sharey=True)
        for ax, mode in zip(axes, cfg.TRANSFORM_MODES):
            vals = []
            for d in dist:
                v = [r["bit_error_rate"] for r in robust if r["mode"] == mode and r["distortion"] == d and r["bit_error_rate"] != ""]
                vals.append(100 * float(np.mean(v)) if v else np.nan)
            ax.barh(range(len(dist)), vals, color="#4f6bed")
            ax.set_yticks(range(len(dist)))
            ax.set_yticklabels(dist, fontsize=8)
            ax.invert_yaxis()
            ax.set_xlim(0, 55)
            ax.axvline(50, color="grey", ls=":", lw=1)
            ax.set_title(f"{mode}\nmean bit-error rate (%)")
        fig.tight_layout()
        fig.savefig(out_dir / "robustness_ber.png", dpi=130)
        plt.close(fig)


def _report(out_dir: Path, lossless, robust, alpha) -> None:
    ok = [r for r in lossless if "psnr_db" in r]
    L = [f"# INKSEAL benchmark report\n", f"Embedding strength Δ = {alpha}. Same encrypted payload bits for every mode and image.\n",
         "## 1. Lossless verification (unmodified PNG)\n",
         "| Image | Mode | PSNR dB | SSIM | Capacity bits | Payload bits | Embed ms | Status |", "|---|---|---|---|---|---|---|---|"]
    for r in ok:
        L.append(f"| {r['image']} | {r['mode']} | {r['psnr_db']} | {r['ssim']} | {r['capacity_bits']} | "
                 f"{r['payload_bits']} | {r['embed_time_ms']} | {r['extraction_status']} |")
    for r in lossless:
        if "error" in r:
            L.append(f"| {r['image']} | {r['mode']} | - | - | - | - | - | embed refused: {r['error']} |")
    L += ["\n### Means per mode\n", "| Mode | mean PSNR dB | mean SSIM | mean embed ms | authenticated |", "|---|---|---|---|---|"]
    for mode in cfg.TRANSFORM_MODES:
        rs = [r for r in ok if r["mode"] == mode]
        if rs:
            L.append(f"| {mode} | {np.mean([r['psnr_db'] for r in rs]):.2f} | {np.mean([r['ssim'] for r in rs]):.4f} | "
                     f"{np.mean([r['embed_time_ms'] for r in rs]):.1f} | {sum(r['authenticated'] for r in rs)}/{len(rs)} |")
    if robust:
        L += ["\n## 2. Robustness probing (experimental, opaque images only)\n",
              "Mean bit-error rate of the framed bitstream (0 % = perfect, ~50 % = random) and number of images "
              "whose metadata still authenticated.\n",
              "| Distortion | " + " | ".join(f"{m} BER % / auth" for m in cfg.TRANSFORM_MODES) + " |",
              "|---|" + "---|" * len(cfg.TRANSFORM_MODES)]
        for d in ATTACKS:
            cells = []
            for mode in cfg.TRANSFORM_MODES:
                rs = [r for r in robust if r["mode"] == mode and r["distortion"] == d]
                bers = [r["bit_error_rate"] for r in rs if r["bit_error_rate"] != ""]
                cells.append(f"{100 * np.mean(bers):.1f} / {sum(r['authenticated'] for r in rs)}/{len(rs)}" if rs else "-")
            L.append(f"| {d} | " + " | ".join(cells) + " |")
    L.append("\nThese numbers describe the tested images only and do not establish superiority of any mode or "
             "general robustness.")
    (out_dir / "benchmark_report.md").write_text("\n".join(L) + "\n", encoding="utf-8")
