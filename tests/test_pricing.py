"""Bond and swap pricing (single curve, D2 conventions)."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from eurorisk import dates
from eurorisk.config import load_config
from eurorisk.curve import Curve, SvenssonParams, parallel_shift
from eurorisk.instruments import FixedBond, new_bond, new_swap
from eurorisk.pricing import (
    bond_pv,
    bond_quotes,
    fixed_annuity,
    forward_rate,
    swap_legs_pv,
    swap_pv,
)

CONV = load_config().conventions
# 2026-12-02 AAA parameters (ECB) and the trade date after it
CURVE = Curve(SvenssonParams(1.6000547724, 0.8835553307, 2.4240904419, 6.6081540419,
                             0.9487324405, 14.9350621029))
TRADE = date(2026, 12, 2)


def _fixture_curves(long):
    from eurorisk import ecb

    w = ecb.params_wide(long)
    return [(date.fromisoformat(r.date), Curve(SvenssonParams.from_row(r))) for r in w.itertuples()]


# --------------------------------------------------------------------------- bonds


@pytest.mark.parametrize("tenor", [2, 5, 10, 30])
def test_bond_at_par_yield_prices_at_100(tenor):
    """Required test: a bond whose coupon equals its par yield prices at 100 (dirty, at settlement)."""
    bond = new_bond("B", tenor, 10_000_000, TRADE, CURVE, CONV)
    q = bond_quotes(bond, CURVE, TRADE, CONV)
    assert q.dirty == pytest.approx(100.0, abs=1e-10)
    assert q.accrued == 0.0
    assert q.clean == pytest.approx(100.0, abs=1e-10)


def test_bond_par_holds_on_all_fixture_dates_and_curves(ecb_sample_long):
    for trade, curve in _fixture_curves(ecb_sample_long):
        for tenor in (2, 5, 10, 30):
            bond = new_bond("B", tenor, 1.0, trade, curve, CONV)
            assert bond_quotes(bond, curve, trade, CONV).dirty == pytest.approx(100.0, abs=1e-10)


def test_bond_dates_follow_market_conventions():
    bond = new_bond("B", 5, 1.0, TRADE, CURVE, CONV)
    assert bond.issue_date == dates.add_business_days(TRADE, 2) == date(2026, 12, 4)
    assert bond.maturity_date == date(2031, 12, 4)
    pays = [p for p, _ in bond.cashflows()]
    assert all(dates.is_business_day(p) for p in pays)
    assert len(pays) == 5


def test_bond_coupons_and_redemption():
    bond = FixedBond("X", 1_000_000, 0.03, date(2024, 6, 5), date(2027, 6, 5))
    flows = bond.cashflows()
    assert [round(a, 6) for _, a in flows] == [30_000.0, 30_000.0, 1_030_000.0]
    assert flows[0][0] == date(2025, 6, 5)


def test_accrued_interest_act_act_icma():
    bond = FixedBond("X", 100.0, 0.04, date(2024, 6, 5), date(2029, 6, 5))
    # settlement 2024-09-05: 92 days of a 365-day period
    assert bond.accrued(date(2024, 9, 5)) == pytest.approx(4.0 * 92 / 365)
    assert bond.accrued(date(2025, 6, 5)) == 0.0  # on a coupon date


def test_bond_value_falls_when_rates_rise():
    bond = new_bond("B", 10, 1_000_000, TRADE, CURVE, CONV)
    up = CURVE.shifted(parallel_shift(10.0))
    assert bond_pv(bond, up, TRADE) < bond_pv(bond, CURVE, TRADE)


def test_bond_pv_excludes_paid_cash_flows():
    bond = FixedBond("X", 100.0, 0.05, date(2024, 6, 5), date(2026, 6, 5))
    flat = Curve(SvenssonParams(0.0, 0.0, 0.0, 0.0, 1.0, 1.0))  # zero rates: PV = sum of future flows
    assert bond_pv(bond, flat, date(2024, 6, 10)) == pytest.approx(110.0)
    assert bond_pv(bond, flat, date(2025, 6, 6)) == pytest.approx(105.0)


# --------------------------------------------------------------------------- swaps

@pytest.mark.parametrize("direction", ["pay_fixed", "receive_fixed"])
def test_swap_at_par_rate_is_worth_zero_at_inception(direction):
    """Required test: a swap struck at its par rate is worth 0 at inception."""
    swap = new_swap("S", 10, 15_000_000, direction, TRADE, CURVE, CONV)
    assert abs(swap_pv(swap, CURVE, TRADE)) < 1e-8 * swap.notional


def test_swap_par_holds_on_all_fixture_dates_and_curves(ecb_sample_long):
    for trade, curve in _fixture_curves(ecb_sample_long):
        swap = new_swap("S", 10, 1.0, "pay_fixed", trade, curve, CONV)
        assert abs(swap_pv(swap, curve, trade)) < 1e-12


def test_swap_dates_and_conventions():
    swap = new_swap("S", 10, 1.0, "pay_fixed", TRADE, CURVE, CONV)
    assert swap.start_date == date(2026, 12, 4)
    assert swap.maturity_date == date(2036, 12, 4)
    assert len(swap.fixed_periods()) == 10 and len(swap.float_periods()) == 20
    for s, e in swap.fixed_periods() + swap.float_periods():
        assert dates.is_business_day(s) and dates.is_business_day(e)
    assert swap.fixed_basis == "30/360" and swap.float_basis == "ACT/360"


def test_float_leg_telescopes_to_df_start_minus_df_end():
    """Single curve: the forward-based float leg equals N (DF(start) - DF(end)) at inception."""
    swap = new_swap("S", 10, 1.0, "pay_fixed", TRADE, CURVE, CONV)
    _, flt = swap_legs_pv(swap, CURVE, TRADE)
    start, end = swap.float_periods()[0][0], swap.float_periods()[-1][1]
    expected = CURVE.df(dates.curve_time(TRADE, start)) - CURVE.df(dates.curve_time(TRADE, end))
    assert flt == pytest.approx(expected, rel=1e-12)


def test_first_fixing_is_the_forward_on_the_trade_date():
    swap = new_swap("S", 10, 1.0, "pay_fixed", TRADE, CURVE, CONV)
    s, e = swap.float_periods()[0]
    assert swap.first_fixing == pytest.approx(forward_rate(CURVE, TRADE, s, e, "ACT/360"), rel=1e-14)


def test_par_rate_close_to_ecb_10y_level():
    swap = new_swap("S", 10, 1.0, "pay_fixed", TRADE, CURVE, CONV)
    # ECB 10y AAA spot 3.348 % (cont.); an annual 30/360 par rate sits a few bp below/around it
    assert 0.030 < swap.fixed_rate < 0.036


def test_payer_swap_gains_when_rates_rise():
    swap = new_swap("S", 10, 15_000_000, "pay_fixed", TRADE, CURVE, CONV)
    assert swap_pv(swap, CURVE.shifted(parallel_shift(10.0)), TRADE) > 0


def test_aged_swap_values_and_refuses_unknown_fixings():
    swap = new_swap("S", 10, 1.0, "pay_fixed", TRADE, CURVE, CONV)
    later = TRADE + timedelta(days=31)
    assert abs(swap_pv(swap, CURVE, later)) < 1e-2  # small carry/roll-down, no error
    assert fixed_annuity(swap, CURVE, later) > 0
    with pytest.raises(ValueError, match="no fixing history"):
        swap_pv(swap, CURVE, TRADE + timedelta(days=200))
