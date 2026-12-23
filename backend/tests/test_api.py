import base64
import io

import numpy as np
import pytest
from fastapi.testclient import TestClient

import app as app_module
import config as cfg
from helpers import PASSWORD, png_bytes, textured

client = TestClient(app_module.app, raise_server_exceptions=False)


def post_embed(img=None, **over):
    img = textured() if img is None else img
    data = {"owner_name": "Alice Example", "email": "a@example.org", "password": PASSWORD,
            "transform_mode": "checkerboard", "alpha": "15"}
    data.update(over)
    return client.post("/api/embed", data=data, files={"image": ("in.png", png_bytes(img), "image/png")})


def data_uri_bytes(uri):
    assert uri.startswith("data:image/png;base64,")
    return base64.b64decode(uri.split(",", 1)[1])


def test_health():
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json()["status"] == "ok" and r.json()["version"] == cfg.VERSION


def test_openapi_docs_available():
    assert client.get("/api/docs").status_code == 200
    assert "/api/embed" in client.get("/api/openapi.json").json()["paths"]


def test_frontend_served():
    r = client.get("/")
    assert r.status_code == 200 and "INKSEAL" in r.text


def test_config_endpoint():
    j = client.get("/api/config").json()
    assert j["mid_frequency_coordinates"] == [[2, 3], [3, 2], [4, 1], [1, 4]] and j["default_alpha"] == 15


def test_embed_then_verify_roundtrip():
    r = post_embed()
    assert r.status_code == 200, r.text
    j = r.json()
    for key in ("watermarked_image", "original_preview", "difference_heatmap", "spectrum", "metrics", "capacity",
                "encryption", "stats", "processing_time_ms"):
        assert key in j
    assert j["metrics"]["psnr_db"] > 35 and 0.9 < j["metrics"]["ssim"] <= 1
    assert j["encryption"]["kdf_iterations"] == 600000 and j["encryption"]["cipher"] == "AES-256-GCM"
    assert PASSWORD not in r.text
    wm = data_uri_bytes(j["watermarked_image"])
    v = client.post("/api/verify", data={"password": PASSWORD, "transform_mode": "checkerboard", "alpha": "15"},
                    files={"image": ("wm.png", wm, "image/png")})
    assert v.status_code == 200
    vj = v.json()
    assert vj["status"] == "verified" and vj["authenticated"] and vj["metadata"]["owner_name"] == "Alice Example"
    assert PASSWORD not in v.text


def test_verify_wrong_password():
    wm = data_uri_bytes(post_embed().json()["watermarked_image"])
    v = client.post("/api/verify", data={"password": "wrong-password"}, files={"image": ("w.png", wm, "image/png")})
    assert v.status_code == 200
    j = v.json()
    assert j["status"] == "authentication_failed" and j["metadata"] is None and j["authenticated"] is False


def test_verify_incompatible_configuration():
    wm = data_uri_bytes(post_embed().json()["watermarked_image"])
    v = client.post("/api/verify", data={"password": PASSWORD, "transform_mode": "dct", "alpha": "15"},
                    files={"image": ("w.png", wm, "image/png")})
    assert v.json()["status"] in ("extraction_failed", "authentication_failed") and v.json()["metadata"] is None


def test_invalid_file_rejected():
    r = client.post("/api/verify", data={"password": PASSWORD}, files={"image": ("x.png", b"not an image", "image/png")})
    assert r.status_code == 415 and r.json()["error"]["code"] == "unsupported_format"
    gif = io.BytesIO()
    from PIL import Image
    Image.new("RGB", (64, 64)).save(gif, "GIF")
    r = client.post("/api/verify", data={"password": PASSWORD}, files={"image": ("x.gif", gif.getvalue(), "image/gif")})
    assert r.status_code == 415


def test_missing_parameters():
    r = client.post("/api/embed", data={"owner_name": "A"}, files={"image": ("a.png", png_bytes(textured()), "image/png")})
    assert r.status_code == 422 and r.json()["error"]["code"] == "validation_error"
    r = client.post("/api/embed", data={"owner_name": "A", "password": PASSWORD})
    assert r.status_code == 422
    assert PASSWORD not in r.text                       # validation errors must not echo inputs


def test_oversized_upload_rejected(monkeypatch):
    monkeypatch.setattr(cfg, "MAX_UPLOAD_BYTES", 2000)
    r = post_embed()
    assert r.status_code == 413 and r.json()["error"]["code"] == "upload_too_large"


def test_invalid_transform_and_alpha():
    assert post_embed(transform_mode="fourier").status_code == 422
    assert post_embed(alpha="0.1").status_code == 422
    assert post_embed(alpha="abc").status_code == 422
    assert post_embed(password="short").status_code == 422


def test_capacity_overflow_is_422():
    r = post_embed(img=textured(48, 48))
    assert r.status_code == 422 and r.json()["error"]["code"] == "insufficient_capacity"


def test_capacity_endpoint():
    r = client.post("/api/capacity", data={"owner_name": "Alice", "email": "a@b.co"},
                    files={"image": ("a.png", png_bytes(textured()), "image/png")})
    j = r.json()["capacity"]
    assert r.status_code == 200 and j["eligible_blocks"] == 24 * 32 and j["fits"] is True and j["required_bits"] > 0


def test_embed_rgba_and_gray():
    for kind in ("gray", "bgra"):
        r = post_embed(img=textured(kind=kind))
        assert r.status_code == 200 and r.json()["image_kind"] == kind


def test_inspect_endpoint_real_data():
    img = textured()
    j = post_embed(img=img).json()
    wm = data_uri_bytes(j["watermarked_image"])
    r = client.post("/api/inspect", data={"block_row": 0, "block_col": 2, "transform_mode": "checkerboard", "alpha": "15"},
                    files={"original": ("o.png", png_bytes(img), "image/png"), "watermarked": ("w.png", wm, "image/png")})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["watermark_detected"] and d["block_transform"] == "dct" and len(d["original_block"]) == 8
    bad = client.post("/api/inspect", data={"block_row": 500, "block_col": 0},
                      files={"original": ("o.png", png_bytes(img), "image/png"), "watermarked": ("w.png", wm, "image/png")})
    assert bad.status_code == 422


def test_compare_endpoint_all_modes():
    r = client.post("/api/compare", data={"owner_name": "Alice", "password": PASSWORD, "alpha": "15"},
                    files={"image": ("a.png", png_bytes(textured()), "image/png")})
    assert r.status_code == 200, r.text
    rows = r.json()["results"]
    assert [x["mode"] for x in rows] == list(cfg.TRANSFORM_MODES)
    assert all(x["authenticated"] and x["metrics"]["psnr_db"] > 35 for x in rows)
