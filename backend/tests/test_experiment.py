import csv
import io
import json
import shutil
import subprocess
from pathlib import Path

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

import experiments
from app import app
from core.validation import EmbeddingVerificationError

client = TestClient(app)


def _run(img):
    png = cv2.imencode(".png", img)[1].tobytes()
    r = client.post("/api/experiment", files={"image": ("a.png", png)},
                    data={"owner_name": "T", "password": "experiment-pass"})
    assert r.status_code == 200, r.text
    assert "experiment-pass" not in r.text
    return r.json()


def test_experiment_lossless_is_error_free_and_failures_are_reported():
    img = np.random.default_rng(0).integers(40, 200, (256, 256, 3), np.uint8)
    for result in _run(img)["results"]:
        rows = {c["condition"]: c for c in result["conditions"]}
        clean = rows["none (lossless)"]
        assert clean["bit_error_rate"] == 0 and clean["authenticated"]
        assert rows["JPEG q=50"]["bit_error_rate"] > 0 and not rows["JPEG q=50"]["authenticated"]


def test_experiment_marks_alpha_distortions_unsupported():
    img = np.full((128, 128, 4), 255, np.uint8)
    img[:, :, :3] = np.random.default_rng(0).integers(40, 200, (128, 128, 3), np.uint8)
    rows = _run(img)["results"][0]["conditions"]
    assert rows[0]["ran"] and not any(c["ran"] for c in rows[1:])


def _noise(shape):
    return np.random.default_rng(0).integers(40, 200, shape, np.uint8)


@pytest.mark.parametrize("shape", [(64, 64), (64, 64, 3), (64, 64, 4)])
def test_difference_statistics_for_gray_rgb_rgba(shape):
    a = np.full(shape, 100, np.uint8)
    b = a.copy()
    b[:8, :8] = 110
    d = experiments.absolute_difference(a, b)
    s = experiments.difference_stats(d)
    assert d.shape == (64, 64) and s["changed_pixels"] == 64 and s["max"] == 10
    assert s["bounding_box"] == {"top": 0, "left": 0, "bottom": 8, "right": 8}


def test_scale_ignores_unchanged_pixels_and_outliers():
    d = np.zeros((1000, 1000))
    d[0, :500] = 4
    d[1, 0] = 200
    scale = experiments.display_scale([d])
    assert scale == 4
    heat = experiments.render_difference(d, scale)
    assert heat[5, 5].tolist() == [255, 255, 255] and heat[1, 0].tolist() == [30, 30, 200]


@pytest.mark.parametrize("value", [0, 3])
def test_constant_difference_images(value):
    d = np.full((16, 16), float(value))
    heat = experiments.render_difference(d, experiments.display_scale([d]))
    assert np.isfinite(heat).all() and len(np.unique(heat.reshape(-1, 3), axis=0)) == 1


def test_all_modes_small_and_large_images_share_one_payload():
    for side in (128, 1024):
        out = _run(_noise((side, side, 3)))
        assert [r["mode"] for r in out["results"]] == ["checkerboard", "hybrid", "dct"]
        assert all(r["status"] == "embedded" and r["difference"]["changed_pixels"] > 0 for r in out["results"])
        assert set(out["visuals"]["modes"]) == {"checkerboard", "hybrid", "dct"}


def test_insufficient_capacity_is_reported_per_mode():
    out = _run(_noise((32, 32, 3)))
    assert all(r["error"].startswith("InsufficientCapacityError: ") and r["metrics"] is None for r in out["results"])
    assert not any(c["ran"] or c["bit_error_rate"] is not None for r in out["results"] for c in r["conditions"])


def test_one_failing_mode_does_not_stop_the_others(monkeypatch):
    real = experiments.embed_payload

    def flaky(image, payload, mode, alpha):
        if mode == "hybrid":
            raise EmbeddingVerificationError("forced")
        return real(image, payload, mode, alpha)

    monkeypatch.setattr(experiments, "embed_payload", flaky)
    status = {r["mode"]: r["status"] for r in _run(_noise((128, 128, 3)))["results"]}
    assert status == {"checkerboard": "embedded", "hybrid": "embed_failed", "dct": "embedded"}


