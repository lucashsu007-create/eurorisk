"""Dates: TARGET calendar, business-day rolls, coupon schedules, day counts (D2).

TARGET closing days (since 2002): 1 January, Good Friday, Easter Monday, 1 May, 25 and 26 December,
plus Saturdays and Sundays. Schedules are generated backward from maturity on the day of month of the
maturity date (no end-of-month rule; dates past a month end are clipped to it).
"""

from __future__ import annotations

import calendar
from datetime import date, timedelta
from functools import cache


def easter_sunday(year: int) -> date:
    """Gregorian Easter Sunday (anonymous Gregorian algorithm)."""
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l_ = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l_) // 451
    month, day = divmod(h + l_ - 7 * m + 114, 31)
    return date(year, month, day + 1)


@cache
def target_holidays(year: int) -> frozenset[date]:
    easter = easter_sunday(year)
    return frozenset({
        date(year, 1, 1),
        easter - timedelta(days=2),  # Good Friday
        easter + timedelta(days=1),  # Easter Monday
        date(year, 5, 1),
        date(year, 12, 25),
        date(year, 12, 26),
    })


def is_business_day(d: date) -> bool:
    return d.weekday() < 5 and d not in target_holidays(d.year)


def adjust(d: date, rule: str) -> date:
    if rule == "unadjusted" or is_business_day(d):
        return d
    if rule in ("following", "modified_following"):
        nxt = d
        while not is_business_day(nxt):
            nxt += timedelta(days=1)
        if rule == "following" or nxt.month == d.month:
            return nxt
        prev = d
        while not is_business_day(prev):
            prev -= timedelta(days=1)
        return prev
    raise ValueError(f"unknown business-day rule {rule!r}")


def add_business_days(d: date, n: int) -> date:
    step = 1 if n >= 0 else -1
    out, left = d, abs(n)
    while left:
        out += timedelta(days=step)
        if is_business_day(out):
            left -= 1
    return out


def add_months(d: date, months: int) -> date:
    y, m = divmod(d.month - 1 + months, 12)
    year, month = d.year + y, m + 1
    return date(year, month, min(d.day, calendar.monthrange(year, month)[1]))


def schedule(start: date, maturity: date, freq: int) -> list[date]:
    """Unadjusted period dates [start, ..., maturity], generated backward from maturity.

    A period that does not fit becomes a short first period (stub) starting at ``start``.
    """
    step = 12 // freq
    out = [maturity]
    k = 1
    while True:
        nxt = add_months(maturity, -k * step)
        if nxt <= start:
            break
        out.append(nxt)
        k += 1
    out.append(start)
    return sorted(out)


# --------------------------------------------------------------------------- day counts


def act_365f(d1: date, d2: date) -> float:
    return (d2 - d1).days / 365.0


def act_360(d1: date, d2: date) -> float:
    return (d2 - d1).days / 360.0


def thirty_360(d1: date, d2: date) -> float:
    """30/360 bond basis (ISDA 2006 4.16(f))."""
    day1 = min(d1.day, 30)
    day2 = 30 if (d2.day == 31 and day1 == 30) else d2.day
    return (360 * (d2.year - d1.year) + 30 * (d2.month - d1.month) + (day2 - day1)) / 360.0


def act_act_icma(accrual_start: date, accrual_end: date, period_start: date, period_end: date,
                 freq: int) -> float:
    """ACT/ACT ICMA: days accrued / (freq x days in the reference coupon period)."""
    return (accrual_end - accrual_start).days / (freq * (period_end - period_start).days)


def year_fraction(d1: date, d2: date, basis: str) -> float:
    if basis == "30/360":
        return thirty_360(d1, d2)
    if basis == "ACT/360":
        return act_360(d1, d2)
    if basis == "ACT/365F":
        return act_365f(d1, d2)
    raise ValueError(f"unsupported basis {basis!r} (ACT/ACT-ICMA needs the reference period)")


def curve_time(valuation_date: date, d: date) -> float:
    """Time on the zero curve: ACT/365F from the valuation date."""
    return act_365f(valuation_date, d)
