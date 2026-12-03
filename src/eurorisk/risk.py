"""Interest-rate risk: DV01 and key-rate DV01 (D8).

Under the single-curve model every instrument is equivalent to a set of fixed cash flows:
a bond is its coupons and redemption; a swap's float leg (first coupon fixed on the trade date)
telescopes to "+N plus the fixed first coupon at the end of period 1, -N at maturity".
So PV = sum_j a_j exp(-z(t_j) t_j) for fixed (a_j, t_j), exactly, on any curve.

That gives closed forms for a parallel shift of the zero curve:
    DV01  = -dPV/dz x 1bp = 1e-4 x sum_j a_j t_j DF_j           (> 0 for a long bond)
    KR01k = 1e-4 x sum_j a_j t_j DF_j w_k(t_j)                    (triangular weights, sum_k w_k = 1)
The bump versions reprice through the full pricer (forwards recomputed) to check the closed forms.
"""

from __future__ import annotations

from datetime import date

import numpy as np

from eurorisk import dates
from eurorisk.curve import Curve, key_rate_shift, key_rate_weights, parallel_shift
from eurorisk.instruments import CashFlows, FixedBond, Instrument
from eurorisk.pricing import instrument_pv

BP = 1e-4


def equivalent_cashflows(instr: Instrument, val_date: date) -> CashFlows:
    """Fixed cash flows (pay date, signed amount) whose PV equals the instrument PV on any curve."""
    if isinstance(instr, FixedBond):
        flows = instr.cashflows()
    else:
        periods = instr.float_periods()
        e0, e_last = periods[0][1], periods[-1][1]
        first = instr.notional * dates.year_fraction(*periods[0], instr.float_basis) * instr.first_fixing
        if len(periods) == 1:
            float_equiv = [(e0, first)]
        else:
            if val_date >= dates.add_business_days(periods[1][0], -2):
                msg = f"{instr.instrument_id}: second float period already fixed; no fixing history"
                raise ValueError(msg)
            float_equiv = [(e0, first + instr.notional), (e_last, -instr.notional)]
        flows = [(d, instr.sign * a) for d, a in instr.fixed_cashflows()]
        flows += [(d, -instr.sign * a) for d, a in float_equiv]
    return [(d, a) for d, a in flows if d > val_date]


def flow_arrays(flows: CashFlows, val_date: date) -> tuple[np.ndarray, np.ndarray]:
    t = np.array([dates.curve_time(val_date, d) for d, _ in flows], dtype=float)
    a = np.array([amt for _, amt in flows], dtype=float)
    return t, a


def pv_from_flows(flows: CashFlows, curve: Curve, val_date: date) -> float:
    t, a = flow_arrays(flows, val_date)
    return float(a @ curve.df(t)) if len(t) else 0.0


def dv01_analytic(flows: CashFlows, curve: Curve, val_date: date) -> float:
    t, a = flow_arrays(flows, val_date)
    return float(BP * np.sum(a * t * curve.df(t))) if len(t) else 0.0


def kr01_analytic(flows: CashFlows, curve: Curve, val_date: date, keys: tuple[float, ...]) -> np.ndarray:
    t, a = flow_arrays(flows, val_date)
    if not len(t):
        return np.zeros(len(keys))
    return BP * (a * t * curve.df(t)) @ key_rate_weights(t, keys)


def dv01_bump(instr: Instrument, curve: Curve, val_date: date, bp: float = 1.0) -> float:
    """Central difference of the full pricer, scaled to a 1 bp move: (PV(-bp) - PV(+bp)) / (2 bp)."""
    down = instrument_pv(instr, curve.shifted(parallel_shift(-bp)), val_date)
    up = instrument_pv(instr, curve.shifted(parallel_shift(bp)), val_date)
    return (down - up) / (2.0 * bp)


def kr01_bump(instr: Instrument, curve: Curve, val_date: date, keys: tuple[float, ...],
              bp: float = 1.0) -> np.ndarray:
    out = []
    for k in range(len(keys)):
        down = instrument_pv(instr, curve.shifted(key_rate_shift(-bp, k, keys)), val_date)
        up = instrument_pv(instr, curve.shifted(key_rate_shift(bp, k, keys)), val_date)
        out.append((down - up) / (2.0 * bp))
    return np.array(out)
