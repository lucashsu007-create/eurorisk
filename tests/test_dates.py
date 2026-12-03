"""TARGET calendar, business-day rolls, schedules and day counts (D2: full market standard)."""

from __future__ import annotations

from datetime import date

import pytest

from eurorisk import dates as d


@pytest.mark.parametrize(
    "year,easter", [(2008, date(2008, 3, 23)), (2019, date(2019, 4, 21)), (2024, date(2024, 3, 31)),
                    (2026, date(2026, 4, 5)), (2038, date(2038, 4, 25))]
)
def test_easter(year, easter):
    assert d.easter_sunday(year) == easter


def test_target_holidays_2024():
    assert d.target_holidays(2024) == {
        date(2024, 1, 1), date(2024, 3, 29), date(2024, 4, 1),
        date(2024, 5, 1), date(2024, 12, 25), date(2024, 12, 26),
    }


def test_business_days():
    assert not d.is_business_day(date(2024, 3, 29))  # Good Friday
    assert not d.is_business_day(date(2024, 6, 1))  # Saturday
    assert d.is_business_day(date(2024, 6, 3))


def test_rolls():
    sat = date(2024, 8, 31)  # Saturday, last day of month
    assert d.adjust(sat, "following") == date(2024, 9, 2)
    assert d.adjust(sat, "modified_following") == date(2024, 8, 30)  # stays in August
    assert d.adjust(date(2024, 3, 29), "following") == date(2024, 4, 2)  # Good Friday + Easter Monday
    assert d.adjust(sat, "unadjusted") == sat


def test_add_business_days_skips_holidays():
    assert d.add_business_days(date(2024, 3, 27), 2) == date(2024, 4, 2)
    assert d.add_business_days(date(2024, 12, 23), 2) == date(2024, 12, 27)


def test_add_months_clips_to_month_end():
    assert d.add_months(date(2024, 1, 31), 1) == date(2024, 2, 29)
    assert d.add_months(date(2023, 8, 31), 6) == date(2024, 2, 29)
    assert d.add_months(date(2024, 2, 29), 12) == date(2025, 2, 28)


def test_schedule_is_generated_backward_from_maturity():
    s = d.schedule(date(2024, 6, 5), date(2029, 6, 5), freq=1)
    assert s == [date(2024 + i, 6, 5) for i in range(6)]
    semi = d.schedule(date(2024, 6, 5), date(2026, 6, 5), freq=2)
    assert semi == [date(2024, 6, 5), date(2024, 12, 5), date(2025, 6, 5), date(2025, 12, 5),
                    date(2026, 6, 5)]
    stub = d.schedule(date(2024, 9, 5), date(2026, 6, 5), freq=1)  # short first period
    assert stub == [date(2024, 9, 5), date(2025, 6, 5), date(2026, 6, 5)]


def test_day_counts():
    assert d.thirty_360(date(2024, 1, 31), date(2024, 3, 31)) == pytest.approx(60 / 360)
    assert d.thirty_360(date(2024, 2, 15), date(2025, 2, 15)) == 1.0
    assert d.thirty_360(date(2024, 1, 30), date(2024, 7, 31)) == pytest.approx(180 / 360)
    assert d.act_360(date(2024, 1, 1), date(2024, 7, 1)) == pytest.approx(182 / 360)
    assert d.act_365f(date(2024, 1, 1), date(2025, 1, 1)) == pytest.approx(366 / 365)


def test_act_act_icma():
    # full regular annual period = exactly 1, also across a leap year
    assert d.act_act_icma(date(2023, 6, 5), date(2024, 6, 5), date(2023, 6, 5), date(2024, 6, 5), 1) == 1.0
    # accrued fraction inside a period: days elapsed / (freq x days in period)
    frac = d.act_act_icma(date(2024, 6, 5), date(2024, 9, 5), date(2024, 6, 5), date(2025, 6, 5), 1)
    assert frac == pytest.approx(92 / 365)
