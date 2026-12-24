"""CMS swap and capped/floored CMS steepener, over their whole schedule.

Both exchange a structured leg for Euribor 6M + spread. Each structured
coupon fixes two TARGET days before its period starts and pays at the end:

    PV = N sum_i tau_i P(0, Tp_i) E^{Tp_i}[ payoff(S(T_i)) ]

The expectation is the one-coupon CMS engine of `eurates.cms`; this module
supplies its inputs coupon by coupon: forward from the curves, smile from the
cube at that forward, real payment delay.

A coupon fixing on the valuation date is priced as known, at the curve's swap
rate. Trades with fixings already in the past are not supported, nor are early
redemption features: a callable steepener is NOT this product.

PVs carry no credit, funding or bid/offer adjustment.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date
from functools import lru_cache

from ..cms.convexity import AnnuityMapping, cms_rate
from ..cms.spread import SmileMarginal, capped_floored_spread_coupon
from ..conventions.calendars import Target
from ..conventions.daycount import DayCount, year_fraction
from ..conventions.schedule import Period, add_tenor, generate_schedule
from ..instruments.swaption import forward_swap_rate
from ..vol.calibration import SABRParams
from .market import Market
from .vanilla import check_notional, trade_start, whole_years


# ---------------------------------------------------------------------- #
# one swap rate, one coupon
# ---------------------------------------------------------------------- #
@dataclass(frozen=True)
class CmsFixing:
    """The law of one swap rate as seen from one coupon."""

    forward: float
    cms: float                     # E^{Tp}[S], convexity included
    params: SABRParams | None      # None: rate already known
    mapping: AnnuityMapping


@dataclass(frozen=True)
class CouponDetail:
    """One line of the structured leg, for display and checks."""

    period: Period
    fixing: date
    accrual: float
    discount: float
    cms_rates: tuple[float, ...]   # convexity-adjusted, one per underlying rate
    forwards: tuple[float, ...]
    expected_rate: float           # E[coupon rate]
    pv_eur: float                  # received leg, before trade direction
    beyond_curve_years: float      # how far past the last quote the rate reaches
    smile_error_bp: float          # largest arbitrage repair among the smiles used


@lru_cache(maxsize=1024)
def _marginal(params: SABRParams, mapping: AnnuityMapping) -> SmileMarginal:
    return SmileMarginal(params, mapping)


@lru_cache(maxsize=4096)
def _cms_rate(params: SABRParams, mapping: AnnuityMapping) -> float:
    return cms_rate(params, mapping)


@lru_cache(maxsize=4096)
def _steepener_coupon(long: CmsFixing, short: CmsFixing, rho: float, leverage: float,
                      floor: float, cap: float) -> float:
    """Cached: a vega bump touches few coupons, the others are not recomputed."""
    if long.params is None:
        return min(max(leverage * (long.forward - short.forward), floor), cap)
    return capped_floored_spread_coupon(
        _marginal(long.params, long.mapping), _marginal(short.params, short.mapping),
        rho, leverage, floor, cap)


def _fixing_date(period: Period) -> date:
    return Target().add_business_days(period.start, -2)


def _cms_fixing(market: Market, period: Period, tenor_years: int) -> CmsFixing:
    calendar = Target()
    end = add_tenor(period.start, f"{tenor_years}Y")
    forward = forward_swap_rate(generate_schedule(period.start, end, 12, calendar),
                                generate_schedule(period.start, end, 6, calendar),
                                market.euribor, market.estr)
    delay = year_fraction(period.start, period.payment, DayCount.ACT_365F)
    mapping = AnnuityMapping(tenor_years, delay)
    expiry = market.estr.time(_fixing_date(period))
    if expiry < 0.0:
        raise ValueError(f"coupon starting {period.start} has already fixed: "
                         "seasoned trades are not supported")
    if expiry == 0.0:
        return CmsFixing(forward, forward, None, mapping)
    params = market.require_cube().params_at(expiry, float(tenor_years), forward)
    return CmsFixing(forward, _cms_rate(params, mapping), params, mapping)


# ---------------------------------------------------------------------- #
# the two products
# ---------------------------------------------------------------------- #
@dataclass(frozen=True)
class _StructuredSwap:
    """Structured leg against Euribor 6M + `funding_spread`."""

    notional_eur: float
    receive_structured: bool
    structured_schedule: tuple[Period, ...]
    float_schedule: tuple[Period, ...]
    funding_spread: float

    tenors_years = ()  # underlying swap tenors, set by each product

    def _coupon(self, fixings: tuple[CmsFixing, ...]) -> float:
        raise NotImplementedError

    def coupons(self, market: Market) -> list[CouponDetail]:
        last_quote = market.euribor.node_times[-1]  # the forward level comes from this curve
        rows = []
        for p in self.structured_schedule:
            fixings = tuple(_cms_fixing(market, p, n) for n in self.tenors_years)
            rate = self._coupon(fixings)
            accrual = year_fraction(p.start, p.end, DayCount.THIRTY_E_360)
            df = market.estr.df(p.payment)
            reach = market.estr.time(add_tenor(p.start, f"{max(self.tenors_years)}Y"))
            rows.append(CouponDetail(
                period=p, fixing=_fixing_date(p), accrual=accrual, discount=df,
                cms_rates=tuple(f.cms for f in fixings),
                forwards=tuple(f.forward for f in fixings), expected_rate=rate,
                pv_eur=self.notional_eur * accrual * df * rate,
                # up to two weeks is only business-day adjustment
                beyond_curve_years=reach - last_quote if reach - last_quote > 0.04 else 0.0,
                smile_error_bp=max((_marginal(f.params, f.mapping).arbitrage_error * 1e4
                                    for f in fixings if f.params is not None), default=0.0)))
        return rows

    def structured_leg_eur(self, market: Market) -> float:
        return sum(c.pv_eur for c in self.coupons(market))

    def _float_annuity(self, market: Market) -> float:
        return sum(year_fraction(p.start, p.end, DayCount.ACT_360) * market.estr.df(p.payment)
                   for p in self.float_schedule)

    def _float_flat(self, market: Market) -> float:
        return sum((market.euribor.df(p.start) / market.euribor.df(p.end) - 1.0)
                   * market.estr.df(p.payment) for p in self.float_schedule)

    def funding_leg_eur(self, market: Market) -> float:
        return self.notional_eur * (self._float_flat(market)
                                    + self.funding_spread * self._float_annuity(market))

    def pv_eur(self, market: Market) -> float:
        value = self.structured_leg_eur(market) - self.funding_leg_eur(market)
        return value if self.receive_structured else -value

    def fair_funding_spread(self, market: Market) -> float:
        """Euribor spread that makes the swap worth zero."""
        leg = self.structured_leg_eur(market) / self.notional_eur
        return (leg - self._float_flat(market)) / self._float_annuity(market)


@dataclass(frozen=True)
class CmsSwap(_StructuredSwap):
    """CMS rate against Euribor 6M + spread."""

    cms_tenor_years: int = 10

    @property
    def tenors_years(self) -> tuple[int, ...]:
        return (self.cms_tenor_years,)

    def _coupon(self, fixings: tuple[CmsFixing, ...]) -> float:
        return fixings[0].cms


@dataclass(frozen=True)
class Steepener(_StructuredSwap):
    """min(max(leverage * (CMS long - CMS short), floor), cap) against Euribor 6M.

    `rho` is the Gaussian-copula correlation, the same for every coupon. It is
    an input: no free source quotes it."""

    leverage: float = 1.0
    floor: float = 0.0
    cap: float = 1.0
    rho: float = 0.0
    long_tenor_years: int = 30
    short_tenor_years: int = 2

    @property
    def tenors_years(self) -> tuple[int, ...]:
        return (self.long_tenor_years, self.short_tenor_years)

    def _coupon(self, fixings: tuple[CmsFixing, ...]) -> float:
        return _steepener_coupon(*fixings, self.rho, self.leverage, self.floor, self.cap)

    def with_rho(self, rho: float) -> Steepener:
        return replace(self, rho=rho)

    def note_value_eur(self, market: Market) -> float:
        """Same coupons in note format: coupons plus redemption at par,
        discounted on ESTR, i.e. for an issuer without credit risk."""
        maturity = self.structured_schedule[-1].payment
        return self.structured_leg_eur(market) + self.notional_eur * market.estr.df(maturity)


def _schedules(valuation_date: date, maturity: str, frequency_months: int,
               forward_start: str | None) -> tuple[tuple[Period, ...], tuple[Period, ...]]:
    calendar = Target()
    if not calendar.is_business_day(valuation_date):
        raise ValueError(f"{valuation_date} is not a TARGET business day")
    if frequency_months not in (3, 6, 12):
        raise ValueError(f"coupon frequency must be 3, 6 or 12 months, got {frequency_months}")
    start = trade_start(valuation_date, forward_start, calendar)
    end = add_tenor(start, maturity)
    return (tuple(generate_schedule(start, end, frequency_months, calendar)),
            tuple(generate_schedule(start, end, 6, calendar)))


def make_cms_swap(valuation_date: date, maturity: str, cms_tenor: str, notional_eur: float,
                  funding_spread: float = 0.0, receive_cms: bool = True,
                  frequency_months: int = 12, forward_start: str | None = None) -> CmsSwap:
    check_notional(notional_eur)
    cms, flt = _schedules(valuation_date, maturity, frequency_months, forward_start)
    return CmsSwap(notional_eur, receive_cms, cms, flt, funding_spread, whole_years(cms_tenor))


def make_steepener(valuation_date: date, maturity: str, notional_eur: float, *,
                   leverage: float, floor: float, cap: float, rho: float,
                   funding_spread: float = 0.0, receive_structured: bool = True,
                   long_tenor: str = "30Y", short_tenor: str = "2Y",
                   frequency_months: int = 12,
                   forward_start: str | None = None) -> Steepener:
    """Rates in decimal: floor=0.0, cap=0.06 for a 0/6% coupon."""
    check_notional(notional_eur)
    if not leverage > 0.0:
        raise ValueError(f"leverage must be > 0, got {leverage}")
    if not floor <= cap:
        raise ValueError(f"floor ({floor}) must not exceed cap ({cap})")
    if not -1.0 <= rho <= 1.0:
        raise ValueError(f"rho must lie in [-1, 1], got {rho}")
    long, short = whole_years(long_tenor), whole_years(short_tenor)
    if long <= short:
        raise ValueError(f"long tenor ({long_tenor}) must exceed short tenor ({short_tenor})")
    cms, flt = _schedules(valuation_date, maturity, frequency_months, forward_start)
    return Steepener(notional_eur, receive_structured, cms, flt, funding_spread,
                     leverage, floor, cap, rho, long, short)
