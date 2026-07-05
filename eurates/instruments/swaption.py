"""European swaptions on EUR IRS (Euribor 6M vs annual fixed).

Under the annuity measure A(t) = sum tau_i P(t, T_i), the forward swap
rate S(t) = PV_float / A is a martingale, so the swaption price is

    V = A(0) * E^A[(S_T - K)^+]        (payer; receiver symmetric)

and with a normal vol read from the cube the expectation is Bachelier.
Physical settlement assumed (the theoretically clean case; the EUR market
moved from cash to physical as standard after the 2018-2020 reform of the
cash settlement formula -- worth knowing).

Conventions: option expiry = valuation + expiry tenor (TARGET-adjusted);
underlying swap starts spot (T+2) after expiry; expiry *time* for the vol
is ACT/365F -- the same convention the cube was calibrated with.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from ..conventions.calendars import Target
from ..conventions.daycount import DayCount, year_fraction
from ..conventions.schedule import Period, add_tenor, generate_schedule, spot_date
from ..curves.curve import Curve
from ..vol import bachelier


def annuity(fixed_schedule: list[Period], discount: Curve) -> float:
    return sum(
        year_fraction(p.start, p.end, DayCount.THIRTY_E_360) * discount.df(p.payment)
        for p in fixed_schedule
    )


def forward_swap_rate(
    fixed_schedule: list[Period],
    float_schedule: list[Period],
    projection: Curve,
    discount: Curve,
) -> float:
    float_pv = sum(
        (projection.df(p.start) / projection.df(p.end) - 1.0) * discount.df(p.payment)
        for p in float_schedule
    )
    return float_pv / annuity(fixed_schedule, discount)


@dataclass
class Swaption:
    expiry: date
    strike: float
    payer: bool
    fixed_schedule: list[Period]
    float_schedule: list[Period]

    def expiry_time(self, curve: Curve) -> float:
        return year_fraction(curve.valuation_date, self.expiry, DayCount.ACT_365F)

    def forward(self, projection: Curve, discount: Curve) -> float:
        return forward_swap_rate(self.fixed_schedule, self.float_schedule, projection, discount)

    def annuity(self, discount: Curve) -> float:
        return annuity(self.fixed_schedule, discount)

    def price(self, projection: Curve, discount: Curve, sigma_n: float) -> float:
        return bachelier.price(
            self.forward(projection, discount),
            self.strike,
            self.expiry_time(discount),
            sigma_n,
            self.annuity(discount),
            self.payer,
        )

    def vega(self, projection: Curve, discount: Curve, sigma_n: float) -> float:
        return bachelier.vega(
            self.forward(projection, discount),
            self.strike,
            self.expiry_time(discount),
            sigma_n,
            self.annuity(discount),
        )


def make_swaption(
    valuation_date: date,
    expiry_tenor: str,
    swap_tenor: str,
    strike: float,
    payer: bool = True,
    calendar: Target | None = None,
) -> Swaption:
    calendar = calendar or Target()
    expiry = calendar.adjust(add_tenor(valuation_date, expiry_tenor))
    effective = spot_date(expiry, calendar)
    termination = add_tenor(effective, swap_tenor)
    fixed = generate_schedule(effective, termination, 12, calendar)
    floating = generate_schedule(effective, termination, 6, calendar)
    return Swaption(expiry, strike, payer, fixed, floating)
