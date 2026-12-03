"""Historical VaR: quantile rule, scenario construction, and the required no-look-ahead test."""

from __future__ import annotations

import dataclasses

import numpy as np
import pandas as pd
import pytest

from eurorisk.build import build_history
from eurorisk.config import load_config
from eurorisk.var import interp_matrix, var_from_pnl

from .conftest import synthetic_params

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


@pytest.fixture(scope="module")
def small_cfg():
    return dataclasses.replace(CFG, window=40, sensitivity_windows=(20, 60))


def test_var_uses_no_data_after_its_date(small_cfg):
    """Required test: VaR(t) depends only on curves up to t. Overwrite every curve after t with
    different values; VaR on and before t must not change, and each VaR's scenarios end by t."""
    params = synthetic_params(220, seed=small_cfg.seed)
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
    # the oldest scenario ends w-1 data days before t, the newest on t itself
    dates = list(params["date"])
    for row in a.itertuples():
        assert dates.index(row.scenarios_from) == dates.index(row.date) - row.window + 1
    # the realised next-day P&L before t is also unchanged; only the day of t looks at t+1
    before = a["date"] < t_cut
    pd.testing.assert_series_equal(a.loc[before, "pnl_next"].reset_index(drop=True),
                                   b.loc[b["date"] < t_cut, "pnl_next"].reset_index(drop=True))
    # and the altered future really changed later VaRs (the test can fail)
    later_a = a[a["date"] > t_cut].set_index(["date", "window"])["var_99"]
    later_b = b[b["date"] > t_cut].set_index(["date", "window"])["var_99"]
    assert not np.allclose(later_a, later_b)


def test_windows_start_when_enough_history(small_cfg):
    params = synthetic_params(120, seed=small_cfg.seed)
    r = build_history(small_cfg, params)["risk_results"]
    first = r.groupby("window")["date"].min()
    dates = list(params["date"])
    for w in (20, 40, 60):
        assert dates.index(first[w]) == w  # w daily changes need w+1 curves: no earlier, no later


def test_constant_curve_gives_carry_only_pnl(small_cfg):
    params = synthetic_params(80, seed=small_cfg.seed)
    params[["beta0", "beta1", "beta2", "beta3"]] = [2.0, -1.0, 1.0, 1.5]
    out = build_history(small_cfg, params)
    r = out["risk_results"]
    # no curve moves: every scenario is the carry, so VaR = minus the carry; P&L is the carry itself
    r40 = r[r["window"] == 40].dropna(subset=["pnl_next"])
    assert np.allclose(r40["pnl_next"], r40["carry"], rtol=0, atol=1e-6)
    assert np.allclose(r40["var_99"], -r40["carry"], rtol=0, atol=1e-6)
    # (exceedance is not asserted: P&L and -VaR tie exactly here, and BLAS rounding of ~1e-10 EUR
    # decides a tie; real curve moves never tie)


def test_parallel_rise_of_one_bp_loses_about_dv01(small_cfg):
    """Sign and size of the realised P&L: if every zero rate rises 1 bp overnight, the book loses
    about its DV01 (plus the day's carry). beta0 shifts all maturities equally."""
    params = synthetic_params(80, seed=small_cfg.seed)
    params[["beta0", "beta1", "beta2", "beta3"]] = [2.0, -1.0, 1.0, 1.5]
    jump = 60
    params.loc[jump:, "beta0"] += 0.01  # +1 bp from day 60 on
    r = build_history(small_cfg, params)["risk_results"]
    r = r[r["window"] == 40].set_index("date")
    t = params["date"].iloc[jump - 1]
    expected = r.loc[t, "carry"] - r.loc[t, "dv01"]
    assert r.loc[t, "pnl_next"] == pytest.approx(expected, rel=2e-3)
    assert r.loc[t, "pnl_next"] < 0
