# INKSEAL — DCT-DST Digital Watermarking with AES-256-GCM

*Cryptographically securing digital ownership through frequency-domain watermarking.*

INKSEAL is an educational but fully working watermarking system. It encrypts ownership
metadata with **AES-256-GCM** (key from **PBKDF2-HMAC-SHA256**, 600 000 iterations), embeds the
ciphertext into the luminance channel of an image using **8×8 DCT / DST blocks** and
**Quantization Index Modulation (QIM)**, and later extracts, decrypts and authenticates it.
It ships with a FastAPI backend, a CLI, a six-page browser lab (including a *Transform
Observatory* that shows real per-block coefficients), automated tests and a benchmark.

![Embed page](docs/screenshots/embed.png)

## Problem statement and objectives

Metadata stored in file headers (EXIF, XMP) is trivially stripped. Embedding it in the pixels
keeps it with the image; encrypting and authenticating it prevents reading or forging it
without the password. Objectives: encrypt metadata, embed it with minimal visual change,
recover and authenticate it, report real quality metrics, and let users inspect every
mathematical step. Honest scope: the watermark is **fragile** (see Limitations).

## Architecture

```
backend/
  app.py            FastAPI app (also serves frontend/)       config.py   all tunables
  cli.py            embed | verify | inspect | benchmark      benchmark.py  experiments
  inspection.py     helpers for block inspection
  core/
    transforms.py   DCT-II, DST-II, hybrid, checkerboard      qim.py        QIM encode/decode
    crypto_utils.py PBKDF2 + AES-256-GCM, payload format      capacity.py   capacity maths
    image_utils.py  decode/encode, YCrCb, alpha, heatmaps     metrics.py    PSNR/SSIM/MSE
    watermark.py    embed / extract / compare / inspect       validation.py inputs + errors
  tests/            95 pytest tests
frontend/           index.html, style.css, app.js, report.js (vanilla JS)
docs/               architecture, algorithms, maths, API, user guide
samples/  outputs/
```
Details: [docs/architecture.md](docs/architecture.md).

**Stack:** Python 3.11+, FastAPI, Uvicorn, NumPy, OpenCV, SciPy, Pillow, cryptography,
scikit-image, Pydantic, pytest, python-multipart; HTML/CSS/vanilla JS + Chart.js.

## Installation

```bash
python3 -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

## Run

```bash
python backend/app.py                # http://127.0.0.1:8000   (API docs: /api/docs)
# or: uvicorn app:app --app-dir backend --port 8000
```
Environment variables: `INKSEAL_HOST`, `INKSEAL_PORT`, `INKSEAL_MAX_UPLOAD_MB` (10),
`INKSEAL_MAX_MEGAPIXELS` (16), `INKSEAL_MID_COORDS` (e.g. `"2,3;3,2;4,1;1,4"`).

## CLI

Passwords are never accepted as arguments (shell history / process lists). Use a hidden prompt,
`--password-file`, or the `INKSEAL_PASSWORD` variable.

```bash
export INKSEAL_PASSWORD='correct horse battery'
python backend/cli.py embed  -i samples/astronaut_512.png -o outputs/marked.png --owner "Alice" --mode checkerboard --alpha 15
python backend/cli.py verify -i outputs/marked.png --mode checkerboard --alpha 15       # exit 0 verified, 1 otherwise
python backend/cli.py inspect --original samples/astronaut_512.png --watermarked outputs/marked.png --row 3 --col 4
python backend/cli.py benchmark --out outputs/benchmark
```
Exit codes: `0` success, `1` operational failure (e.g. authentication failed), `2` invalid usage.

## API

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health` | status + version |
| GET | `/api/config` | modes, limits, encryption parameters |
| POST | `/api/capacity` | capacity for an image (+ optional metadata) |
| POST | `/api/embed` | encrypt + embed; returns images (data URIs), metrics, stats |
| POST | `/api/verify` | extract + authenticate |
| POST | `/api/inspect` | per-block data for the Observatory |
| POST | `/api/compare` | all three modes on one image / one payload |
| GET | `/api/docs` | OpenAPI UI |

