"""Kupiec POF and Christoffersen independence tests."""

from __future__ import annotations

import numpy as np
import pytest
from scipy import stats

from eurorisk.backtest import christoffersen, kupiec


def test_kupiec_zero_when_rate_matches():
    lr, p = kupiec(n=1000, x=10, p=0.01)
    assert lr == pytest.approx(0.0, abs=1e-12)
    assert p == pytest.approx(1.0)


@pytest.mark.parametrize("n,x", [(250, 5), (1000, 25), (5000, 30), (500, 1)])
def test_kupiec_matches_binomial_likelihood_ratio(n, x):
    """Independent check: LR = 2 [log L(x/n) - log L(p)] with scipy's binomial pmf."""
    expected = 2 * (stats.binom.logpmf(x, n, x / n) - stats.binom.logpmf(x, n, 0.01))
    lr, pval = kupiec(n=n, x=x, p=0.01)
    assert lr == pytest.approx(expected, rel=1e-10)
    assert pval == pytest.approx(stats.chi2.sf(expected, 1), rel=1e-10)


def test_kupiec_no_exceedances_is_finite():
    lr, p = kupiec(n=500, x=0, p=0.01)
    assert lr == pytest.approx(-2 * 500 * np.log(0.99))
    assert 0 < p < 1


def test_christoffersen_no_hits():
    res = christoffersen(np.zeros(500, dtype=bool))
    assert res.lr_ind == 0.0 and res.p_ind == 1.0


def test_christoffersen_isolated_hits_do_not_reject():
    hits = np.zeros(1000, dtype=bool)
    hits[::100] = True  # 10 hits, never two in a row
    res = christoffersen(hits)
    assert res.n11 == 0
    assert np.isfinite(res.lr_ind)
    assert res.p_ind > 0.05


def test_christoffersen_clustered_hits_reject():
    hits = np.zeros(1000, dtype=bool)
    hits[500:510] = True  # the same 10 hits, all on consecutive days
    res = christoffersen(hits)
    assert res.n11 == 9
    assert res.p_ind < 0.001


def test_christoffersen_transition_counts():
    hits = np.array([0, 1, 1, 0, 0, 1, 0], dtype=bool)
    res = christoffersen(hits)
    # transitions: 0>1, 1>1, 1>0, 0>0, 0>1, 1>0
    assert (res.n00, res.n01, res.n10, res.n11) == (1, 2, 2, 1)
