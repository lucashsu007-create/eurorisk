"""Svensson curve: reproduce ECB-published spot rates; shifts used by the risk engine."""

from __future__ import annotations

import numpy as np
import pytest

from eurorisk import ecb
from eurorisk.curve import Curve, SvenssonParams, grid_shift, key_rate_weights, parallel_shift


def _curves_from_fixture(long):
    wide = ecb.params_wide(long)
    return {
        (r.date, r.curve_id): Curve(SvenssonParams(r.beta0, r.beta1, r.beta2, r.beta3, r.tau1, r.tau2))
        for r in wide.itertuples()
    }


def test_curve_reproduces_ecb_spot_rates(ecb_sample_long):
    """Required test: rebuilt zero rates match ECB-published spot rates (5 dates x 2 curves x 7 tenors)."""
    curves = _curves_from_fixture(ecb_sample_long)
    spot = ecb.rates_long(ecb_sample_long).query("kind == 'SR'")
    assert len(spot) == 5 * 2 * 7
    for r in spot.itertuples():
        model_pct = 100 * curves[(r.date, r.curve_id)].zero(r.tenor_y)
        assert model_pct == pytest.approx(r.rate_pct, abs=1e-6), (r.date, r.curve_id, r.tenor_y)


def test_short_end_limit_and_no_nan_at_zero():
    p = SvenssonParams(2.0, -1.0, 0.5, 0.3, 1.5, 10.0)
    c = Curve(p)
    assert c.zero(0.0) == pytest.approx((p.beta0 + p.beta1) / 100, abs=1e-15)
    assert c.zero(1e-9) == pytest.approx((p.beta0 + p.beta1) / 100, abs=1e-10)  # slope x 1e-9
    assert c.df(0.0) == 1.0


def test_long_end_tends_to_beta0():
    p = SvenssonParams(2.0, -1.0, 0.5, 0.3, 1.5, 10.0)
    assert Curve(p).zero(1e5) == pytest.approx(p.beta0 / 100, abs=1e-5)


def test_discount_factor_is_exp_minus_zt():
    c = Curve(SvenssonParams(3.0, -1.0, 1.0, 2.0, 1.0, 12.0))
    t = np.array([0.5, 1.0, 7.3, 30.0])
    np.testing.assert_allclose(c.df(t), np.exp(-c.zero(t) * t), rtol=0, atol=1e-16)


def test_parallel_shift_moves_every_zero_rate_by_one_bp():
    c = Curve(SvenssonParams(3.0, -1.0, 1.0, 2.0, 1.0, 12.0))
    t = np.linspace(0.1, 30, 50)
    np.testing.assert_allclose(c.shifted(parallel_shift(1.0)).zero(t) - c.zero(t), 1e-4, atol=1e-15)


def test_key_rate_weights_are_triangles_that_sum_to_one():
    keys = (2.0, 5.0, 10.0, 30.0)
    t = np.linspace(0.0, 40.0, 401)
    w = key_rate_weights(t, keys)
    assert w.shape == (401, 4)
    np.testing.assert_allclose(w.sum(axis=1), 1.0, atol=1e-15)
    for k, key in enumerate(keys):
        assert key_rate_weights(np.array([key]), keys)[0, k] == 1.0
    # flat outside the end keys, linear in between
    assert key_rate_weights(np.array([0.5]), keys)[0].tolist() == [1.0, 0.0, 0.0, 0.0]
    assert key_rate_weights(np.array([35.0]), keys)[0].tolist() == [0.0, 0.0, 0.0, 1.0]
    np.testing.assert_allclose(key_rate_weights(np.array([7.5]), keys)[0], [0.0, 0.5, 0.5, 0.0])


def test_grid_shift_interpolates_linearly_and_extrapolates_flat():
    grid = np.array([1.0, 2.0, 10.0])
    dz = np.array([0.001, 0.002, -0.001])
    f = grid_shift(grid, dz)
    np.testing.assert_allclose(f(np.array([0.5, 1.5, 6.0, 20.0])), [0.001, 0.0015, 0.0005, -0.001])
