# User guide

## Quick start
1. `source .venv/bin/activate && python backend/app.py`, open <http://127.0.0.1:8000>.
2. **Embed**: drop a PNG/JPEG, enter owner name and a password (≥ 8 characters), choose mode and Δ. The capacity box tells you whether it fits.
   Click *Encrypt & embed*, review PSNR/SSIM and the difference heatmap, then *Download watermarked PNG*.
3. **Verify**: upload the PNG, enter the same password, mode and Δ. Three outcomes: **Verified**, **Authentication failed** (wrong password or altered payload), **Extraction failed** (no/damaged watermark or wrong configuration).
4. **Observatory**: *Use last embed result* (or upload both images), then click an image block or use the Left/Right/Up/Down buttons. Compare the four QIM positions, select a coefficient (mouse or arrow keys) to see its lattice diagram, and inspect pixel, coefficient and reconstruction matrices.
5. **Comparison**: same image, payload and Δ across the three modes.

## Tips
* Keep the file as PNG. Re-saving as JPEG, resizing or cropping will usually destroy the watermark.
* Remember the mode and Δ you used; verification needs both. If they are wrong the app may suggest the right ones.
* Δ larger → more visible change; it does not guarantee survival of editing.
* Passwords cannot be recovered. Without the password, the metadata cannot be read.

## Demo script (≈ 3 minutes)
Embed `samples/astronaut_512.png` → verify with correct password (✓) → wrong password (✕) → verify with the wrong mode (extraction failed + hint) →
Observatory block (3,4) → Comparison page → `python backend/cli.py benchmark` for robustness numbers.

## Troubleshooting
* *Image cannot hold the watermark*: use a larger image or fewer/shorter metadata fields.
* *Could not render a watermark that reads back correctly*: saturated colours; try a larger Δ or another image.
* *Upload too large*: raise `INKSEAL_MAX_UPLOAD_MB`.
