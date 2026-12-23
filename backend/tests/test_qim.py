import numpy as np
import pytest

from core.qim import qim_decode, qim_encode, qim_index

RNG = np.random.default_rng(3)


@pytest.mark.parametrize("delta", [2, 5, 15, 40, 64])
def test_embed_and_extract_both_bits(delta):
    c = RNG.uniform(-300, 300, 500)
    for bit in (0, 1):
        cm = qim_encode(c, np.full(c.shape, bit), delta)
        assert np.all(qim_decode(cm, delta) == bit)
        assert np.max(np.abs(cm - c)) <= delta + 1e-9           # distortion bound
        assert np.all(np.mod(np.round(cm / delta), 2) == bit)   # lattice parity


def test_formula_matches_specification_exactly():
    c, d = 37.3, 15.0
    for b in (0, 1):
        k = 2 * np.round((c / d - b) / 2) + b
        assert qim_encode(c, b, d) == d * k
        assert qim_index(c, b, d) == k


def test_scalar_inputs_and_types():
    assert qim_encode(7.0, 1, 15) == 15.0
    assert qim_decode(15.0, 15) == 1 and isinstance(qim_decode(15.0, 15), int)
    assert qim_decode(0.0, 15) == 0


def test_negative_coefficients():
    for c in (-0.1, -7.4, -22.5, -100.0, -301.7):
        for b in (0, 1):
            assert qim_decode(qim_encode(c, b, 15), 15) == b
    assert qim_encode(-15.0, 1, 15) == -15.0          # k = -1 is odd


def test_boundary_values():
    d = 15.0
    # exactly on lattice points: unchanged
    assert qim_encode(0.0, 0, d) == 0.0 and qim_encode(15.0, 1, d) == 15.0 and qim_encode(30.0, 0, d) == 30.0
    # coefficient on the opposite lattice must move by exactly delta
    assert abs(qim_encode(15.0, 0, d) - 15.0) == d
    # tiny / huge magnitudes
    assert qim_decode(qim_encode(1e-12, 1, d), d) == 1
    assert qim_decode(qim_encode(1e9 + 0.3, 0, d), d) == 0


def test_decision_boundary_tolerance_is_half_delta():
    d = 15.0
    c = RNG.uniform(-200, 200, 2000)
    bits = RNG.integers(0, 2, 2000)
    cm = qim_encode(c, bits, d)
    ok = qim_decode(cm + RNG.uniform(-0.499, 0.499, 2000) * d, d)
    assert np.array_equal(ok, bits)                       # perturbations below d/2 never flip a bit
    flipped = qim_decode(cm + 0.55 * d * np.where(cm >= 0, 1, -1), d)
    assert not np.array_equal(flipped, bits)              # beyond d/2 bits flip: strength is no robustness guarantee


def test_extracting_with_wrong_delta_is_unreliable():
    c = RNG.uniform(-200, 200, 4000)
    bits = RNG.integers(0, 2, 4000)
    wrong = qim_decode(qim_encode(c, bits, 15.0), 12.0)
    assert 0.2 < np.mean(wrong != bits) < 0.8


@pytest.mark.parametrize("bad", [0, -1, float("nan"), float("inf")])
def test_invalid_delta(bad):
    with pytest.raises(ValueError):
        qim_encode(1.0, 0, bad)
    with pytest.raises(ValueError):
        qim_decode(1.0, bad)


def test_invalid_bits_and_coefficients():
    with pytest.raises(ValueError):
        qim_encode(1.0, 2, 15)
    with pytest.raises(ValueError):
        qim_encode(float("nan"), 1, 15)
    with pytest.raises(ValueError):
        qim_decode(float("inf"), 15)
