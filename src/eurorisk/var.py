"""One-day historical VaR by full revaluation (D5, D6, D7, D9).

Scenarios: the absolute daily changes of zero rates on a fixed tenor grid over the last W days that end
on or before the VaR date t. Each change is interpolated (linear, flat outside the grid) to the
maturities of the portfolio's cash flows and added to today's curve.

With carry (D9), every scenario also ages the portfolio by one TARGET business day, the same time step
as the realised P&L it is compared with:
    P&L_s = PV_{t+1}(curve_t + dz_s) + cash paid in (t, t+1] - PV_t(curve_t)
VaR = minus the k-th worst scenario P&L, k = ceil((1 - confidence) x W); reported as a positive loss.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from eurorisk.curve import Curve, SvenssonParams, svensson_zero_pct


def zero_grid_history(params: pd.DataFrame, grid: np.ndarray) -> np.ndarray:
    """Zero rates (decimal) on the tenor grid for every row of params: shape (n_dates, n_grid)."""
    cols = [params[c].to_numpy()[:, None] for c in ("beta0", "beta1", "beta2", "beta3", "tau1", "tau2")]
    p = SvenssonParams(*cols)
    return svensson_zero_pct(p, np.broadcast_to(grid, (len(params), len(grid)))) / 100.0


def interp_matrix(grid: np.ndarray, x: np.ndarray) -> np.ndarray:
    """Matrix M with M @ values_on_grid = np.interp(x, grid, values): shape (len(x), len(grid))."""
    grid = np.asarray(grid, dtype=float)
    xc = np.clip(np.asarray(x, dtype=float), grid[0], grid[-1])
    j = np.clip(np.searchsorted(grid, xc, side="right") - 1, 0, len(grid) - 2)
    w = (xc - grid[j]) / (grid[j + 1] - grid[j])
    m = np.zeros((len(xc), len(grid)))
    rows = np.arange(len(xc))
    m[rows, j] = 1.0 - w
    m[rows, j + 1] += w
    return m


def pv_stacked(
    curve: Curve, tau: np.ndarray, amount: np.ndarray, shifts: np.ndarray | None = None
) -> np.ndarray:
    """PV of fixed flows under the curve plus optional scenario shifts (S, n) -> shape (S,) or (1,)."""
    z = np.asarray(curve.zero(tau))[None, :]
    if shifts is not None:
        z = z + shifts
    return np.exp(-z * tau[None, :]) @ amount


def var_from_pnl(pnl: np.ndarray, confidence: float) -> float:
    k = math.ceil(round((1.0 - confidence) * len(pnl), 9))
    return float(-np.sort(pnl)[k - 1])
