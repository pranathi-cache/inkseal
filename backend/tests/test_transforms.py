import numpy as np
import pytest

import config as cfg
from core import transforms as T
from core.image_utils import to_blocks
from core.validation import InvalidParameterError

RNG = np.random.default_rng(42)
N = 8


def dct_matrix(n=N):
    k, i = np.mgrid[0:n, 0:n]
    m = np.sqrt(2 / n) * np.cos(np.pi * (2 * i + 1) * k / (2 * n))
    m[0] /= np.sqrt(2)
    return m


def dst_matrix(n=N):
    k, i = np.mgrid[0:n, 0:n]
    m = np.sqrt(2 / n) * np.sin(np.pi * (k + 1) * (2 * i + 1) / (2 * n))
    m[n - 1] /= np.sqrt(2)
    return m


def block():
    return RNG.integers(0, 256, (N, N)).astype(float)


def test_dct_matches_textbook_definition_and_is_orthonormal():
    D, x = dct_matrix(), block()
    assert np.allclose(D @ D.T, np.eye(N))
    assert np.allclose(T.dct2(x), D @ x @ D.T)


def test_dst_matches_textbook_definition_and_is_orthonormal():
    S, x = dst_matrix(), block()
    assert np.allclose(S @ S.T, np.eye(N))
    assert np.allclose(T.dst2(x), S @ x @ S.T)


def test_dc_coefficient_is_8_times_mean_for_dct():
    x = block()
    assert np.isclose(T.dct2(x)[0, 0], 8 * x.mean())


def test_dct_dst_roundtrip():
    x = block()
    assert np.allclose(T.idct2(T.dct2(x)), x, atol=1e-10)
    assert np.allclose(T.idst2(T.dst2(x)), x, atol=1e-10)


def test_hybrid_roundtrip_and_definition():
    x = block()
    c = T.hybrid_forward(x)
    D, S = dct_matrix(), dst_matrix()
    assert np.allclose(c, S @ (x @ D.T))             # DCT on rows, DST on columns
    assert np.allclose(T.hybrid_inverse(c), x, atol=1e-10)
    assert not np.allclose(c, T.dct2(x)) and not np.allclose(c, T.dst2(x))


def test_parseval_energy_preserved():
    x = block()
    for f in (T.dct2, T.dst2, T.hybrid_forward):
        assert np.isclose((f(x) ** 2).sum(), (x ** 2).sum())


@pytest.mark.parametrize("mode", cfg.TRANSFORM_MODES)
def test_all_modes_reconstruct_every_block_position(mode):
    for r in range(4):
        for c in range(4):
            assert T.reconstruction_error(block(), mode, r, c) < 1e-10


def test_checkerboard_pattern():
    assert T.block_kind("checkerboard", 0, 0) == "dct"
    assert T.block_kind("checkerboard", 0, 1) == "dst"
    assert T.block_kind("checkerboard", 1, 0) == "dst"
    assert T.block_kind("checkerboard", 1, 1) == "dct"
    assert T.block_kind("dct", 3, 4) == "dct" and T.block_kind("hybrid", 3, 4) == "hybrid"


def test_stack_transform_matches_single_block_transform_and_inverts():
    stack = RNG.integers(0, 256, (10, N, N)).astype(float)
    rows, cols = RNG.integers(0, 5, 10), RNG.integers(0, 5, 10)
    for mode in cfg.TRANSFORM_MODES:
        co = T.forward_blocks(stack, mode, rows, cols)
        for i in range(10):
            assert np.allclose(co[i], T.forward_block(stack[i], mode, rows[i], cols[i]))
        assert np.allclose(T.inverse_blocks(co, mode, rows, cols), stack, atol=1e-10)


def test_non_square_image_block_grid_and_whole_image_reconstruction():
    img = RNG.integers(0, 256, (37, 61)).astype(float)       # not multiples of 8
    blocks = to_blocks(img)
    assert blocks.shape == (4, 7, N, N)
    for mode in cfg.TRANSFORM_MODES:
        rr, cc = np.meshgrid(np.arange(4), np.arange(7), indexing="ij")
        flat = blocks.reshape(-1, N, N)
        rec = T.inverse_blocks(T.forward_blocks(flat, mode, rr.ravel(), cc.ravel()), mode, rr.ravel(), cc.ravel())
        assert np.allclose(rec, flat, atol=1e-9)
        assert np.allclose(rec.reshape(4, 7, N, N), blocks)


def test_unknown_mode_rejected():
    with pytest.raises(InvalidParameterError):
        T.forward_block(block(), "fft", 0, 0)


def test_frequency_band_labels():
    assert T.frequency_band(0, 0) == "dc"
    assert [T.frequency_band(*c) for c in cfg.MID_FREQUENCY_COORDINATES] == ["mid"] * 4
