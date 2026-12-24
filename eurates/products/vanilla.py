"""Vanilla trades: Euribor 6M swap and European swaption, in EUR."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from ..conventions.calendars import Target
from ..conventions.schedule import add_tenor, generate_schedule, spot_date
from ..instruments.linear import InterestRateSwap
from ..instruments.swaption import Swaption, make_swaption
from .market import Market


def check_notional(notional_eur: float) -> None:
    if not 0.0 < notional_eur < float("inf"):
        raise ValueError(f"notional must be positive (direction is a flag), got {notional_eur}")


def trade_start(valuation_date: date, forward_start: str | None, calendar: Target) -> date:
    """Spot (T+2), or spot plus a tenor for a forward-starting trade."""
    start = spot_date(valuation_date, calendar)
    return calendar.adjust(add_tenor(start, forward_start)) if forward_start else start


@dataclass(frozen=True)
class SwapTrade:
    """Fixed (annual 30E/360) against Euribor 6M flat (semi-annual ACT/360)."""

    notional_eur: float
    payer: bool                 # True: pay fixed, receive Euribor
    swap: InterestRateSwap      # `quote` holds the contract fixed rate

    def pv_eur(self, market: Market) -> float:
        floating = self.swap.floating_pv(market.euribor, market.estr)
        fixed = self.swap.quote * self.swap.annuity(market.estr)
        return (1.0 if self.payer else -1.0) * self.notional_eur * (floating - fixed)

    def fair_rate(self, market: Market) -> float:
        return self.swap.par_rate(market.euribor, market.estr)


@dataclass(frozen=True)
class SwaptionTrade:
    """Bought (or sold) European swaption, physical settlement, SABR smile."""

    notional_eur: float
    bought: bool
    swaption: Swaption
    swap_tenor_years: float

    def normal_vol(self, market: Market) -> float:
        """Smile vol at the strike, from the cube at the curve forward."""
        s = self.swaption
        return market.require_cube().vol(
            s.expiry_time(market.estr), self.swap_tenor_years, s.strike,
            s.forward(market.euribor, market.estr))

    def pv_eur(self, market: Market) -> float:
        unit = self.swaption.price(market.euribor, market.estr, self.normal_vol(market))
        return (1.0 if self.bought else -1.0) * self.notional_eur * float(unit)

    def fair_rate(self, market: Market) -> float:
        """Forward swap rate, i.e. the at-the-money strike."""
        return self.swaption.forward(market.euribor, market.estr)


def make_swap_trade(valuation_date: date, tenor: str, fixed_rate: float, notional_eur: float,
                    payer: bool = True, forward_start: str | None = None) -> SwapTrade:
    check_notional(notional_eur)
    calendar = Target()
    start = trade_start(valuation_date, forward_start, calendar)
    end = add_tenor(start, tenor)
    swap = InterestRateSwap(generate_schedule(start, end, 12, calendar),
                            generate_schedule(start, end, 6, calendar), fixed_rate)
    return SwapTrade(notional_eur, payer, swap)


def make_swaption_trade(valuation_date: date, expiry: str, swap_tenor: str, strike: float,
                        notional_eur: float, payer: bool = True,
                        bought: bool = True) -> SwaptionTrade:
    """`swap_tenor` in whole years ("10Y")."""
    check_notional(notional_eur)
    years = whole_years(swap_tenor)
    return SwaptionTrade(notional_eur, bought,
                         make_swaption(valuation_date, expiry, swap_tenor, strike, payer),
                         float(years))


def whole_years(tenor: str) -> int:
    if not (tenor.upper().endswith("Y") and tenor[:-1].isdigit() and int(tenor[:-1]) > 0):
        raise ValueError(f"swap tenor must be in whole years, like '10Y', got {tenor!r}")
    return int(tenor[:-1])
