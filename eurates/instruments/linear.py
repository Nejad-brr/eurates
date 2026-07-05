"""Linear rates instruments (milestone 1): deposit, OIS, vanilla IRS.

Each instrument knows how to compute its *model par rate* given a
projection curve and a discount curve, and exposes

    residual(projection, discount) = model_par - market_quote

which is exactly what the bootstrapper drives to zero.

Conventions hard-coded to the EUR market standard:

- ESTR OIS : both legs ACT/360, annual payments (single payment if <= 1Y).
             The compounded floating leg telescopes:
             PV_float = P(start) - P(end) on the OIS curve, hence
             par = (P(start) - P(end)) / annuity.
- EUR IRS  : fixed leg annual 30E/360 vs Euribor 6M ACT/360 semi-annual.
             Forwards come from the *projection* curve, all cash flows are
             discounted on the *OIS* curve (multi-curve pricing).
- Deposit  : simple rate from spot to maturity on the projection curve;
             anchors the short end of the Euribor curve with the index
             fixing itself.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from ..conventions.calendars import Target
from ..conventions.daycount import DayCount, year_fraction
from ..conventions.schedule import Period, add_tenor, generate_schedule, spot_date
from ..curves.curve import Curve


@dataclass
class Deposit:
    start: date
    end: date
    quote: float
    daycount: DayCount = DayCount.ACT_360

    @property
    def pillar_date(self) -> date:
        return self.end

    def par_rate(self, projection: Curve) -> float:
        tau = year_fraction(self.start, self.end, self.daycount)
        return (projection.df(self.start) / projection.df(self.end) - 1.0) / tau

    def residual(self, projection: Curve, discount: Curve) -> float:
        return self.par_rate(projection) - self.quote


@dataclass
class OvernightIndexSwap:
    fixed_schedule: list[Period]
    quote: float
    fixed_daycount: DayCount = DayCount.ACT_360

    @property
    def pillar_date(self) -> date:
        return self.fixed_schedule[-1].end

    def annuity(self, discount: Curve) -> float:
        return sum(
            year_fraction(p.start, p.end, self.fixed_daycount) * discount.df(p.payment)
            for p in self.fixed_schedule
        )

    def par_rate(self, discount: Curve) -> float:
        start = self.fixed_schedule[0].start
        end = self.fixed_schedule[-1].end
        floating_pv = discount.df(start) - discount.df(end)  # telescoping
        return floating_pv / self.annuity(discount)

    def residual(self, projection: Curve, discount: Curve) -> float:
        # single-curve instrument: only the discount (OIS) curve matters
        return self.par_rate(discount) - self.quote


@dataclass
class InterestRateSwap:
    fixed_schedule: list[Period]
    float_schedule: list[Period]
    quote: float
    fixed_daycount: DayCount = DayCount.THIRTY_E_360
    float_daycount: DayCount = DayCount.ACT_360

    @property
    def pillar_date(self) -> date:
        return self.fixed_schedule[-1].end

    def annuity(self, discount: Curve) -> float:
        return sum(
            year_fraction(p.start, p.end, self.fixed_daycount) * discount.df(p.payment)
            for p in self.fixed_schedule
        )

    def floating_pv(self, projection: Curve, discount: Curve) -> float:
        pv = 0.0
        for p in self.float_schedule:
            # F * tau = P_proj(start)/P_proj(end) - 1  (pseudo-DF ratio)
            accrual = projection.df(p.start) / projection.df(p.end) - 1.0
            pv += accrual * discount.df(p.payment)
        return pv

    def par_rate(self, projection: Curve, discount: Curve) -> float:
        return self.floating_pv(projection, discount) / self.annuity(discount)

    def residual(self, projection: Curve, discount: Curve) -> float:
        return self.par_rate(projection, discount) - self.quote


# ---------------------------------------------------------------------- #
# builders: tenor-quoted market instruments as a trader would read them
# ---------------------------------------------------------------------- #
def make_ois(
    valuation_date: date, tenor: str, quote: float, calendar: Target | None = None
) -> OvernightIndexSwap:
    calendar = calendar or Target()
    start = spot_date(valuation_date, calendar)
    end = add_tenor(start, tenor)
    schedule = generate_schedule(start, end, frequency_months=12, calendar=calendar)
    return OvernightIndexSwap(fixed_schedule=schedule, quote=quote)


def make_irs(
    valuation_date: date, tenor: str, quote: float, calendar: Target | None = None
) -> InterestRateSwap:
    calendar = calendar or Target()
    start = spot_date(valuation_date, calendar)
    end = add_tenor(start, tenor)
    fixed = generate_schedule(start, end, frequency_months=12, calendar=calendar)
    floating = generate_schedule(start, end, frequency_months=6, calendar=calendar)
    return InterestRateSwap(fixed_schedule=fixed, float_schedule=floating, quote=quote)


def make_deposit(
    valuation_date: date, tenor: str, quote: float, calendar: Target | None = None
) -> Deposit:
    calendar = calendar or Target()
    start = spot_date(valuation_date, calendar)
    end = calendar.adjust(add_tenor(start, tenor))
    return Deposit(start=start, end=end, quote=quote)
