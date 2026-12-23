"""2-D block transforms: DCT-II, DST-II, hybrid, and the three selectable modes.

Conventions (all orthonormal, SciPy ``norm="ortho"``)
-----------------------------------------------------
* Arrays are indexed ``block[row, col]``; the last two axes are always (row, col), so
  every function accepts a single 8x8 block or a stack ``(..., 8, 8)``.
* ``dct2``  : DCT-II along both axes.  Coefficient (0, 0) is the DC term.
* ``dst2``  : DST-II along both axes (separable: columns then rows).  Index ``k``
  corresponds to sine frequency ``k + 1``; there is no DC term.
* ``hybrid``: DCT-II along each row (axis -1, i.e. across columns) followed by DST-II
  along each column (axis -2, i.e. across rows).  The inverse applies the inverse
  DST on axis -2 first, then the inverse DCT on axis -1.
* Checkerboard: block (br, bc) uses DCT when ``(br + bc)`` is even, DST when odd,
  where (br, bc) are zero-based block-grid coordinates.  This is a true
  checkerboard (both horizontal and vertical neighbours alternate).
* Pure DCT: DCT for every block.

Orthonormal transforms are energy-preserving (Parseval) and exactly invertible up
to floating-point error (~1e-13 for 8x8 blocks).
"""
from __future__ import annotations

import numpy as np
from scipy import fft as sfft

import config as cfg
from .validation import validate_mode

_AX_ROW, _AX_COL = -2, -1


# ------------------------------------------------------------------ DCT / DST
def dct2(block: np.ndarray) -> np.ndarray:
    return sfft.dctn(block, type=2, norm="ortho", axes=(_AX_ROW, _AX_COL))


def idct2(coeffs: np.ndarray) -> np.ndarray:
    return sfft.idctn(coeffs, type=2, norm="ortho", axes=(_AX_ROW, _AX_COL))


def dst2(block: np.ndarray) -> np.ndarray:
    """Separable orthonormal 2-D DST-II (rows then columns)."""
    tmp = sfft.dst(block, type=2, norm="ortho", axis=_AX_COL)
    return sfft.dst(tmp, type=2, norm="ortho", axis=_AX_ROW)


def idst2(coeffs: np.ndarray) -> np.ndarray:
    tmp = sfft.idst(coeffs, type=2, norm="ortho", axis=_AX_ROW)
    return sfft.idst(tmp, type=2, norm="ortho", axis=_AX_COL)


def hybrid_forward(block: np.ndarray) -> np.ndarray:
    """DCT-II on each row, then DST-II on each column."""
    tmp = sfft.dct(block, type=2, norm="ortho", axis=_AX_COL)
    return sfft.dst(tmp, type=2, norm="ortho", axis=_AX_ROW)


def hybrid_inverse(coeffs: np.ndarray) -> np.ndarray:
    tmp = sfft.idst(coeffs, type=2, norm="ortho", axis=_AX_ROW)
    return sfft.idct(tmp, type=2, norm="ortho", axis=_AX_COL)


# ------------------------------------------------------------- mode dispatch
def block_kind(mode: str, block_row: int, block_col: int) -> str:
    """Which basic transform a block uses: 'dct', 'dst' or 'hybrid'."""
    mode = validate_mode(mode)
    if mode == cfg.MODE_DCT:
        return "dct"
    if mode == cfg.MODE_HYBRID:
        return "hybrid"
    return "dct" if (int(block_row) + int(block_col)) % 2 == 0 else "dst"


_FWD = {"dct": dct2, "dst": dst2, "hybrid": hybrid_forward}
_INV = {"dct": idct2, "dst": idst2, "hybrid": hybrid_inverse}


def forward_block(block, mode: str, block_row: int, block_col: int) -> np.ndarray:
    return _FWD[block_kind(mode, block_row, block_col)](np.asarray(block, dtype=np.float64))


def inverse_block(coeffs, mode: str, block_row: int, block_col: int) -> np.ndarray:
    return _INV[block_kind(mode, block_row, block_col)](np.asarray(coeffs, dtype=np.float64))


def _apply_stack(stack: np.ndarray, mode: str, rows: np.ndarray, cols: np.ndarray, table) -> np.ndarray:
    mode = validate_mode(mode)
    stack = np.asarray(stack, dtype=np.float64)
    if mode == cfg.MODE_DCT:
        return table["dct"](stack)
    if mode == cfg.MODE_HYBRID:
        return table["hybrid"](stack)
    out = np.empty_like(stack)
    even = ((np.asarray(rows) + np.asarray(cols)) % 2) == 0
    if even.any():
        out[even] = table["dct"](stack[even])
    if (~even).any():
        out[~even] = table["dst"](stack[~even])
    return out


def forward_blocks(stack, mode: str, rows, cols) -> np.ndarray:
    """Forward transform of ``(n, 8, 8)`` blocks located at grid positions (rows[i], cols[i])."""
    return _apply_stack(stack, mode, rows, cols, _FWD)


def inverse_blocks(stack, mode: str, rows, cols) -> np.ndarray:
    return _apply_stack(stack, mode, rows, cols, _INV)


# ------------------------------------------------------------ inspection aids
def reconstruction_error(block, mode: str, block_row: int = 0, block_col: int = 0) -> float:
    """Max |x - T^-1(T(x))| for a block under the given mode (numerical validation)."""
    b = np.asarray(block, dtype=np.float64)
    rec = inverse_block(forward_block(b, mode, block_row, block_col), mode, block_row, block_col)
    return float(np.max(np.abs(rec - b)))


def frequency_map(coeff_stack: np.ndarray) -> np.ndarray:
    """Mean |coefficient| per (u, v) position over a stack of coefficient blocks."""
    c = np.asarray(coeff_stack, dtype=np.float64)
    if c.size == 0:
        return np.zeros((cfg.BLOCK_SIZE, cfg.BLOCK_SIZE))
    return np.mean(np.abs(c), axis=0)


def frequency_band(u: int, v: int) -> str:
    """Informal band label by index sum: DC / low / mid / high (documented in docs)."""
    if (u, v) == (0, 0):
        return "dc"
    s = u + v
    return "low" if s <= 2 else ("mid" if s <= 6 else "high")
