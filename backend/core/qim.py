"""Quantization Index Modulation (even/odd lattice).

Embedding   : k  = 2 * round((c / Δ - b) / 2) + b ,   c' = Δ * k
Extraction  : b  = round(c' / Δ) mod 2

The lattice ``Δ * (2m + b)`` contains only points whose index parity equals ``b``.
``c'`` is the lattice point nearest to ``c`` (distance <= Δ), so the per-coefficient
distortion is bounded by Δ.  Decoding is correct whenever the perturbation applied
after embedding stays below Δ/2 in magnitude.

``numpy.round`` rounds exact halves to the nearest even integer; this only affects
inputs lying exactly on a decision boundary and does not change the guarantees.
"""
from __future__ import annotations

import numpy as np


def _check_delta(delta: float) -> float:
    d = float(delta)
    if not np.isfinite(d) or d <= 0:
        raise ValueError("Embedding strength delta must be a finite positive number.")
    return d


def _check_bits(bits) -> np.ndarray:
    b = np.asarray(bits)
    if b.size and (not np.isin(b, (0, 1)).all()):
        raise ValueError("Bits must be 0 or 1.")
    return b.astype(np.int64)


def _check_coeffs(coeffs) -> np.ndarray:
    c = np.asarray(coeffs, dtype=np.float64)
    if not np.all(np.isfinite(c)):
        raise ValueError("Coefficients must be finite.")
    return c


def qim_index(coeffs, bits, delta: float) -> np.ndarray:
    """Quantization index k of the lattice point chosen for (c, b)."""
    d = _check_delta(delta)
    c = _check_coeffs(coeffs)
    b = _check_bits(bits)
    return (2 * np.round((c / d - b) / 2.0) + b).astype(np.int64)


def qim_encode(coeffs, bits, delta: float):
    """Return the modified coefficient(s) c' = Δ·k carrying ``bits``. Vectorised."""
    d = _check_delta(delta)
    out = d * qim_index(coeffs, bits, d)
    return float(out) if out.ndim == 0 else out


def qim_decode(coeffs, delta: float):
    """Recover bit(s) as round(c'/Δ) mod 2. Vectorised; returns int (scalar) or ndarray."""
    d = _check_delta(delta)
    c = _check_coeffs(coeffs)
    out = np.mod(np.round(c / d).astype(np.int64), 2)
    return int(out) if out.ndim == 0 else out
