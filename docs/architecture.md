# Architecture

## Layers

| Layer | Files | Responsibility |
|---|---|---|
| Presentation | `frontend/*` | Six hash-routed pages; every number comes from the API |
| Transport | `backend/app.py`, `backend/cli.py` | Upload limits, error mapping, serialisation (PNG data URIs) |
| Engine | `core/watermark.py` | Embed / extract / compare / inspect orchestration |
| Primitives | `core/transforms.py`, `qim.py`, `crypto_utils.py`, `capacity.py`, `metrics.py`, `image_utils.py`, `validation.py` | Single-purpose, independently tested |
| Config | `config.py` | Every tunable constant; crypto parameters are **not** env-overridable |

The engine knows nothing about HTTP; the API/CLI know nothing about DCT. All three front-ends (UI, API, CLI) call the same
`embed_watermark` / `extract_watermark`.

## Embed data flow

```
image bytes → decode_image (PNG/JPEG, size & pixel limits) → uint8 gray | BGR | BGRA
metadata → validate → canonical JSON → AES-256-GCM (PBKDF2 key) → payload
payload → uint32_be length ‖ payload → bit stream (MSB first)
capacity check (reject, never truncate)
BGR → YCrCb, take Y; eligible blocks (complete 8×8, alpha all 255), row-major
per used block: clamp pixels (saturation guard) → transform(mode) → QIM on 4 coefficients → inverse transform
render 8-bit → read back → correct & retry (≤ 6 passes) → refuse if any bit still wrong
only pixels of used blocks are replaced; everything else, and alpha, is bit-identical to the input
```

## Extraction data flow

Same decode and eligibility → forward transform of the first 32/4 = 8 blocks → QIM decode → length
→ validate (≥ minimum, ≤ 16 KiB, ≤ capacity) → decode exactly that many bits → parse → AES-GCM decrypt.
Outcomes (`status`): `verified`, `authentication_failed`, `extraction_failed`, `insufficient_capacity`, `invalid_image`,
`invalid_parameters`. Unsupported/corrupt uploads are HTTP 4xx errors from the API.

## Design decisions

* **Single traversal definition.** `_eligible_positions` (row-major `argwhere`) is used by embed, extract and inspect.
* **Decision margin.** QIM moves a coefficient by at most Δ, so the guard `[⌈Δ⌉+1, 254−⌈Δ⌉]` plus the closed loop
  prevents silent 8-bit saturation damage.
* **Same payload across modes** in `/api/compare`, so differences are due to the transform only.
* **Stateless server.** Nothing is persisted; "recent operations" live in the browser session only.
* **Errors without secrets.** Validation errors drop input values; unexpected exceptions return a generic message.
