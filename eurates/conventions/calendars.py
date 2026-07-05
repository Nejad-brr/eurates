"""Business day calendars and adjustment conventions.

EUR rates products settle on TARGET (Trans-European Automated Real-time
Gross settlement Express Transfer) business days. TARGET closing days are:

- Saturdays and Sundays
- New Year's Day (1 Jan)
- Good Friday and Easter Monday (moving feasts)
- Labour Day (1 May)
- Christmas Day (25 Dec) and Goodwill Day (26 Dec)

Business day conventions decide what to do when a computed date falls on a
non-business day:

- FOLLOWING          : roll to the next business day.
- MODIFIED_FOLLOWING : roll forward, unless that crosses into the next
                       calendar month, in which case roll backward.
                       (The market standard for EUR swap schedules --
                       keeps accrual periods inside their nominal month.)
- PRECEDING          : roll to the previous business day.
- UNADJUSTED         : leave the date as is.
"""
from __future__ import annotations

from datetime import date, timedelta
from enum import Enum


class BusinessDayConvention(Enum):
    FOLLOWING = "F"
    MODIFIED_FOLLOWING = "MF"
    PRECEDING = "P"
    UNADJUSTED = "NONE"


def easter_sunday(year: int) -> date:
    """Easter Sunday (Gregorian) via the Anonymous Gregorian computus."""
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month, day = divmod(h + l - 7 * m + 114, 31)
    return date(year, month, day + 1)


class Target:
    """TARGET (eurosystem) holiday calendar."""

    def is_holiday(self, d: date) -> bool:
        if (d.month, d.day) in ((1, 1), (5, 1), (12, 25), (12, 26)):
            return True
        easter = easter_sunday(d.year)
        if d == easter - timedelta(days=2):  # Good Friday
            return True
        if d == easter + timedelta(days=1):  # Easter Monday
            return True
        return False

    def is_business_day(self, d: date) -> bool:
        return d.weekday() < 5 and not self.is_holiday(d)

    def adjust(
        self,
        d: date,
        convention: BusinessDayConvention = BusinessDayConvention.MODIFIED_FOLLOWING,
    ) -> date:
        if convention is BusinessDayConvention.UNADJUSTED or self.is_business_day(d):
            return d

        if convention is BusinessDayConvention.FOLLOWING:
            return self._roll(d, +1)

        if convention is BusinessDayConvention.PRECEDING:
            return self._roll(d, -1)

        if convention is BusinessDayConvention.MODIFIED_FOLLOWING:
            candidate = self._roll(d, +1)
            if candidate.month != d.month:
                return self._roll(d, -1)
            return candidate

        raise ValueError(f"Unknown convention: {convention}")

    def add_business_days(self, d: date, n: int) -> date:
        """Shift a date by n TARGET business days (n may be negative)."""
        step = 1 if n >= 0 else -1
        remaining = abs(n)
        current = d
        while remaining > 0:
            current += timedelta(days=step)
            if self.is_business_day(current):
                remaining -= 1
        return current

    def _roll(self, d: date, step: int) -> date:
        current = d
        while not self.is_business_day(current):
            current += timedelta(days=step)
        return current
