# Algorithms and conventions

## 1. Colour handling

| Step | Conversion | Why |
|---|---|---|
| Input | PNG/JPEG decoded to uint8 gray, BGR or BGRA (alpha kept) | Never discard transparency |
| Embed | BGR → YCrCb (OpenCV, BT.601 full range) | Luminance is perceptually dominant; separate chroma is untouched |
| Embed | Y modified, Cr/Cb unchanged | Smaller visible colour shifts |
| Output | YCrCb → BGR, only for used blocks | Everything else stays bit-identical |
| Alpha | copied exactly | Blocks not fully opaque (any alpha < 255) are skipped |
| Gray | Y = pixel | no conversion |

Dimensions not divisible by 8: only complete blocks are used; the right/bottom remainder is left untouched and the output size equals the input.
An image with too few eligible blocks for the framed payload is rejected with the numbers needed and available.

## 2. Transforms (all orthonormal, SciPy `norm="ortho"`)

* DCT-II via `dctn`; inverse `idctn`. DC = (0,0) = 8 × block mean; never modified.
* DST-II via two separable `dst` passes; inverse `idst` with matching convention. Index *k* ↔ frequency *k+1*; no DC.
* **Hybrid**: DCT-II along each row (across columns), then DST-II along each column. Inverse: inverse DST on columns, then inverse DCT on rows.
* **Checkerboard**: block (br, bc), zero-based, row-major grid: DCT if (br+bc) even, DST if odd.
* **Pure DCT**: DCT everywhere (baseline).

Reconstruction error ≈ 1e-13 (tested).

## 3. QIM

Default Δ = 15, range 2–64. `qim_encode(c, b, Δ)`: `k = 2·round((c/Δ − b)/2) + b`, `c′ = Δk`.
`qim_decode(c′, Δ) = round(c′/Δ) mod 2` (NumPy's round-half-even; ties only occur exactly on decision boundaries and are
covered by the embedding because encoded points are exact lattice points).
Trade-off: larger Δ = larger distortion and a wider ±Δ/2 decision margin per coefficient. A wider margin does not make the
watermark robust to operations that change the block grid, quantise coefficients (JPEG), or add errors beyond Δ/2.

## 4. Bit ordering and mapping

* Stream = `uint32_be(L)` (L = payload bytes) then payload bytes; `numpy.unpackbits` → MSB-first.
* Eligible blocks in row-major order; stream bit *i* → block `i // 4`, coefficient `coords[i mod 4]`.
* Each bit is written once; unused coefficients/blocks untouched.

## 5. Crypto

1. Metadata validated (owner_name required; optional email, organization, title, description, copyright; ≤ 256 chars each; ≤ 4096 B JSON). `created_at` is added.
2. Canonical JSON (sorted keys, compact), UTF-8.
3. salt = 16 random bytes; key = PBKDF2-HMAC-SHA256(NFKC(password), salt, 600 000, 32).
4. nonce = 12 random bytes; `AESGCM.encrypt(nonce, plaintext, aad="INKSEAL-v1")`.
5. Payload = salt ‖ nonce ‖ ciphertext ‖ tag (the library appends the tag to the ciphertext).
6. Decryption parses lengths defensively (min payload, max 16 KiB) and maps any `InvalidTag` to an authentication failure.

## 6. Closed-loop rendering

8-bit rounding and YCrCb→BGR clipping can flip bits. After rendering, the embedder decodes its own output; residual luminance
error is fed back (≤ 6 passes). If a bit is still wrong, embedding fails with an explicit error.

## 7. Metrics

PSNR = 10 log10(255²/MSE) (∞ for MSE 0), SSIM from scikit-image (multichannel for colour), MSE, max |Δ|, changed-pixel %.
Heatmaps are scaled so the largest difference maps to full scale and the gain is reported.
