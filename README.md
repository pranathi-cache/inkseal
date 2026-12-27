# INKSEAL

**Secure Frequency-Domain Image Steganography and Digital Watermarking**

INKSEAL is a frequency-domain image watermarking and ownership-verification system that integrates DCT/DST-based embedding, Quantization Index Modulation (QIM), and AES-256-GCM authenticated encryption. It provides an interactive environment for watermark embedding, extraction, verification, mathematical inspection, and robustness evaluation under image transformations. The system is designed for technical experimentation and evaluation; its robustness does not imply guaranteed copyright protection against deliberate watermark removal.

![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![NumPy](https://img.shields.io/badge/NumPy-013243?logo=numpy&logoColor=white)
![OpenCV](https://img.shields.io/badge/OpenCV-5C3EE8?logo=opencv&logoColor=white)
![SciPy](https://img.shields.io/badge/SciPy-8CAAE6?logo=scipy&logoColor=white)
![JavaScript](https://img.shields.io/badge/JavaScript-vanilla-F7DF1E?logo=javascript&logoColor=black)
![AES-256-GCM](https://img.shields.io/badge/Cryptography-AES--256--GCM-444444)
![Tests](https://img.shields.io/badge/pytest-115%20tests-0A9EDC?logo=pytest&logoColor=white)
![License: MIT](https://img.shields.io/badge/License-MIT-green)

[Preview](#product-preview) · [Architecture](#technical-architecture) · [Experiments](#experiment-and-robustness-evaluation) · [Quick start](#installation-and-quick-start) · [Limitations](#limitations-and-future-work)

## Product preview

<p align="center">
  <img src="docs/screenshots/embed.png" width="760" alt="Embed page with inputs on the left and results on the right">
  <br><em><b>Embed:</b> ownership details and settings on the left; watermarked image, difference view and quality metrics on the right.</em>
</p>

<p align="center">
  <img src="docs/screenshots/experiment.png" width="760" alt="Experiment page with configuration on the left and results dashboard on the right">
  <br><em><b>Experiment:</b> one image and payload compared across three modes, with quality charts and recovery after distortion.</em>
</p>

<p align="center">
  <img src="docs/screenshots/observatory.png" width="760" alt="Transform Observatory showing QIM coefficient positions and a lattice diagram">
  <br><em><b>Transform Observatory:</b> the real coefficients of one 8×8 block and how QIM encodes a bit.</em>
</p>

## What INKSEAL does

File-header metadata such as EXIF or XMP is easily stripped. INKSEAL writes an encrypted record into the pixel data instead, so it travels with a losslessly saved image and cannot be read without the password.

| Activity | Purpose |
|---|---|
| **Embedding** | Encrypt owner details (name required; email, organisation, title, description and copyright notice optional) and write them into a PNG |
| **Verification** | Extract, decrypt and authenticate the record, with a reason when this fails |
| **Observation** | Inspect real per-block pixels, transform coefficients and QIM decisions |
| **Experimentation** | Compare the three transform modes on quality, pixel differences and recovery |

## Technical architecture

```mermaid
flowchart TB
    subgraph EMBED["Embedding"]
        direction LR
        M["Ownership metadata<br/>+ password"] --> E["PBKDF2 key<br/>AES-256-GCM encryption"]
        E --> P["Payload encoding<br/>length + salt + nonce<br/>+ ciphertext + tag"]
        I["Image"] --> T["8×8 transform<br/>+ QIM embedding"]
        P --> T
        T --> W["Watermarked PNG"]
    end
    subgraph VERIFY["Verification"]
        direction LR
        W2["Watermarked image"] --> X["Extraction<br/>header and bits"]
        X --> D["AES-256-GCM<br/>decrypt + authenticate"]
        D --> R["Ownership metadata"]
    end
    subgraph EXPERIMENT["Experiment"]
        direction LR
        S["One image,<br/>one encrypted payload"] --> C["Embed in all<br/>three modes"]
        C --> A["17 conditions"]
        A --> B["Extract, authenticate,<br/>measure BER"]
        B --> Q["Report<br/>JSON / CSV"]
        C --> Y["Quality metrics<br/>difference maps"]
        Y --> Q
    end
    EMBED --> VERIFY
    VERIFY ~~~ EXPERIMENT
```

- **Frontend:** vanilla HTML, CSS and JavaScript with six pages: Dashboard, Embed, Verify, Observatory, Experiment and Documentation.
- **Backend:** FastAPI serves the API and the frontend. NumPy, SciPy and OpenCV do the image and signal processing. Uploads are processed in memory.
- **Cryptographic layer:** the `cryptography` library provides PBKDF2 and AES-GCM. The same core is used by the web API and the command line.

**Embedding pipeline.** The image is converted to YCrCb and only luminance (Y) is modified. Alpha is preserved, and blocks that are not fully opaque are skipped.
- **Blocks:** each 8×8 block is transformed with an orthonormal type-II DCT and/or DST.
- **Positions:** coefficients (2,3), (3,2), (4,1) and (1,4) carry one bit each, so each block holds 4 bits. The DC term is never modified.
- **QIM:** with step Δ (default 15, range 2–64), a coefficient `c` carrying bit `b` becomes `c' = Δ·k`, where `k = 2·round((c/Δ − b)/2) + b`. Decoding reads `b = round(c'/Δ) mod 2`.
- **Read-back check:** after rounding to 8-bit pixels, the embedder re-reads the bits, corrects if needed, and refuses to output an unreadable watermark.

More detail: [architecture](docs/architecture.md) · [algorithms](docs/algorithms.md) · [mathematical foundations](docs/mathematical_foundations.md).

## Transform modes

| Mode | Transform used |
|---|---|
| `checkerboard` (default) | DCT where `block_row + block_col` is even, DST where it is odd |
| `hybrid` | DCT along rows and DST along columns, in every block |
| `dct` | Pure DCT in every block (baseline) |

There is **no standalone pure DST mode**. DST is used only inside `checkerboard` and `hybrid`. The experiment embeds the same encrypted bits with each of the three modes at the same Δ, so the transform is the only deliberate difference.

## Experiment and robustness evaluation

The Experiment page compares all three modes using the **same input image, the same encrypted payload bits, password, Δ and coefficient positions**.

1. Upload a PNG or JPEG image.
2. Enter the owner name and password.
3. Set the embedding strength Δ.
4. Run the experiment.
5. Compare image quality and embedding metrics.
6. Check recovery after each distortion.
7. Read the findings and export the results as JSON or CSV.

### Metrics

| Metric | Meaning |
|---|---|
| PSNR, MSE, SSIM | Fidelity of the watermarked image to the original, before any distortion |
| Capacity | Usable payload bits in the image |
| Embedding time | Wall-clock time of one run; indicative only |
| Bit Error Rate (BER) | Fraction of embedded bits, header included, decoded wrongly; about 50% is chance |
| Outcome | Whether extraction and authentication succeeded |

There is no error correction, so even a small BER can cause authentication to fail.

### The 17 conditions

One lossless baseline and 16 distortions:

| Group | Conditions |
|---|---|
| Baseline | No distortion |
| Gaussian noise (fixed seed) | σ = 1, 2, 5 |
| JPEG compression | quality 95, 90, 75, 50 |
| Resize and restore | scale 0.9, 0.5 |
| Crop | 3 px top-left, 8 px top-left, 16 px bottom-right |
| Brightness | +10, +30 |
| Contrast | ×1.1, ×1.3 |

For images with an alpha channel, only the baseline runs. Results that could not be measured are reported as such, never as zero.

### Difference maps

Each map shows the absolute pixel change caused by embedding, on one linear scale shared by the modes. A short payload changes only the first rows of blocks, so most of a map can be white. **Difference maps show where pixels changed; they say nothing about robustness.**

Reports can be exported as **JSON** (configuration, hashes, software versions and all results) or **CSV** (one row per mode and condition). Results are experimental: they depend on the image, the payload and Δ.

## Security design

1. The metadata, with a creation timestamp, is serialised as JSON.
2. A 256-bit key is derived from the password with **PBKDF2-HMAC-SHA256, 600,000 iterations** and a random 16-byte salt.
3. **AES-256-GCM** encrypts and authenticates the JSON with a random 12-byte nonce.
4. The embedded stream is `length (32 bits) ‖ salt ‖ nonce ‖ ciphertext ‖ tag`, written into eligible blocks in row-major order.

Passwords need at least 8 characters. The length header and the existence of a watermark are not secret, and protection is only as strong as the password.

AES-GCM detects a wrong password or an altered payload. It does not protect the rest of the image, hide that a watermark exists, or prove legal ownership: anyone who knows a password can embed any metadata with it.

### Verification outcomes

| Status | Meaning |
|---|---|
| `verified` | The payload was recovered and passed authentication |
| `authentication_failed` | A payload was read, but AES-GCM rejected it: wrong password or altered bits |
| `extraction_failed` | No usable payload could be read: no watermark, different mode or Δ, or damaged data |

The API also reports `insufficient_capacity`, `invalid_image` and `invalid_parameters`.

## Installation and quick start

macOS or Linux, with Python 3.11 or newer and Git:

```bash
git clone https://github.com/pranathi-cache/inkseal.git
cd inkseal
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Start the server:

```bash
python backend/app.py
```

Open <http://127.0.0.1:8000>. Interactive API documentation is at <http://127.0.0.1:8000/api/docs>.

Optional settings are read from the environment: `INKSEAL_HOST`, `INKSEAL_PORT` (8000), `INKSEAL_MAX_UPLOAD_MB` (10), `INKSEAL_MAX_MEGAPIXELS` (16) and `INKSEAL_MID_COORDS` (for example `"2,3;3,2;4,1;1,4"`).

### Command line

The password is never accepted as an argument. The CLI reads `--password-file`, then `INKSEAL_PASSWORD`, then prompts.

```bash
python backend/cli.py embed   -i samples/astronaut_512.png -o outputs/marked.png --owner "Alice"
python backend/cli.py verify  -i outputs/marked.png
python backend/cli.py inspect --original samples/astronaut_512.png --watermarked outputs/marked.png --row 0 --col 0
python backend/cli.py benchmark --out outputs/bench-local
```

`embed` and `verify` accept `--mode` and `--alpha`; verification needs the same values used for embedding. Without `--out`, `benchmark` overwrites the committed results in `outputs/benchmark/`.

## API documentation

While the server runs, interactive documentation is at <http://127.0.0.1:8000/api/docs>.

- [API reference](docs/api_documentation.md)
- [Experiment method and reproduction](docs/experiments.md)
- [User guide](docs/user_guide.md)

## Testing

```bash
pytest
```

The suite has 115 tests covering cryptography, transforms, QIM, capacity, watermarking, the API and the experiment engine. The report and export test also uses Node.js and is skipped if Node is not installed.

All 115 tests passed on Python 3.12 at the time of writing. Coverage is not measured.

## Project structure

```text
inkseal/
├── backend/
│   ├── app.py            FastAPI app; also serves the frontend
│   ├── experiments.py    experiment engine
│   ├── benchmark.py      distortions and batch benchmark
│   ├── cli.py            command-line interface
│   ├── config.py         settings
│   ├── core/             transforms, QIM, crypto, capacity, watermark, metrics
│   └── tests/
├── frontend/             index.html, app.js, report.js, style.css, vendor/
├── docs/                 guides and screenshots
├── samples/              test images
├── outputs/benchmark/    committed benchmark results
└── requirements.txt
```

## Limitations and future work

**Current limitations**

- **Fragile watermark.** In the [committed benchmark](outputs/benchmark/benchmark_report.md) (7 opaque images, Δ = 15), every mode authenticated all images losslessly and with noise σ ≤ 2. No mode authenticated any image after noise σ = 5, JPEG quality 50, either resize, any crop or contrast ×1.3. Other conditions varied by mode and image.
- **No ranking of transforms.** An experiment uses one image and one random payload, without repeated trials or confidence intervals. It cannot show that one mode is generally better.
- **Not bit-reproducible.** Salt and nonce are random, so separate runs embed different bits.
- **No error correction or resynchronisation**, and no defence against deliberate removal.
- **PNG output is required.** Re-saving as JPEG can destroy the watermark.
- **Authentication is not proof of ownership.** Anyone who knows a password can embed any metadata with it.

**Possible future work** (not implemented)

- Error-correcting codes and block repetition
- Keyed permutation of blocks and coefficients
- Geometric resynchronisation and JPEG-domain embedding
- Repeated, multi-image experiments with statistical summaries
- Argon2id key derivation in a versioned payload format
- Digital signatures for provenance

## Author

Pranathi HL. Released under the [MIT License](LICENSE).
