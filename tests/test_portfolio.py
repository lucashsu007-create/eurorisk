"""Portfolio through time (D3): monthly roll into new par instruments; daily valuations."""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pytest

from eurorisk import dates as dt
from eurorisk.config import load_config
from eurorisk.curve import Curve, SvenssonParams
from eurorisk.instruments import FixedBond
from eurorisk.portfolio import (
    cash_between,
    flow_table,
    last_target_day,
    roll_dates,
    stacked_flows,
    strike,
    value_held,
)
from eurorisk.pricing import bond_quotes, instrument_pv

CFG = load_config()
CURVE = Curve(SvenssonParams(1.6000547724, 0.8835553307, 2.4240904419, 6.6081540419,
                             0.9487324405, 14.9350621029))


def _target_days(start: date, end: date) -> list[date]:
    out, d = [], start
    while d <= end:
        if dt.is_business_day(d):
            out.append(d)
        d += timedelta(days=1)
    return out


def test_last_target_day():
    assert last_target_day(2024, 3) == date(2024, 3, 28)  # 29 Mar Good Friday, 30-31 weekend
    assert last_target_day(2026, 11) == date(2026, 11, 30)
    assert last_target_day(2020, 12) == date(2020, 12, 31)


def test_monthly_roll_dates_start_then_each_month_end():
    days = _target_days(date(2024, 1, 10), date(2024, 4, 15))
    assert roll_dates(days, "monthly") == [date(2024, 1, 10), date(2024, 1, 31), date(2024, 2, 29),
                                           date(2024, 3, 28)]


def test_missing_month_end_rolls_on_next_data_day():
    """The ECB publishes no curve on some TARGET days (e.g. 31 Dec). The roll then happens on the
    next day with data; the rule uses only the calendar and dates already seen (no look-ahead)."""
    days = [d for d in _target_days(date(2020, 12, 1), date(2021, 2, 10))
            if d not in (date(2020, 12, 24), date(2020, 12, 31))]
    assert roll_dates(days, "monthly") == [date(2020, 12, 1), date(2021, 1, 4), date(2021, 1, 29)]


def test_daily_roll_is_every_date():
    days = _target_days(date(2024, 1, 2), date(2024, 1, 12))
    assert roll_dates(days, "daily") == days


def test_strike_makes_par_instruments():
    trade = date(2026, 12, 2)
    instruments = strike(CFG, trade, CURVE)
    assert [i.position_id for i in instruments] == [p.id for p in CFG.positions]
    for i in instruments:
        if i.kind == "bond":
            assert bond_quotes(i, CURVE, trade, CFG.conventions).dirty == pytest.approx(100.0, abs=1e-10)
        else:
            assert abs(instrument_pv(i, CURVE, trade)) < 1e-8 * i.notional


def test_flow_table_values_match_full_pricer_while_held():
    trade = date(2026, 11, 30)
    for instr in strike(CFG, trade, CURVE):
        held = flow_table(instr)
        for t in (trade, trade + timedelta(days=9), trade + timedelta(days=33)):
            v = value_held([held], t, CURVE, CFG.key_tenors_y)
            assert v.pv[0] == pytest.approx(instrument_pv(instr, CURVE, t), rel=1e-10, abs=1e-6)
            assert v.kr01[0].sum() == pytest.approx(v.dv01[0], rel=1e-12)


def test_swap_flow_table_knows_its_validity_limit():
    swap = strike(CFG, date(2026, 11, 30), CURVE)[-1]
    held = flow_table(swap)
    assert held.valid_until < swap.float_periods()[1][0]
    with pytest.raises(ValueError, match="beyond"):
        value_held([held], held.valid_until + timedelta(days=1), CURVE, CFG.key_tenors_y)


def test_value_held_portfolio_shapes():
    held = [flow_table(i) for i in strike(CFG, date(2026, 11, 30), CURVE)]
    v = value_held(held, date(2026, 12, 2), CURVE, CFG.key_tenors_y)
    assert v.pv.shape == (5,) and v.kr01.shape == (5, 4)
    assert np.isfinite(v.pv).all()


def test_cash_paid_between_dates_leaves_pv_and_enters_pnl():
    """A coupon paid in (t0, t1] drops out of the PV and must come back as cash (daily roll or a
    longer holding period would hit this path)."""
    bond = FixedBond("X", 1_000_000, 0.04, date(2024, 6, 5), date(2027, 6, 5))
    held = [flow_table(bond)]
    t0, t1 = date(2025, 6, 4), date(2025, 6, 6)  # the 2025-06-05 coupon is paid in between
    assert cash_between(held, t0, t1) == pytest.approx(40_000.0)
    assert cash_between(held, date(2025, 6, 6), date(2025, 6, 9)) == 0.0
    flat = Curve(SvenssonParams(0.0, 0.0, 0.0, 0.0, 1.0, 1.0))  # zero rates: PV = sum of flows
    pv0 = value_held(held, t0, flat, CFG.key_tenors_y).pv.sum()
    pv1 = value_held(held, t1, flat, CFG.key_tenors_y).pv.sum()
    assert pv1 + cash_between(held, t0, t1) - pv0 == pytest.approx(0.0)
    tau, amt = stacked_flows(held, t1)
    assert amt.sum() == pytest.approx(pv1)
