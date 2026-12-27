# Robustness experiments

## Method
`POST /api/experiment` (form fields `image`, `owner_name`, `password`, `alpha`) encrypts one payload, embeds it with each mode (`checkerboard`, `hybrid`, `dct`), applies every distortion in `ATTACKS` (`backend/benchmark.py`) and decodes the result.

Held constant across modes: source image, encrypted bits, password, Δ, coefficient positions, distortion parameters (noise seed 1).

- PSNR, SSIM, MSE: original vs watermarked, before distortion.
- BER: fraction of wrongly decoded bits, 32-bit header included. About 0.5 is chance.
- Authentication: AES-GCM accepts the recovered payload. There is no error correction, so a small BER can fail.

## Reproduce
1. `pip install -r requirements.txt`, then start the server as described in the README.
2. Comparison page: choose an image (for example `samples/astronaut_512.png`), owner, password and Δ, then **Run robustness experiment**.
3. Download the JSON or CSV. The report records the image SHA-256, payload SHA-256 and library versions.

For several images at once: `python backend/cli.py benchmark`.

Salt and nonce are random, so runs are not bit-identical. The report omits the password and payload, so it cannot replay a run exactly.

## Limitations
- No pure DST mode; DST appears only inside Checkerboard and Hybrid.
- One image and one payload per run; no confidence intervals.
- Images with alpha: only the lossless condition runs.
- Results do not establish general robustness or rank the modes.

## Difference maps
Value per pixel: |original − watermarked| averaged over colour channels (alpha excluded). One linear white-to-crimson scale is shared by the modes; its maximum is the 99th percentile of changed pixels, and larger values are clipped. Statistics are unclipped. Because payload blocks fill row by row from the top-left, a short payload changes only the top of an image, so the report also magnifies a 96 px window there. Previews of large images are downscaled; the magnified window is not.

If a mode cannot embed for any reason, it is reported as `embed_failed` with the exception type and message, and the other modes still run. `/api/compare` remains for existing API clients; the interface uses only `/api/experiment`.