See [docs/api_documentation.md](docs/api_documentation.md).

## Algorithms in brief

* **Colour**: BGR → YCrCb; only Y is modified; Cr/Cb carried over; alpha copied bit-exactly;
  blocks that are not fully opaque are skipped.
* **Transforms** (orthonormal, SciPy): DCT-II; DST-II; *hybrid* = DCT on rows then DST on columns;
  *checkerboard* = DCT where `(block_row + block_col)` is even, else DST.
* **QIM**: `k = 2·round((c/Δ − b)/2) + b`, `c′ = Δk`; decode `b = round(c′/Δ) mod 2`. Default Δ = 15.
* **Coefficients**: (2,3) (3,2) (4,1) (1,4) → 4 bits per block; DC never touched.
* **Payload**: `uint32_be(len) ‖ salt(16) ‖ nonce(12) ‖ ciphertext ‖ tag(16)`, bits MSB-first,
  stream bit *i* → eligible block `i // 4` (row-major), coefficient `coords[i % 4]`.
* **Closed loop**: after rendering to 8 bits the embedder re-reads the watermark; if any bit differs
  it corrects and retries, and refuses rather than emit an unreadable watermark.

Full derivations: [docs/mathematical_foundations.md](docs/mathematical_foundations.md),
[docs/algorithms.md](docs/algorithms.md).

## Security model

* AES-256-GCM via `cryptography`'s `AESGCM`; random 16-byte salt and 12-byte nonce from `os.urandom`;
  associated data `INKSEAL-v1`. Wrong password and tampering both fail GCM authentication.
* Passwords are NFKC-normalised, never logged, never echoed in errors (validation errors omit input values).
* Header length is validated against a 16 KiB limit and image capacity before any allocation.
* Uploads are processed in memory, size- and pixel-limited, PNG/JPEG only; no endpoint takes a path.
  No CORS middleware (frontend is same-origin).
* **Authentication ≠ proof of legal ownership, and ≠ whole-image integrity**: it shows that the
  metadata was encrypted with the password and not changed. Anyone with the password can embed any metadata.
* The payload header (length) and the existence of a watermark are not secret; metadata is.
  Strength is bounded by password strength.

## Limitations

* Fragile watermark. Measured on our test images (Δ = 15, see `outputs/benchmark/benchmark_report.md`):
  survives lossless PNG and Gaussian noise σ ≤ 2; mostly lost at JPEG ≤ 90 for checkerboard (DCT mode held up
  better at q75 in this run), after any resize, crop, or contrast ×1.3. No claim of robustness is made.
* Output must be PNG; saving as JPEG destroys the watermark in general.
* Extraction needs the same mode and Δ (a hint is offered when a different configuration fits).
* No synchronisation/ECC; no protection against deliberate removal.
* Embedding is refused when capacity is insufficient; 8×8 remainder pixels are not used.
* Chart.js 4.4.3 is vendored under `frontend/vendor/` for offline use.
* Frontend assets are self-hosted for offline use: Chart.js 4.4.3 and the Fraunces / IBM Plex Mono / Plus Jakarta Sans fonts (SIL OFL) under `frontend/vendor/`.
* UI theme: white / warm-paper surfaces, ink text, crimson (`#C81E1E`) for primary actions and active state, forest green (`#14532D`) for positive/structural accents. Tokens are the CSS variables at the top of `frontend/style.css`.

## Testing and benchmark

```bash
pytest                                  # 95 tests: crypto, transforms, QIM, capacity, watermark, API
python backend/cli.py benchmark         # CSVs, report, charts in outputs/benchmark/
```

## Screenshots

| Observatory | Verify |
|---|---|
| ![Observatory](docs/screenshots/observatory.png) | ![Verify](docs/screenshots/verify.png) |

## Future enhancements

Error-correcting codes and block repetition for robustness; keyed (secret) block/coefficient
permutation; JPEG-domain embedding; geometric re-synchronisation templates; Argon2id KDF in a v2 format;
digital signatures for provenance.

## License

MIT — see [LICENSE](LICENSE).

## Experiments

Method, reproduction steps and limitations: [docs/experiments.md](docs/experiments.md).
