"""Risk of a trade in EUR, by bump and reprice of tradable quantities.

- DV01: every curve quote +1 bp, curves rebuilt.
- Vega: every ATM normal vol +1 bp.
- Correlation: rho +1 point (0.75 -> 0.76).

Smile dynamics: when the curves move, the ATM NORMAL VOL of each (expiry,
tenor) stays put and the smile follows the forward (`VolCube.params_at`). The
DV01 of an option-bearing trade depends on that choice.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Protocol

from ..risk.delta import key_rate_dv01, parallel_dv01
from ..risk.vega import _with_atm_bump, vega_buckets
from ..vol.cube import VolCube
from .cms import Steepener
from .market import Market, MarketQuotes


class Product(Protocol):
    def pv_eur(self, market: Market) -> float: ...


@dataclass(frozen=True)
class RiskSummary:
    pv_eur: float
    dv01_eur: float                      # all curve quotes +1 bp
    vega_eur_per_bp: float | None        # all ATM normal vols +1 bp; None without a cube
    correlation_eur_per_pt: float | None  # rho +0.01; None if the trade has no rho


def bumped_cube(cube: VolCube, bump: float) -> VolCube:
    """Every ATM normal vol moved by `bump` (decimal), smile shape kept."""
    grid = [[_with_atm_bump(p, bump) for p in row] for row in cube.grid]
    return VolCube(cube.expiries, cube.tenors, grid)


def _curve_args(product: Product, quotes: MarketQuotes) -> dict:
    return dict(valuation_date=quotes.valuation_date, ois_quotes=quotes.ois,
                depo_quotes=quotes.depo, irs_quotes=quotes.irs,
                pricer=lambda estr, euribor: product.pv_eur(Market(estr, euribor, quotes.cube)),
                interpolation=quotes.interpolation)


def risk_summary(product: Product, quotes: MarketQuotes) -> RiskSummary:
    market = quotes.market()
    pv = product.pv_eur(market)
    vega = correlation = None
    if quotes.cube is not None:
        bumped_vol = replace(market, cube=bumped_cube(quotes.cube, 1e-4))
        vega = float(product.pv_eur(bumped_vol) - pv)
    if isinstance(product, Steepener):
        step = 0.01 if product.rho <= 0.99 else -0.01
        bumped = product.with_rho(product.rho + step).pv_eur(market)
        correlation = float(bumped - pv) * (1.0 if step > 0 else -1.0)
    dv01 = float(parallel_dv01(**_curve_args(product, quotes)))
    return RiskSummary(pv, dv01, vega, correlation)


def key_rate_ladder(product: Product, quotes: MarketQuotes) -> dict[tuple[str, str], float]:
    """EUR per +1 bp on each curve quote: {(family, tenor): dPV}. Slow (one
    curve build and one pricing per quote): tens of seconds for a steepener.

    Measured on a 0.1 bp move and scaled: a steepener has enough gamma to the
    last quote for a full 1 bp, one-sided, to put the total 4% off the DV01."""
    ladder = key_rate_dv01(**_curve_args(product, quotes), bump=1e-5)
    return {k: float(v) * 10.0 for k, v in ladder.items()}


def vega_ladder(product: Product, market: Market) -> dict[tuple[float, float], float]:
    """EUR per +1 bp ATM normal vol at each (expiry, tenor) node of the cube."""
    return vega_buckets(market.require_cube(),
                        lambda cube: product.pv_eur(replace(market, cube=cube)))
