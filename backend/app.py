"""INKSEAL FastAPI application.

Run:  ``python backend/app.py``  or  ``uvicorn app:app --app-dir backend``

All processing is in memory: uploads are never written to disk, and no endpoint
accepts a filesystem path.  The frontend is served from the same origin, so no CORS
middleware is needed (and none is enabled).
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from fastapi import FastAPI, File, Form, Request, UploadFile  # noqa: E402
from fastapi.exceptions import RequestValidationError  # noqa: E402
from fastapi.responses import JSONResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402

import config as cfg  # noqa: E402
from core import crypto_utils  # noqa: E402
from core.capacity import compute_capacity  # noqa: E402
from core.image_utils import (decode_image, difference_heatmap, encode_png, image_kind, make_preview,  # noqa: E402
                              to_data_uri)
from core.metrics import json_safe  # noqa: E402
from core.validation import (InkSealError, InvalidParameterError, UploadTooLargeError,  # noqa: E402
                             serialize_metadata, validate_alpha, validate_metadata, validate_mode,
                             validate_password)
from experiments import run_experiment  # noqa: E402
from core.watermark import (compare_modes, embed_watermark, extract_watermark, inspect_block,  # noqa: E402
                            spectrum_maps)

app = FastAPI(title="INKSEAL API", version=cfg.VERSION, description=cfg.APP_TAGLINE,
              docs_url="/api/docs", openapi_url="/api/openapi.json", redoc_url=None)


# ------------------------------------------------------------------- errors
def _error(status: int, code: str, message: str, details=None) -> JSONResponse:
    body = {"error": {"code": code, "message": message}}
    if details:
        body["error"]["details"] = details
    return JSONResponse(status_code=status, content=body, headers={"Cache-Control": "no-store"})


@app.exception_handler(InkSealError)
async def _inkseal_error(_: Request, exc: InkSealError):
    return _error(exc.http_status if exc.http_status >= 400 else 400, exc.code, exc.message)


@app.exception_handler(RequestValidationError)
async def _validation_error(_: Request, exc: RequestValidationError):
    # Deliberately omit the offending "input" values: they may contain passwords.
    details = [{"field": ".".join(str(p) for p in e["loc"] if p != "body"), "message": e["msg"]}
               for e in exc.errors()]
    return _error(422, "validation_error", "Request is missing or has invalid parameters.", details)


@app.exception_handler(Exception)
async def _unexpected(_: Request, exc: Exception):
    # Generic message only: never echo exception text that might embed user data.
    return _error(500, "internal_error", "An unexpected error occurred while processing the request.")


@app.middleware("http")
async def _limit_body(request: Request, call_next):
    cl = request.headers.get("content-length")
    if cl and cl.isdigit() and int(cl) > 3 * cfg.MAX_UPLOAD_BYTES + 65536:
        return _error(413, "upload_too_large", "Request body is too large.")
    resp = await call_next(request)
    if request.url.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store"
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    return resp


# ------------------------------------------------------------------ helpers
def _read_upload(file: UploadFile | None, name: str = "image") -> bytes:
    if file is None:
        raise InvalidParameterError(f"File field '{name}' is required.")
    data = file.file.read(cfg.MAX_UPLOAD_BYTES + 1)
    if len(data) > cfg.MAX_UPLOAD_BYTES:
        raise UploadTooLargeError(f"Upload exceeds the {cfg.MAX_UPLOAD_BYTES // (1024 * 1024)} MB limit.")
    if not data:
        raise InvalidParameterError(f"File field '{name}' is empty.")
    return data


def _load(file, name="image"):
    return decode_image(_read_upload(file, name))


def _metadata_from_form(owner_name, email, organization, title, description, copyright_notice) -> dict:
    return {"owner_name": owner_name, "email": email, "organization": organization, "title": title,
            "description": description, "copyright": copyright_notice}


def _uri(img, preview=True) -> str:
    return to_data_uri(encode_png(make_preview(img) if preview else img))


def _heat_uri(original, marked):
    heat, gain, mx, _ = difference_heatmap(original, marked)
    return to_data_uri(encode_png(make_preview(heat))), gain, mx


# --------------------------------------------------------------- endpoints
@app.get("/api/health")
def health():
    return {"status": "ok", "service": cfg.APP_NAME, "version": cfg.VERSION}


@app.get("/api/config")
def config_info():
    return {
        "app": cfg.APP_NAME, "tagline": cfg.APP_TAGLINE, "version": cfg.VERSION,
        "transform_modes": [
            {"id": "checkerboard", "name": "Checkerboard DCT-DST",
             "description": "Blocks alternate DCT / DST by (block_row + block_col) parity."},
            {"id": "hybrid", "name": "Hybrid DCT-DST",
             "description": "DCT-II across each row, DST-II down each column, in every block."},
            {"id": "dct", "name": "Pure DCT", "description": "DCT-II in every block (baseline)."}],
        "default_mode": cfg.DEFAULT_MODE, "default_alpha": cfg.DEFAULT_ALPHA,
        "alpha_min": cfg.ALPHA_MIN, "alpha_max": cfg.ALPHA_MAX,
        "mid_frequency_coordinates": [list(c) for c in cfg.MID_FREQUENCY_COORDINATES],
        "bits_per_block": len(cfg.MID_FREQUENCY_COORDINATES), "block_size": cfg.BLOCK_SIZE,
        "max_upload_bytes": cfg.MAX_UPLOAD_BYTES, "password_min_length": cfg.PASSWORD_MIN_LENGTH,
        "metadata_fields": ["owner_name", *cfg.METADATA_OPTIONAL_FIELDS],
        "encryption": crypto_utils.encryption_info(),
    }


@app.post("/api/capacity")
def capacity(image: UploadFile = File(...), owner_name: str | None = Form(None), email: str | None = Form(None),
             organization: str | None = Form(None), title: str | None = Form(None),
             description: str | None = Form(None), copyright: str | None = Form(None)):
    img = _load(image)
    meta_len = None
    if owner_name and owner_name.strip():
        meta_len = len(serialize_metadata(validate_metadata(
            _metadata_from_form(owner_name, email, organization, title, description, copyright))))
    cap = compute_capacity(img, meta_len)
    return json_safe({"capacity": cap.to_dict(), "image_kind": image_kind(img),
                      "preview": _uri(img)})


@app.post("/api/embed")
def embed(image: UploadFile = File(...), owner_name: str = Form(...), password: str = Form(...),
          transform_mode: str = Form(cfg.DEFAULT_MODE), alpha: float = Form(cfg.DEFAULT_ALPHA),
          email: str | None = Form(None), organization: str | None = Form(None), title: str | None = Form(None),
          description: str | None = Form(None), copyright: str | None = Form(None)):
    mode, a = validate_mode(transform_mode), validate_alpha(alpha)
    validate_password(password, for_embedding=True)
    img = _load(image)
    meta = _metadata_from_form(owner_name, email, organization, title, description, copyright)
    res = embed_watermark(img, meta, password, mode, a)
    heat, gain, mx = _heat_uri(img, res.image)
    return json_safe({
        "status": "ok",
        "image_kind": image_kind(img),
        "watermarked_image": _uri(res.image, preview=False),
        "original_preview": _uri(img),
        "difference_heatmap": heat, "heatmap_gain": gain, "max_abs_difference": mx,
        "spectrum": spectrum_maps(img, res.image, mode),
        "metrics": res.metrics,
        "capacity": res.capacity.to_dict(),
        "encryption": crypto_utils.encryption_info(res.encrypted_payload_bytes),
        "stats": res.stats(),
        "processing_time_ms": round(res.processing_time_s * 1000, 2),
        "note": ("Output is always a lossless PNG. Quality metrics describe visual fidelity only; they say "
                 "nothing about robustness to editing or compression."),
    })


@app.post("/api/verify")
def verify(image: UploadFile = File(...), password: str = Form(...),
           transform_mode: str = Form(cfg.DEFAULT_MODE), alpha: float = Form(cfg.DEFAULT_ALPHA)):
    mode, a = validate_mode(transform_mode), validate_alpha(alpha)
    validate_password(password, for_embedding=False)
    img = _load(image)
    res = extract_watermark(img, password, mode, a)
    body = res.to_dict()
    body["image_kind"] = image_kind(img)
    return body  # HTTP 200: verification outcomes are results, not request errors


@app.post("/api/inspect")
def inspect(original: UploadFile = File(...), watermarked: UploadFile = File(...), block_row: int = Form(0),
            block_col: int = Form(0), transform_mode: str = Form(cfg.DEFAULT_MODE),
            alpha: float = Form(cfg.DEFAULT_ALPHA)):
    mode, a = validate_mode(transform_mode), validate_alpha(alpha)
    o, w = _load(original, "original"), _load(watermarked, "watermarked")
    return inspect_block(o, w, block_row, block_col, mode, a)


@app.post("/api/experiment")
def experiment(image: UploadFile = File(...), owner_name: str = Form(...), password: str = Form(...),
               alpha: float = Form(cfg.DEFAULT_ALPHA)):
    a = validate_alpha(alpha)
    validate_password(password, for_embedding=True)
    raw = image.file.read(cfg.MAX_UPLOAD_BYTES + 1)
    image.file.seek(0)
    img = _load(image)
    meta = _metadata_from_form(owner_name, None, None, None, None, None)
    return run_experiment(img, raw, meta, password, a)


@app.post("/api/compare")
def compare(image: UploadFile = File(...), owner_name: str = Form(...), password: str = Form(...),
            alpha: float = Form(cfg.DEFAULT_ALPHA), email: str | None = Form(None),
            organization: str | None = Form(None), title: str | None = Form(None),
            description: str | None = Form(None), copyright: str | None = Form(None)):
    a = validate_alpha(alpha)
    validate_password(password, for_embedding=True)
    img = _load(image)
    meta = _metadata_from_form(owner_name, email, organization, title, description, copyright)
    rows = []
    for r in compare_modes(img, meta, password, a):
        res, ex = r["result"], r["extraction"]
        heat, gain, mx = _heat_uri(img, res.image)
        rows.append({
            "mode": r["mode"], "metrics": res.metrics, "stats": res.stats(),
            "capacity_bits": res.capacity.usable_capacity_bits, "embed_time_ms": round(r["embed_time_s"] * 1000, 2),
            "extraction_status": ex.status, "authenticated": ex.authenticated,
            "difference_heatmap": heat, "heatmap_gain": gain, "max_abs_difference": mx,
        })
    return json_safe({"alpha": a, "identical_payload_bits": True, "image_kind": image_kind(img),
                      "original_preview": _uri(img), "results": rows,
                      "note": "One image, one encrypted payload and one strength for all modes. Results are "
                              "empirical for this image only; they do not establish that any mode is superior."})


# ------------------------------------------------------------------ frontend
if cfg.FRONTEND_DIR.exists():
    app.mount("/", StaticFiles(directory=str(cfg.FRONTEND_DIR), html=True), name="frontend")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app:app", host=cfg.HOST, port=cfg.PORT, app_dir=os.path.dirname(os.path.abspath(__file__)))
