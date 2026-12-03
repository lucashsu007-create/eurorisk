"""Historical VaR: quantile rule, scenario construction, and the required no-look-ahead test."""

from __future__ import annotations

import dataclasses
from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from eurorisk import dates as dt
from eurorisk.build import build_history
from eurorisk.config import load_config
from eurorisk.var import interp_matrix, var_from_pnl

CFG = load_config()


def test_var_is_kth_worst_loss():
    pnl = np.arange(-10.0, 490.0)  # 500 scenarios, worst = -10
    rng = np.random.default_rng(0)
    rng.shuffle(pnl)
    assert var_from_pnl(pnl, 0.99) == 6.0  # k = ceil(0.01 * 500) = 5th worst = -6
    assert var_from_pnl(pnl[:250], 0.99) == -np.sort(pnl[:250])[2]  # k = ceil(2.5) = 3


def test_interp_matrix_matches_np_interp():
    grid = np.array([0.25, 1.0, 2.0, 5.0, 10.0, 30.0])
    x = np.array([0.1, 0.25, 0.7, 3.3, 10.0, 29.0, 31.0])
    vals = np.array([1.0, -2.0, 0.5, 4.0, 3.0, -1.0])
    np.testing.assert_allclose(interp_matrix(grid, x) @ vals, np.interp(x, grid, vals), atol=1e-15)


def _synthetic_params(n_days: int, seed: int) -> pd.DataFrame:
    """Random-walk Svensson betas on TARGET days (taus fixed), seeded from the config seed."""
    days, d = [], date(2019, 1, 2)
    while len(days) < n_days:
        if dt.is_business_day(d):
            days.append(d)
        d += timedelta(days=1)
    rng = np.random.default_rng(seed)
    base = np.array([2.0, -1.0, 1.0, 1.5])
    betas = base + np.cumsum(rng.normal(0.0, 0.03, size=(n_days, 4)), axis=0)
    return pd.DataFrame({
        "date": [x.isoformat() for x in days], "curve_id": "G_N_A",
        "beta0": betas[:, 0], "beta1": betas[:, 1], "beta2": betas[:, 2], "beta3": betas[:, 3],
        "tau1": 1.5, "tau2": 10.0,
    })


@pytest.fixture(scope="module")
def small_cfg():
    return dataclasses.replace(CFG, window=40, sensitivity_windows=(20, 60))


def test_var_uses_no_data_after_its_date(small_cfg):
    """Required test: VaR(t) depends only on curves up to t. Overwrite every curve after t with
    different values; VaR on and before t must not change, and each VaR's scenarios end by t."""
    params = _synthetic_params(220, seed=small_cfg.seed)
    cut = 150
    t_cut = params["date"].iloc[cut]
    altered = params.copy()
    rng = np.random.default_rng(1)
    noise = rng.normal(0.0, 0.5, size=(220 - cut - 1, 4))
    altered.loc[cut + 1:, ["beta0", "beta1", "beta2", "beta3"]] += noise

    a = build_history(small_cfg, params)["risk_results"]
    b = build_history(small_cfg, altered)["risk_results"]
    a_upto = a[a["date"] <= t_cut].set_index(["date", "window"])
    b_upto = b[b["date"] <= t_cut].set_index(["date", "window"])
    assert len(a_upto) > 100
    pd.testing.assert_series_equal(a_upto["var_99"], b_upto["var_99"], check_exact=True)
    assert (a["scenarios_to"] <= a["date"]).all()
    # the realised next-day P&L before t is also unchanged; only the day of t looks at t+1
    before = a["date"] < t_cut
    pd.testing.assert_series_equal(a.loc[before, "pnl_next"].reset_index(drop=True),
                                   b.loc[b["date"] < t_cut, "pnl_next"].reset_index(drop=True))
    # and the altered future really changed later VaRs (the test can fail)
    later_a = a[a["date"] > t_cut].set_index(["date", "window"])["var_99"]
    later_b = b[b["date"] > t_cut].set_index(["date", "window"])["var_99"]
    assert not np.allclose(later_a, later_b)


def test_windows_start_when_enough_history(small_cfg):
    params = _synthetic_params(120, seed=small_cfg.seed)
    r = build_history(small_cfg, params)["risk_results"]
    first = r.groupby("window")["date"].min()
    dates = list(params["date"])
    for w in (20, 40, 60):
        assert dates.index(first[w]) >= w  # w daily changes need w+1 curves


def test_constant_curve_gives_carry_only_pnl(small_cfg):
    params = _synthetic_params(80, seed=small_cfg.seed)
    params[["beta0", "beta1", "beta2", "beta3"]] = [2.0, -1.0, 1.0, 1.5]
    out = build_history(small_cfg, params)
    r = out["risk_results"]
    # no curve moves: every scenario is the carry, so VaR = minus the carry; P&L is the carry itself
    r40 = r[r["window"] == 40].dropna(subset=["pnl_next"])
    assert np.allclose(r40["pnl_next"], r40["carry"], rtol=0, atol=1e-6)
    assert np.allclose(r40["var_99"], -r40["carry"], rtol=0, atol=1e-6)
    # (exceedance is not asserted: P&L and -VaR tie exactly here, and BLAS rounding of ~1e-10 EUR
    # decides a tie; real curve moves never tie)