def test_programming_errors_are_not_swallowed(monkeypatch):
    def broken(*args):
        raise TypeError("bug")

    monkeypatch.setattr(experiments, "extract_watermark", broken)
    img = _noise((128, 128, 3))
    with pytest.raises(TypeError):
        experiments.run_experiment(img, b"x", {"owner_name": "T"}, "experiment-pass", 15)


REPORT_JS = Path(__file__).parents[2] / "frontend" / "report.js"


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_chart_and_exports_match_the_report():
    """Zero BER is drawn, missing BER is not, auth failure is not zero, exports equal the results."""
    out = _run(_noise((128, 128, 3)))
    rows = out["results"][0]["conditions"]
    rows[1].update(bit_error_rate=None)
    rows[2].update(bit_error_rate=0.02, authenticated=False, extraction_status="authentication_failed")
    script = (f"const R=require({json.dumps(str(REPORT_JS))});const j=JSON.parse(require('fs').readFileSync(0));"
              "const n={checkerboard:'C',hybrid:'H',dct:'D'};"
              "console.log(JSON.stringify([R.berTable(j.results,n)+R.metricBars(j.results,n),R.toJson(j,n),R.toCsv(j)]))")
    svg, exported, table = json.loads(subprocess.run(["node", "-e", script], input=json.dumps(out), text=True,
                                                     capture_output=True, check=True).stdout)
    conditions = [c for r in out["results"] for c in r["conditions"]]
    assert svg.count("data-ber=") == sum(c["bit_error_rate"] is not None for c in conditions)
    assert 'data-ber="0"' in svg and 'data-ber="0.02"' in svg and svg.count("BER n/a") == sum(
        c["ran"] and c["bit_error_rate"] is None for c in conditions) >= 1
    assert all(title in svg for title in ("PSNR (dB)", "SSIM", "MSE", "Capacity (bits)"))
    exported = json.loads(exported)
    assert "visuals" not in exported and exported["results"] == out["results"]
    parsed = list(csv.DictReader(io.StringIO(table)))
    assert len(parsed) == len(conditions)
    for row, c in zip(parsed, conditions):
        expected = "" if c["bit_error_rate"] is None else c["bit_error_rate"]
        assert (float(row["bit_error_rate"]) if row["bit_error_rate"] else "") == expected
        assert row["authenticated"] == ("" if c["authenticated"] is None else str(c["authenticated"]).lower())


@pytest.mark.parametrize("maps", [1, 3])
def test_scale_is_safe_when_nothing_changed(maps):
    assert experiments.display_scale([np.zeros((16, 16))] * maps) == 1.0


def test_scale_pools_changed_pixels_across_zero_constant_and_mixed_maps():
    zero, constant = np.zeros((10, 10)), np.full((10, 10), 7.0)
    mixed = np.zeros((10, 10))
    mixed[:5] = np.arange(1, 51).reshape(5, 10)
    assert experiments.display_scale([constant]) == 7.0
    pooled = np.concatenate([constant.ravel(), mixed[mixed > 0]])
    assert experiments.display_scale([zero, constant, mixed]) == np.percentile(pooled, 99)


@pytest.mark.parametrize("shape", [(16, 16), (16, 16, 3), (16, 16, 4)])
def test_identical_images_give_a_white_map(shape):
    img = np.full(shape, 90, np.uint8)
    d = experiments.absolute_difference(img, img.copy())
    scale = experiments.display_scale([d])
    assert scale == 1.0 and experiments.difference_stats(d)["bounding_box"] is None
    assert (experiments.render_difference(d, scale) == 255).all()


def test_unexpected_embed_error_is_reported_and_other_modes_continue(monkeypatch):
    real = experiments.embed_payload

    def broken(image, payload, mode, alpha):
        if mode == "checkerboard":
            raise RuntimeError("boom")
        return real(image, payload, mode, alpha)

    monkeypatch.setattr(experiments, "embed_payload", broken)
    first, *rest = _run(_noise((128, 128, 3)))["results"]
    assert first["error"] == "RuntimeError: boom" and first["metrics"] is None
    assert all(c["note"] == "embedding failed: RuntimeError: boom" for c in first["conditions"])
    assert all(r["status"] == "embedded" for r in rest)
