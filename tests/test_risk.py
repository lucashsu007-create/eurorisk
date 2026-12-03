"""Risk: analytic DV01 and key-rate DV01 against finite-difference bumps of the full pricer."""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pytest

from eurorisk.config import load_config
from eurorisk.curve import Curve, SvenssonParams, grid_shift, parallel_shift
from eurorisk.instruments import new_bond, new_swap
from eurorisk.pricing import instrument_pv
from eurorisk.risk import (
    dv01_analytic,
    dv01_bump,
    equivalent_cashflows,
    kr01_analytic,
    kr01_bump,
    pv_from_flows,
)

CFG = load_config()
CONV = CFG.conventions
KEYS = CFG.key_tenors_y
CURVE = Curve(SvenssonParams(1.6000547724, 0.8835553307, 2.4240904419, 6.6081540419,
                             0.9487324405, 14.9350621029))
TRADE = date(2026, 12, 2)


def _instruments():
    out = [new_bond(f"B{t}", t, 10_000_000, TRADE, CURVE, CONV) for t in (2, 5, 10, 30)]
    out += [new_swap("S10", 10, 15_000_000, d, TRADE, CURVE, CONV) for d in ("pay_fixed", "receive_fixed")]
    return out


VAL_DATES = [TRADE, TRADE + timedelta(days=20)]  # at inception and aged within the monthly roll


@pytest.mark.parametrize("val_date", VAL_DATES)
@pytest.mark.parametrize("instr", _instruments(), ids=lambda i: i.instrument_id + getattr(i, "direction", ""))
def test_analytic_dv01_matches_finite_difference(instr, val_date):
    """Required test: analytic DV01 = central-difference bump of the full pricer (+-1 bp), rel tol 1e-4."""
    analytic = dv01_analytic(equivalent_cashflows(instr, val_date), CURVE, val_date)
    bumped = dv01_bump(instr, CURVE, val_date, bp=1.0)
    assert analytic == pytest.approx(bumped, rel=1e-4)


@pytest.mark.parametrize("instr", _instruments(), ids=lambda i: i.instrument_id + getattr(i, "direction", ""))
def test_equivalent_cash_flows_reprice_exactly_on_any_curve(instr):
    """The cash-flow map is exact under the single-curve model, so it is a full revaluation (D6)."""
    val = VAL_DATES[1]
    flows = equivalent_cashflows(instr, val)
    shocked = CURVE.shifted(grid_shift(np.array([1.0, 5.0, 30.0]), np.array([0.004, -0.002, 0.003])))
    for curve in (CURVE, shocked):
        assert pv_from_flows(flows, curve, val) == pytest.approx(instrument_pv(instr, curve, val),
                                                                 rel=1e-10, abs=1e-6)


@pytest.mark.parametrize("instr", _instruments(), ids=lambda i: i.instrument_id + getattr(i, "direction", ""))
def test_key_rate_dv01s_sum_to_dv01(instr):
    flows = equivalent_cashflows(instr, TRADE)
    kr = kr01_analytic(flows, CURVE, TRADE, KEYS)
    assert kr.sum() == pytest.approx(dv01_analytic(flows, CURVE, TRADE), rel=1e-12)


@pytest.mark.parametrize("instr", _instruments(), ids=lambda i: i.instrument_id + getattr(i, "direction", ""))
def test_key_rate_dv01_matches_bumps(instr):
    flows = equivalent_cashflows(instr, TRADE)
    np.testing.assert_allclose(kr01_analytic(flows, CURVE, TRADE, KEYS),
                               kr01_bump(instr, CURVE, TRADE, KEYS, bp=1.0), rtol=1e-4, atol=1e-6)


def test_signs_and_concentration():
    b2, b5, b10, b30, pay, rec = _instruments()
    for b in (b2, b5, b10, b30):
        assert dv01_analytic(equivalent_cashflows(b, TRADE), CURVE, TRADE) > 0
    assert dv01_analytic(equivalent_cashflows(pay, TRADE), CURVE, TRADE) < 0
    kr10 = kr01_analytic(equivalent_cashflows(b10, TRADE), CURVE, TRADE, KEYS)
    assert kr10[2] / kr10.sum() > 0.8  # a 10y bond's risk sits mostly at the 10y key
    kr2 = kr01_analytic(equivalent_cashflows(b2, TRADE), CURVE, TRADE, KEYS)
    assert kr2[0] / kr2.sum() > 0.95


def test_dv01_bump_is_symmetric_in_bp_size():
    bond = _instruments()[2]
    small = dv01_bump(bond, CURVE, TRADE, bp=0.5)
    assert small == pytest.approx(dv01_bump(bond, CURVE, TRADE, bp=1.0), rel=1e-6)
    assert parallel_shift(1.0)(np.array([1.0]))[0] == 1e-4
