"""Tenor arithmetic and accrual schedule generation.

A swap is essentially a list of accrual periods. Getting these dates right
(roll direction, stubs, business day adjustment) matters as much as the
maths: a one-day error on a 30Y annuity is worth several cents per 100.

Market conventions implemented here:

- Schedules are rolled *backward* from the (unadjusted) termination date.
  If the roll does not land exactly on the effective date, the first period
  is a *short front stub* (the EUR standard).
- Accrual dates are adjusted MODIFIED FOLLOWING on TARGET; the payment date
  of a period is its adjusted end date (no payment lag here -- a deliberate
  simplification, documented, that has no impact on par-rate bootstrapping
  at the precision we target).
"""
from __future__ import annotations

import calendar as _calendar
import re
from dataclasses import dataclass
from datetime import date, timedelta

from .calendars import BusinessDayConvention, Target

_TENOR_RE = re.compile(r"^(\d+)([DWMY])$")


def parse_tenor(tenor: str) -> tuple[int, str]:
    """'18M' -> (18, 'M'). Units: D, W, M, Y."""
    match = _TENOR_RE.match(tenor.strip().upper())
    if not match:
        raise ValueError(f"Cannot parse tenor: {tenor!r}")
    return int(match.group(1)), match.group(2)


def add_months(d: date, n: int) -> date:
    """Add n calendar months, clamping the day of month (Jan 31 + 1M = Feb 28)."""
    year = d.year + (d.month - 1 + n) // 12
    month = (d.month - 1 + n) % 12 + 1
    day = min(d.day, _calendar.monthrange(year, month)[1])
    return date(year, month, day)


def add_tenor(d: date, tenor: str) -> date:
    """Shift a date by a tenor string (unadjusted result)."""
    n, unit = parse_tenor(tenor)
    if unit == "D":
        return d + timedelta(days=n)
    if unit == "W":
        return d + timedelta(weeks=n)
    if unit == "M":
        return add_months(d, n)
    if unit == "Y":
        return add_months(d, 12 * n)
    raise ValueError(unit)


@dataclass(frozen=True)
class Period:
    """One accrual period of a leg."""

    start: date
    end: date
    payment: date


def generate_schedule(
    effective: date,
    termination: date,
    frequency_months: int,
    calendar: Target | None = None,
    convention: BusinessDayConvention = BusinessDayConvention.MODIFIED_FOLLOWING,
) -> list[Period]:
    """Backward-rolled schedule with short front stub.

    Dates are generated unadjusted from the termination date, then each
    accrual date is business-day adjusted. Returns periods in
    chronological order.
    """
    if termination <= effective:
        raise ValueError("termination must be after effective")
    calendar = calendar or Target()

    unadjusted = []
    i = 0
    d = termination
    while d > effective:
        unadjusted.append(d)
        i += 1
        d = add_months(termination, -frequency_months * i)
    unadjusted.append(effective)
    unadjusted.reverse()

    adjusted = [calendar.adjust(x, convention) for x in unadjusted]

    periods = []
    for start, end in zip(adjusted[:-1], adjusted[1:]):
        if end > start:  # guard against degenerate periods after adjustment
            periods.append(Period(start=start, end=end, payment=end))
    return periods


def spot_date(valuation_date: date, calendar: Target | None = None, lag: int = 2) -> date:
    """EUR spot: T+2 TARGET business days from the valuation date."""
    calendar = calendar or Target()
    start = calendar.adjust(valuation_date, BusinessDayConvention.FOLLOWING)
    return calendar.add_business_days(start, lag)
