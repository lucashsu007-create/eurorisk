"""Portfolio through time (D3): on the last TARGET day of each month, replace every position with a new
par instrument at the same tenor. Instruments age inside the month.

Each held instrument is stored as its equivalent fixed cash flows (see risk.equivalent_cashflows), as
arrays of pay-date ordinals and amounts. Valuation on any date inside the holding period is then a dot
product with discount factors, which keeps 20 years of daily revaluation fast.
"""

from __future__ import annotations

import calendar
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

import numpy as np

from eurorisk import dates as dt
from eurorisk.config import Config
from eurorisk.curve import Curve, key_rate_weights
from eurorisk.instruments import FixedBond, Instrument, IRSwap, new_bond, new_swap
from eurorisk.risk import equivalent_cashflows

BP = 1e-4


def last_target_day(year: int, month: int) -> date:
    d = date(year, month, calendar.monthrange(year, month)[1])
    while not dt.is_business_day(d):
        d = date.fromordinal(d.toordinal() - 1)
    return d


def _next_due(t: date) -> date:
    """Next month-end roll date after a roll on t."""
    this_month = last_target_day(t.year, t.month)
    if t < this_month:
        return this_month
    y, m = (t.year + 1, 1) if t.month == 12 else (t.year, t.month + 1)
    return last_target_day(y, m)


def roll_dates(data_dates: Sequence[date], roll: str) -> list[date]:
    """Dates on which the portfolio is (re)struck.

    monthly: the first data date, then the last TARGET day of each month; if the ECB has no curve on
    that day, the next data date. Uses only the calendar and dates already seen, so no look-ahead.
    """
    if roll == "daily":
        return list(data_dates)
    out: list[date] = []
    due: date | None = None
    for t in data_dates:
        if due is None or t >= due:
            out.append(t)
            due = _next_due(t)
    return out


def strike(cfg: Config, trade_date: date, curve: Curve) -> list[Instrument]:
    out: list[Instrument] = []
    for p in cfg.positions:
        if p.kind == "bond":
            out.append(new_bond(p.id, p.tenor_y, p.notional, trade_date, curve, cfg.conventions))
        else:
            out.append(new_swap(p.id, p.tenor_y, p.notional, p.direction, trade_date, curve, cfg.conventions))
    return out


@dataclass(frozen=True)
class Held:
    instrument: Instrument
    pay_ord: np.ndarray  # int, proleptic Gregorian ordinals
    amount: np.ndarray  # signed currency amounts
    valid_until: date  # last valuation date for which the fixed flows are exact


def flow_table(instr: Instrument) -> Held:
    trade = instr.trade_date if isinstance(instr, IRSwap) else _bond_trade_date(instr)
    flows = equivalent_cashflows(instr, trade)
    if isinstance(instr, IRSwap) and len(instr.float_periods()) > 1:
        second_fixing = dt.add_business_days(instr.float_periods()[1][0], -2)
        valid_until = date.fromordinal(second_fixing.toordinal() - 1)
    else:
        valid_until = date.max
    return Held(
        instrument=instr,
        pay_ord=np.array([d.toordinal() for d, _ in flows], dtype=np.int64),
        amount=np.array([a for _, a in flows], dtype=float),
        valid_until=valid_until,
    )


def _bond_trade_date(bond: FixedBond) -> date:
    # every cash flow of a new bond is paid after its issue (settlement) date
    return bond.issue_date


@dataclass(frozen=True)
class Valuation:
    pv: np.ndarray  # (n,)
    dv01: np.ndarray  # (n,)
    kr01: np.ndarray  # (n, K)


def _check(held: Held, t: date) -> None:
    if t > held.valid_until:
        raise ValueError(f"{held.instrument.instrument_id}: valuation on {t} is beyond {held.valid_until}")


def value_held(held: Sequence[Held], t: date, curve: Curve, keys: tuple[float, ...]) -> Valuation:
    """PV, DV01 and key-rate DV01 of each held instrument on date t (flows paid after t)."""
    t_ord = t.toordinal()
    pv, dv01, kr = [], [], []
    for h in held:
        _check(h, t)
        live = h.pay_ord > t_ord
        tau = (h.pay_ord[live] - t_ord) / 365.0
        a = h.amount[live]
        if not len(tau):
            pv.append(0.0)
            dv01.append(0.0)
            kr.append(np.zeros(len(keys)))
            continue
        df = np.asarray(curve.df(tau))
        w = a * tau * df
        pv.append(float(a @ df))
        dv01.append(BP * float(w.sum()))
        kr.append(BP * (w @ key_rate_weights(tau, keys)))
    return Valuation(np.array(pv), np.array(dv01), np.array(kr).reshape(len(held), len(keys)))


def cash_between(held: Sequence[Held], t0: date, t1: date) -> float:
    """Cash paid by the held instruments in (t0, t1]: it leaves the PV and enters the P&L."""
    a0, a1 = t0.toordinal(), t1.toordinal()
    return float(sum(h.amount[(h.pay_ord > a0) & (h.pay_ord <= a1)].sum() for h in held))


def stacked_flows(held: Sequence[Held], t: date) -> tuple[np.ndarray, np.ndarray]:
    """All held flows paid after t, as (time from t in years, amount)."""
    t_ord = t.toordinal()
    for h in held:
        _check(h, t)
    pay = np.concatenate([h.pay_ord for h in held])
    amt = np.concatenate([h.amount for h in held])
    live = pay > t_ord
    return (pay[live] - t_ord) / 365.0, amt[live]
