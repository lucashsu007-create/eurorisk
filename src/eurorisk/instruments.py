"""Instruments: fixed-coupon government bond and plain-vanilla EUR interest-rate swap.

Conventions (D2): bonds pay annual coupons, ACT/ACT ICMA on unadjusted dates, payment on the
following TARGET business day, T+2 settlement. Swaps start T+2 (spot); fixed leg annual 30/360,
float leg semi-annual ACT/360 (6M EURIBOR), period dates modified following, payment at period end.

Single-curve assumption: the float leg's forward rates come from the same curve that discounts.
New instruments are struck at par on the trade date (D3).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from eurorisk import dates
from eurorisk.config import Conventions
from eurorisk.curve import Curve

CashFlows = list[tuple[date, float]]


@dataclass(frozen=True)
class FixedBond:
    instrument_id: str
    notional: float
    coupon: float  # decimal, per year
    issue_date: date  # accrual start = settlement date of the new issue
    maturity_date: date  # unadjusted
    freq: int = 1
    pay_rule: str = "following"
    position_id: str = ""
    kind: str = field(default="bond", init=False)

    def periods(self) -> list[tuple[date, date, date]]:
        """Unadjusted (accrual start, accrual end, reference period start) per coupon period."""
        sched = dates.schedule(self.issue_date, self.maturity_date, self.freq)
        step = 12 // self.freq
        return [(s, e, dates.add_months(e, -step)) for s, e in zip(sched[:-1], sched[1:], strict=True)]

    def cashflows(self) -> CashFlows:
        out = []
        periods = self.periods()
        for i, (s, e, ref) in enumerate(periods):
            amount = self.notional * self.coupon * dates.act_act_icma(s, e, ref, e, self.freq)
            if i == len(periods) - 1:
                amount += self.notional
            out.append((dates.adjust(e, self.pay_rule), amount))
        return out

    def accrued(self, settle: date) -> float:
        """Accrued interest (currency amount) at a settlement date."""
        for s, e, ref in self.periods():
            if s <= settle < e:
                return self.notional * self.coupon * dates.act_act_icma(s, settle, ref, e, self.freq)
        return 0.0


@dataclass(frozen=True)
class IRSwap:
    instrument_id: str
    notional: float
    fixed_rate: float  # decimal
    trade_date: date
    start_date: date  # spot start, T+2
    maturity_date: date  # unadjusted
    direction: str  # "pay_fixed" | "receive_fixed"
    first_fixing: float  # 6M rate for the first float period, set on the trade date
    fixed_freq: int = 1
    float_freq: int = 2
    fixed_basis: str = "30/360"
    float_basis: str = "ACT/360"
    roll_rule: str = "modified_following"
    position_id: str = ""
    kind: str = field(default="swap", init=False)

    @property
    def sign(self) -> int:
        """+1 if the swap receives fixed, -1 if it pays fixed."""
        return 1 if self.direction == "receive_fixed" else -1

    def _adjusted_periods(self, freq: int) -> list[tuple[date, date]]:
        raw = dates.schedule(self.start_date, self.maturity_date, freq)
        sched = [dates.adjust(d, self.roll_rule) for d in raw]
        return list(zip(sched[:-1], sched[1:], strict=True))

    def fixed_periods(self) -> list[tuple[date, date]]:
        return self._adjusted_periods(self.fixed_freq)

    def float_periods(self) -> list[tuple[date, date]]:
        return self._adjusted_periods(self.float_freq)

    def fixed_cashflows(self) -> CashFlows:
        """Fixed-leg amounts as received by a fixed receiver (positive)."""
        return [(e, self.notional * self.fixed_rate * dates.year_fraction(s, e, self.fixed_basis))
                for s, e in self.fixed_periods()]


Instrument = FixedBond | IRSwap


# --------------------------------------------------------------------------- new par instruments (D3)


def new_bond(position_id: str, tenor_y: int, notional: float, trade_date: date, curve: Curve,
             conv: Conventions) -> FixedBond:
    """A new bond issued at par: settlement T+2, maturity tenor years after settlement."""
    from eurorisk.pricing import bond_par_coupon

    settle = dates.add_business_days(trade_date, conv.settlement_days)
    maturity = dates.add_months(settle, 12 * tenor_y)
    proto = FixedBond(f"{position_id}_{trade_date:%Y%m%d}", notional, 0.0, settle, maturity,
                      conv.bond_coupon_freq, conv.bond_pay_rule, position_id)
    coupon = bond_par_coupon(proto, curve, trade_date, conv)
    return FixedBond(proto.instrument_id, notional, coupon, settle, maturity, conv.bond_coupon_freq,
                     conv.bond_pay_rule, position_id)


def new_swap(position_id: str, tenor_y: int, notional: float, direction: str, trade_date: date,
             curve: Curve, conv: Conventions) -> IRSwap:
    """A new spot-starting swap at its par rate; the first float period fixes on the trade date."""
    from eurorisk.pricing import forward_rate, par_swap_rate

    start = dates.add_business_days(trade_date, conv.settlement_days)
    maturity = dates.add_months(start, 12 * tenor_y)
    proto = IRSwap(f"{position_id}_{trade_date:%Y%m%d}", notional, 0.0, trade_date, start, maturity,
                   direction, 0.0, conv.swap_fixed_freq, conv.swap_float_freq, conv.swap_fixed_day_count,
                   conv.swap_float_day_count, conv.business_day_rule, position_id)
    s1, e1 = proto.float_periods()[0]
    fixing = forward_rate(curve, trade_date, s1, e1, proto.float_basis)
    rate = par_swap_rate(proto, curve, trade_date)
    return IRSwap(proto.instrument_id, notional, rate, trade_date, start, maturity, direction, fixing,
                  proto.fixed_freq, proto.float_freq, proto.fixed_basis, proto.float_basis,
                  proto.roll_rule, position_id)
