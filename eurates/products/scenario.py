"""What-if: move the market, reprice the same trade."""
from __future__ import annotations

from dataclasses import dataclass, fields, replace

import numpy as np

from ..conventions.schedule import parse_tenor
from .cms import Steepener
from .market import MarketQuotes
from .risk import Product, bumped_cube

_YEARS = {"D": 1 / 365, "W": 7 / 365, "M": 1 / 12, "Y": 1.0}


@dataclass(frozen=True)
class Scenario:
    parallel_bp: float = 0.0      # every curve quote
    slope_bp: float = 0.0         # 30Y minus 2Y: half down at 2Y, half up at 30Y
    vol_bp: float = 0.0           # every ATM normal vol
    correlation_pts: float = 0.0  # 1 point = 0.01 of rho

    def quote_shift(self, tenor: str) -> float:
        n, unit = parse_tenor(tenor)
        weight = (float(np.clip(n * _YEARS[unit], 2.0, 30.0)) - 16.0) / 28.0
        return (self.parallel_bp + self.slope_bp * weight) * 1e-4

    def apply_to_quotes(self, quotes: MarketQuotes) -> MarketQuotes:
        moved = {name: {t: q + self.quote_shift(t) for t, q in getattr(quotes, name).items()}
                 for name in ("ois", "depo", "irs")}
        cube = quotes.cube
        if cube is not None and self.vol_bp:
            cube = bumped_cube(cube, self.vol_bp * 1e-4)
        return replace(quotes, cube=cube, **moved)

    def apply_to_trade(self, trade: Product) -> Product:
        if not (self.correlation_pts and isinstance(trade, Steepener)):
            return trade
        rho = trade.rho + self.correlation_pts * 0.01
        if not -1.0 <= rho <= 1.0:
            raise ValueError(f"correlation would reach {rho:.2f}, outside [-1, 1]")
        return trade.with_rho(rho)


def scenario_pv(trade: Product, quotes: MarketQuotes, scenario: Scenario) -> float:
    return float(scenario.apply_to_trade(trade).pv_eur(scenario.apply_to_quotes(quotes).market()))


def scenario_breakdown(trade: Product, quotes: MarketQuotes,
                       scenario: Scenario) -> dict[str, float]:
    """PV change in EUR from each move on its own, "cross" for what the moves
    add by happening together, and "total"."""
    base = scenario_pv(trade, quotes, Scenario())
    moves = {f.name: getattr(scenario, f.name) for f in fields(Scenario)}
    out = {name: scenario_pv(trade, quotes, Scenario(**{name: size})) - base if size else 0.0
           for name, size in moves.items()}
    active = sum(1 for size in moves.values() if size)
    alone = sum(out.values())
    total = scenario_pv(trade, quotes, scenario) - base if active > 1 else alone
    return {**out, "cross": total - alone, "total": total}
