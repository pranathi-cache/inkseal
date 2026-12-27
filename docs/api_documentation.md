# API documentation

Base URL `http://127.0.0.1:8000`. Interactive docs: `/api/docs`, schema `/api/openapi.json`.
All POST endpoints take `multipart/form-data`. Max upload 10 MB (`INKSEAL_MAX_UPLOAD_MB`), 16 MP, PNG/JPEG only.
Errors: `{"error": {"code", "message", "details?"}}` with 413/415/422/500. Passwords are never echoed.

## GET /api/health
`{"status":"ok","service":"INKSEAL","version":"1.0.0"}`

## GET /api/config
Modes, default/limit strengths, coordinates, upload limit, encryption parameters.

## POST /api/capacity
Fields: `image`, optional `owner_name` and metadata fields. Returns `capacity` (eligible blocks, usable bits/bytes, required bits,
remaining, utilisation %, `fits`) and a preview.

## POST /api/embed
Fields: `image`, `owner_name`, `password` (≥ 8), `transform_mode` (`checkerboard|hybrid|dct`), `alpha` (2–64, default 15),
optional `email, organization, title, description, copyright`.
Returns: `watermarked_image` (PNG data URI), `original_preview`, `difference_heatmap`, `heatmap_gain`, `spectrum`, `metrics`
(psnr_db, ssim, mse, …), `capacity`, `encryption`, `stats`, `processing_time_ms`.
Errors: 422 missing/invalid field, corrupt image, insufficient capacity or failed read-back; 413 too large; 415 unsupported format.

## POST /api/verify
Fields: `image`, `password`, `transform_mode`, `alpha`. HTTP 200 with
`status` ∈ `verified | authentication_failed | extraction_failed | insufficient_capacity | invalid_image | invalid_parameters`,
`authenticated`, `message`, `metadata` (**only when authenticated**), `diagnostics`.

```bash
curl -F image=@marked.png -F password='correct horse battery' -F transform_mode=checkerboard -F alpha=15 localhost:8000/api/verify
```

## POST /api/inspect
Fields: `original`, `watermarked`, `block_row`, `block_col`, `transform_mode`, `alpha`. Returns original/watermarked blocks, DCT/DST/hybrid
coefficients, QIM-modified matrix, reconstructed block, difference matrix, per-coefficient details (bit, index k, c, c′, extracted bit),
RGB/YCrCb values. Block outside the grid → 422.

## POST /api/compare
Fields: `image`, `owner_name`, `password`, `alpha`, optional metadata. Embeds the same payload bits with all three modes and verifies each.

## POST /api/experiment

Robustness experiment across all modes. See [experiments.md](experiments.md).
