#!/usr/bin/env python3
"""INKSEAL command-line interface.

    python backend/cli.py embed     -i photo.png -o marked.png --owner "Alice" [--mode checkerboard] [--alpha 15]
    python backend/cli.py verify    -i marked.png [--mode checkerboard] [--alpha 15] [--json]
    python backend/cli.py inspect   --original photo.png --watermarked marked.png --row 10 --col 12
    python backend/cli.py benchmark [--images a.png b.png] [--out outputs/benchmark]

Password sources (never printed, never accepted as a plain argument so it stays out of shell history
and process listings): ``--password-file FILE``, the ``INKSEAL_PASSWORD`` environment variable, or an
interactive hidden prompt.  Exit codes: 0 success, 1 operational failure (e.g. authentication failed),
2 invalid usage/input.
"""
from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import config as cfg  # noqa: E402
from core.image_utils import decode_image, difference_heatmap, encode_png  # noqa: E402
from core.validation import InkSealError  # noqa: E402
from core.watermark import embed_watermark, extract_watermark, inspect_block  # noqa: E402


def _password(args, confirm: bool) -> str:
    if getattr(args, "password_file", None):
        return Path(args.password_file).read_text(encoding="utf-8").rstrip("\r\n")
    if os.environ.get("INKSEAL_PASSWORD"):
        return os.environ["INKSEAL_PASSWORD"]
    pw = getpass.getpass("Password: ")
    if confirm and getpass.getpass("Confirm password: ") != pw:
        raise InkSealError("Passwords do not match.")
    return pw


def _read(path: str):
    p = Path(path)
    if not p.is_file():
        raise InkSealError(f"File not found: {path}")
    return decode_image(p.read_bytes())


def cmd_embed(a) -> int:
    img = _read(a.input)
    meta = {"owner_name": a.owner, "email": a.email, "organization": a.organization, "title": a.title,
            "description": a.description, "copyright": a.copyright}
    res = embed_watermark(img, meta, _password(a, True), a.mode, a.alpha)
    out = Path(a.output)
    if out.suffix.lower() != ".png":
        raise InkSealError("Output must be a .png file (lossless format required).")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(encode_png(res.image))
    if a.heatmap:
        heat, gain, _, _ = difference_heatmap(img, res.image)
        Path(a.heatmap).write_bytes(encode_png(heat))
    s = res.stats()
    print(f"Watermarked image written to {out}")
    print(f"  mode={s['transform_mode']} alpha={s['embedding_strength']} payload={s['encrypted_payload_bytes']} B "
          f"({s['total_embedded_bits']} bits) blocks used {s['used_blocks']}/{s['total_eligible_blocks']} "
          f"({s['capacity_percent']:.2f}% of capacity)")
    print(f"  PSNR={s['psnr_db']:.2f} dB  SSIM={s['ssim']:.5f}  time={s['processing_time_ms']:.0f} ms")
    return 0


def cmd_verify(a) -> int:
    res = extract_watermark(_read(a.input), _password(a, False), a.mode, a.alpha)
    if a.json:
        print(json.dumps(res.to_dict(), indent=2, ensure_ascii=False))
    else:
        print(f"Status: {res.status}\n{res.message}")
        if res.authenticated:
            for k, v in res.metadata.items():
                print(f"  {k}: {v}")
    return 0 if res.authenticated else 1


def cmd_inspect(a) -> int:
    d = inspect_block(_read(a.original), _read(a.watermarked), a.row, a.col, a.mode, a.alpha)
    if a.json:
        print(json.dumps(d, indent=2))
        return 0
    print(f"Block ({d['block_row']}, {d['block_col']}) of {d['grid_rows']}x{d['grid_cols']}; transform: "
          f"{d['block_transform']}; eligible={d['eligible']}; watermark detected={d['watermark_detected']}; "
          f"used for payload={d['used_for_payload']}")
    for c in d["coefficient_details"]:
        print(f"  ({c['row']},{c['col']}) orig={c['original_coefficient']:.3f} marked={c['watermarked_coefficient']:.3f} "
              f"k={c['quantization_index']} bit={c['extracted_bit']} embedded={c['embedded']}")
    return 0


def cmd_benchmark(a) -> int:
    from benchmark import ensure_samples, run_benchmark
    paths = [Path(p) for p in a.images] if a.images else ensure_samples()
    out = Path(a.out)
    run_benchmark(paths, out, a.alpha, robustness=not a.no_robustness)
    print(f"Benchmark complete. Results in {out}/")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="inkseal", description="INKSEAL DCT-DST watermarking with AES-256-GCM.")
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp, pw=True):
        sp.add_argument("--mode", default=cfg.DEFAULT_MODE, choices=cfg.TRANSFORM_MODES, help="transform mode")
        sp.add_argument("--alpha", type=float, default=cfg.DEFAULT_ALPHA,
                        help=f"QIM embedding strength Δ ({cfg.ALPHA_MIN}-{cfg.ALPHA_MAX}, default {cfg.DEFAULT_ALPHA})")
        if pw:
            sp.add_argument("--password-file", help="read password from this file (else $INKSEAL_PASSWORD, else prompt)")

    e = sub.add_parser("embed", help="encrypt metadata and embed it into an image")
    e.add_argument("-i", "--input", required=True)
    e.add_argument("-o", "--output", required=True, help="output PNG path")
    e.add_argument("--owner", required=True, help="owner name (required)")
    for f in ("email", "organization", "title", "description", "copyright"):
        e.add_argument(f"--{f}")
    e.add_argument("--heatmap", help="also write the amplified difference heatmap PNG here")
    common(e)
    e.set_defaults(fn=cmd_embed)

    v = sub.add_parser("verify", help="extract and authenticate the watermark")
    v.add_argument("-i", "--input", required=True)
    v.add_argument("--json", action="store_true")
    common(v)
    v.set_defaults(fn=cmd_verify)

    i = sub.add_parser("inspect", help="show transform data for one 8x8 block")
    i.add_argument("--original", required=True)
    i.add_argument("--watermarked", required=True)
    i.add_argument("--row", type=int, required=True, help="block row (0-based)")
    i.add_argument("--col", type=int, required=True, help="block column (0-based)")
    i.add_argument("--json", action="store_true")
    common(i, pw=False)
    i.set_defaults(fn=cmd_inspect)

    b = sub.add_parser("benchmark", help="evaluate all modes (quality + robustness experiments)")
    b.add_argument("--images", nargs="*", help="images to test (default: samples/, generated if missing)")
    b.add_argument("--out", default=str(cfg.OUTPUTS_DIR / "benchmark"))
    b.add_argument("--alpha", type=float, default=cfg.DEFAULT_ALPHA)
    b.add_argument("--no-robustness", action="store_true")
    b.set_defaults(fn=cmd_benchmark)
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.fn(args)
    except InkSealError as exc:
        print(f"error: {exc.message}", file=sys.stderr)
        return 2 if exc.http_status in (415, 422) else 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
