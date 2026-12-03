"""Pricing off one curve (single-curve: discount and forward off the same ECB government curve).

Value convention: the PV on a valuation date t is the discounted value of every cash flow paid
after t, discounted to t (curve time ACT/365F from t). Bond quotes (dirty, accrued, clean, per 100)
are for the settlement date t+2, as the market quotes them.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import numpy as np

from eurorisk import dates
from eurorisk.config import Conventions
from eurorisk.curve import Curve
from eurorisk.instruments import CashFlows, FixedBond, Instrument, IRSwap


def _df(curve: Curve, val_date: date, d: date) -> float:
    return float(curve.df(dates.curve_time(val_date, d)))


def pv_flows(flows: CashFlows, curve: Curve, val_date: date) -> float:
    live = [(d, a) for d, a in flows if d > val_date]
    if not live:
        return 0.0
    t = np.array([dates.curve_time(val_date, d) for d, _ in live])
    amounts = np.array([a for _, a in live])
    return float(amounts @ curve.df(t))


# --------------------------------------------------------------------------- bonds


@dataclass(frozen=True)
class BondQuote:
    settle: date
    dirty: float  # per 100 nominal
    accrued: float
    clean: float


def bond_pv(bond: FixedBond, curve: Curve, val_date: date) -> float:
    return pv_flows(bond.cashflows(), curve, val_date)


def bond_quotes(bond: FixedBond, curve: Curve, val_date: date, conv: Conventions) -> BondQuote:
    settle = dates.add_business_days(val_date, conv.settlement_days)
    flows = [(d, a) for d, a in bond.cashflows() if d > settle]
    pv_at_settle = pv_flows(flows, curve, val_date) / _df(curve, val_date, settle)
    dirty = 100.0 * pv_at_settle / bond.notional
    accrued = 100.0 * bond.accrued(settle) / bond.notional
    return BondQuote(settle, dirty, accrued, dirty - accrued)


def bond_par_coupon(bond: FixedBond, curve: Curve, val_date: date, conv: Conventions) -> float:
    """Coupon that makes the dirty price at settlement equal to 100.

    100 = sum_i 100 c a_i DF_S(pay_i) + 100 DF_S(pay_n)  =>  c = (1 - DF_S(pay_n)) / sum_i a_i DF_S(pay_i),
    with a_i the ACT/ACT ICMA period fractions and DF_S discount factors from settlement S.
    """
    settle = dates.add_business_days(val_date, conv.settlement_days)
    df_s = _df(curve, val_date, settle)
    annuity, last_df = 0.0, 0.0
    for s, e, ref in bond.periods():
        pay = dates.adjust(e, bond.pay_rule)
        df = _df(curve, val_date, pay) / df_s
        annuity += dates.act_act_icma(s, e, ref, e, bond.freq) * df
        last_df = df
    return (1.0 - last_df) / annuity


# --------------------------------------------------------------------------- swaps


def forward_rate(curve: Curve, val_date: date, start: date, end: date, basis: str) -> float:
    """Simple forward rate for [start, end] implied by the curve (single curve)."""
    tau = dates.year_fraction(start, end, basis)
    return (_df(curve, val_date, start) / _df(curve, val_date, end) - 1.0) / tau


def float_cashflows(swap: IRSwap, curve: Curve, val_date: date) -> CashFlows:
    """Float-leg amounts (receiver of float, positive). Period 1 uses the fixing set on the trade date;
    later periods use forwards from ``curve``. Valuation past the second fixing needs a fixing history,
    which the monthly or daily roll never reaches."""
    out = []
    for j, (s, e) in enumerate(swap.float_periods()):
        tau = dates.year_fraction(s, e, swap.float_basis)
        if j == 0:
            rate = swap.first_fixing
        else:
            if val_date >= dates.add_business_days(s, -2):
                msg = f"{swap.instrument_id}: period {j} fixed before {val_date}; no fixing history"
                raise ValueError(msg)
            rate = forward_rate(curve, val_date, s, e, swap.float_basis)
        out.append((e, swap.notional * tau * rate))
    return out


def swap_legs_pv(swap: IRSwap, curve: Curve, val_date: date) -> tuple[float, float]:
    """(fixed-leg PV, float-leg PV), both from the receiver's side (positive)."""
    return (pv_flows(swap.fixed_cashflows(), curve, val_date),
            pv_flows(float_cashflows(swap, curve, val_date), curve, val_date))


def swap_pv(swap: IRSwap, curve: Curve, val_date: date) -> float:
    fixed, flt = swap_legs_pv(swap, curve, val_date)
    return swap.sign * (fixed - flt)


def fixed_annuity(swap: IRSwap, curve: Curve, val_date: date) -> float:
    return sum(dates.year_fraction(s, e, swap.fixed_basis) * _df(curve, val_date, e)
               for s, e in swap.fixed_periods() if e > val_date)


def par_swap_rate(swap: IRSwap, curve: Curve, val_date: date) -> float:
    """Single curve: the float leg of a new swap is worth N (DF(start) - DF(end)), so
    K = (DF(start) - DF(end)) / sum_i a_i DF(pay_i)."""
    start = swap.float_periods()[0][0]
    end = swap.float_periods()[-1][1]
    return (_df(curve, val_date, start) - _df(curve, val_date, end)) / fixed_annuity(swap, curve, val_date)


# --------------------------------------------------------------------------- dispatch


def instrument_pv(instr: Instrument, curve: Curve, val_date: date) -> float:
    if isinstance(instr, FixedBond):
        return bond_pv(instr, curve, val_date)
    return swap_pv(instr, curve, val_date)
