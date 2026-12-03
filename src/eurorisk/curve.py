"""Svensson zero curve rebuilt from ECB parameters, discount factors, and curve shifts.

ECB Svensson model (continuous compounding), parameters in percent, TAU in years:

    z(t) = b0 + b1 * f(t/T1) + b2 * (f(t/T1) - e^(-t/T1)) + b3 * (f(t/T2) - e^(-t/T2)),
    f(x) = (1 - e^(-x)) / x

Rates are returned as decimals; DF(t) = exp(-z(t) t). Time t is in years (ACT/365F from the
valuation date, see dates.year_fraction_curve).

Shifts are functions of t returning a decimal rate change; they are added to the Svensson zero rate.
They serve the risk engine: parallel bump (DV01), triangular key-rate bumps (D8), and historical
scenarios interpolated from a tenor grid (D5).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

Shift = Callable[[np.ndarray], np.ndarray]
ArrayLike = float | np.ndarray


@dataclass(frozen=True)
class SvenssonParams:
    beta0: float
    beta1: float
    beta2: float
    beta3: float
    tau1: float
    tau2: float

    @classmethod
    def from_row(cls, row) -> SvenssonParams:
        return cls(row.beta0, row.beta1, row.beta2, row.beta3, row.tau1, row.tau2)


def _f(x: np.ndarray) -> np.ndarray:
    """(1 - e^-x)/x with the limit 1 at x = 0; expm1 keeps precision for small x."""
    out = np.ones_like(x)
    nz = x != 0
    out[nz] = -np.expm1(-x[nz]) / x[nz]
    return out


def svensson_zero_pct(p: SvenssonParams, t: ArrayLike) -> np.ndarray:
    """Zero rate in percent (continuous compounding) at maturities t (years)."""
    t = np.asarray(t, dtype=float)
    x1, x2 = t / p.tau1, t / p.tau2
    f1, f2 = _f(np.atleast_1d(x1)).reshape(t.shape), _f(np.atleast_1d(x2)).reshape(t.shape)
    return p.beta0 + p.beta1 * f1 + p.beta2 * (f1 - np.exp(-x1)) + p.beta3 * (f2 - np.exp(-x2))


@dataclass(frozen=True)
class Curve:
    params: SvenssonParams
    shift: Shift | None = None

    def zero(self, t: ArrayLike) -> np.ndarray | float:
        """Zero rate (decimal, continuous compounding)."""
        t_arr = np.asarray(t, dtype=float)
        z = svensson_zero_pct(self.params, t_arr) / 100.0
        if self.shift is not None:
            z = z + self.shift(t_arr)
        return float(z) if np.ndim(t) == 0 else z

    def df(self, t: ArrayLike) -> np.ndarray | float:
        t_arr = np.asarray(t, dtype=float)
        d = np.exp(-np.asarray(self.zero(t_arr)) * t_arr)
        return float(d) if np.ndim(t) == 0 else d

    def shifted(self, shift: Shift) -> Curve:
        if self.shift is None:
            return Curve(self.params, shift)
        base = self.shift
        return Curve(self.params, lambda t: base(t) + shift(t))


# --------------------------------------------------------------------------- shifts


def parallel_shift(bp: float) -> Shift:
    return lambda t: np.full(np.shape(t), bp * 1e-4)


def key_rate_weights(t: np.ndarray, keys: tuple[float, ...]) -> np.ndarray:
    """Triangular key-rate weights, shape (len(t), len(keys)).

    Weight k is 1 at key k and falls linearly to 0 at the neighbouring keys; the first and last
    weights are flat (=1) outside the end keys. The weights sum to 1 for every t, so the key-rate
    DV01s add up to the parallel DV01 (D8).
    """
    t = np.asarray(t, dtype=float).reshape(-1)
    keys_arr = np.asarray(keys, dtype=float)
    eye = np.eye(len(keys_arr))
    # np.interp extrapolates flat, which gives exactly the end-key behaviour wanted.
    return np.column_stack([np.interp(t, keys_arr, eye[k]) for k in range(len(keys_arr))])


def key_rate_shift(bp: float, k: int, keys: tuple[float, ...]) -> Shift:
    return lambda t: bp * 1e-4 * key_rate_weights(t, keys)[:, k].reshape(np.shape(t))


def grid_shift(grid: np.ndarray, dz: np.ndarray) -> Shift:
    """Decimal rate changes known on a tenor grid, linear in between, flat outside (D5)."""
    grid = np.asarray(grid, dtype=float)
    dz = np.asarray(dz, dtype=float)
    return lambda t: np.interp(t, grid, dz)
