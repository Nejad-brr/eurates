from datetime import date

from eurates.conventions.calendars import BusinessDayConvention, Target, easter_sunday
from eurates.conventions.daycount import DayCount, year_fraction
from eurates.conventions.schedule import (
    add_months,
    add_tenor,
    generate_schedule,
    parse_tenor,
    spot_date,
)


def test_act360():
    # 181 actual days
    assert year_fraction(date(2026, 1, 1), date(2026, 7, 1), DayCount.ACT_360) == 181 / 360


def test_act365f_ignores_leap():
    # 2024 is a leap year: ACT/365F still divides by 365
    assert year_fraction(date(2024, 1, 1), date(2025, 1, 1), DayCount.ACT_365F) == 366 / 365


def test_30e360_month_end():
    # Jan 31 -> Feb 28: day counts clamp to 30, so 30*(1) + (28-30) = 28 days
    yf = year_fraction(date(2026, 1, 31), date(2026, 2, 28), DayCount.THIRTY_E_360)
    assert yf == 28 / 360


def test_easter_2026():
    assert easter_sunday(2026) == date(2026, 4, 5)


def test_target_good_friday_and_easter_monday():
    cal = Target()
    assert not cal.is_business_day(date(2026, 4, 3))  # Good Friday
    assert not cal.is_business_day(date(2026, 4, 6))  # Easter Monday
    assert cal.is_business_day(date(2026, 4, 7))


def test_modified_following_stays_in_month():
    cal = Target()
    # Sat 2026-05-30: following = Mon Jun 1 (next month) -> MF rolls back to Fri May 29
    assert cal.adjust(date(2026, 5, 30), BusinessDayConvention.FOLLOWING) == date(2026, 6, 1)
    assert cal.adjust(date(2026, 5, 30), BusinessDayConvention.MODIFIED_FOLLOWING) == date(2026, 5, 29)


def test_parse_and_add_tenor():
    assert parse_tenor("18m") == (18, "M")
    assert add_tenor(date(2026, 1, 31), "1M") == date(2026, 2, 28)  # day clamped
    assert add_months(date(2026, 7, 3), 12) == date(2027, 7, 3)


def test_spot_is_two_target_days():
    cal = Target()
    spot = spot_date(date(2026, 7, 3), cal)  # Friday
    assert spot == date(2026, 7, 7)  # skip weekend: Tue


def test_schedule_short_front_stub():
    # 18M annual schedule rolled backward: front stub of ~6M then a 12M period
    eff = date(2026, 7, 7)
    term = add_tenor(eff, "18M")
    periods = generate_schedule(eff, term, frequency_months=12)
    assert len(periods) == 2
    assert periods[0].start == eff
    assert (periods[0].end - periods[0].start).days < (periods[1].end - periods[1].start).days
    # chronological, contiguous
    assert periods[0].end == periods[1].start


def test_schedule_counts():
    eff = date(2026, 7, 7)
    term = add_tenor(eff, "5Y")
    assert len(generate_schedule(eff, term, 12)) == 5
    assert len(generate_schedule(eff, term, 6)) == 10
