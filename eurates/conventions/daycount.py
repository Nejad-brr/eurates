"""Day count conventions.

A day count convention maps a pair of dates (start, end) to a *year fraction*
tau, which is the quantity that actually enters pricing formulas
(interest accrued = notional * rate * tau).

Conventions implemented (the three needed for EUR rates):

- ACT/360      : actual days / 360. Used by EUR money markets, the floating
                 legs of EUR IRS (Euribor) and BOTH legs of EUR OIS (ESTR).
- ACT/365F     : actual days / 365 (F = "fixed", i.e. even in leap years).
                 We use it as the *time* convention for curve interpolation
                 and for option expiries (vol module, milestone 2).
- 30E/360      : "Eurobond basis". Each month counts 30 days. Used by the
                 fixed leg of standard EUR swaps.

Pedagogical note: keeping "accrual time" (leg-specific) separate from
"curve/expiry time" (ACT/365F everywhere) is one of the most common sources
of bugs in home-made libraries. Here the separation is explicit: instruments
choose their accrual convention, the Curve object always measures time in
ACT/365F.
"""
from __future__ import annotations

from datetime import date
from enum import Enum


class DayCount(Enum):
    ACT_360 = "ACT/360"
    ACT_365F = "ACT/365F"
    THIRTY_E_360 = "30E/360"


def year_fraction(start: date, end: date, convention: DayCount) -> float:
    """Year fraction between two dates under a given convention."""
    if end < start:
        return -year_fraction(end, start, convention)

    if convention is DayCount.ACT_360:
        return (end - start).days / 360.0

    if convention is DayCount.ACT_365F:
        return (end - start).days / 365.0

    if convention is DayCount.THIRTY_E_360:
        d1 = min(start.day, 30)
        d2 = min(end.day, 30)
        return (
            360 * (end.year - start.year)
            + 30 * (end.month - start.month)
            + (d2 - d1)
        ) / 360.0

    raise ValueError(f"Unknown day count convention: {convention}")
