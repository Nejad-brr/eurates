"""What a trade needs in order to be priced.

`Market` is a priced state (two curves, a vol cube). `MarketQuotes` is what
produced it: the par quotes a trader can move. Risk bumps the quotes and
rebuilds the curves, so the two are kept apart.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from ..curves.curve import Curve
from ..curves.market import build_eur_market
from ..vol.cube import VolCube


@dataclass(frozen=True)
class Market:
    estr: Curve                   # discounts every cash flow
    euribor: Curve                # projects Euribor 6M
    cube: VolCube | None = None   # only needed by products with optionality or CMS

    @property
    def valuation_date(self) -> date:
        return self.estr.valuation_date

    def require_cube(self) -> VolCube:
        if self.cube is None:
            raise ValueError("this product needs a swaption vol cube and the market has none")
        return self.cube


@dataclass(frozen=True)
class MarketQuotes:
    """Par quotes in decimal, keyed by tenor, and the vol cube."""

    valuation_date: date
    ois: dict[str, float]
    depo: dict[str, float]
    irs: dict[str, float]
    cube: VolCube | None = None
    interpolation: str = "log_linear"

    def market(self) -> Market:
        estr, euribor = build_eur_market(
            self.valuation_date, self.ois, self.depo, self.irs, self.interpolation)
        return Market(estr, euribor, self.cube)


def sample_quotes() -> MarketQuotes:
    """The synthetic market of `eurates.data.synthetic`, as quotes."""
    from ..data import synthetic as s

    cube, *_ = s.sample_swaption_market()
    return MarketQuotes(s.SAMPLE_VALUATION_DATE, dict(s.SAMPLE_ESTR_OIS),
                        dict(s.SAMPLE_EURIBOR6M_DEPOSIT), dict(s.SAMPLE_EURIBOR6M_IRS), cube)
