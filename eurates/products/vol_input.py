"""A swaption vol cube from a grid the user types in.

No free source gives a usable EUR vol surface, so ATM normal vols (and, if
known, the SABR rho and nu that shape the smile) are inputs. Forwards come
from the curves in force, never from the grid.
"""
from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np

from ..data import synthetic as s
from ..instruments.swaption import make_swaption
from ..vol.calibration import SABRParams
from ..vol.cube import VolCube
from ..vol.sabr import alpha_from_atm
from .market import MarketQuotes
from .vanilla import whole_years


@dataclass(frozen=True)
class VolGrid:
    """One row per expiry ("5Y"), one column per swap tenor ("30Y")."""

    expiries: tuple[str, ...]
    tenors: tuple[str, ...]
    atm_bp: np.ndarray      # normal vol, bp per year
    rho: np.ndarray         # SABR spot/vol correlation (skew)
    nu: np.ndarray          # SABR vol of vol (wings)

    def check(self) -> None:
        shape = (len(self.expiries), len(self.tenors))
        rules = {"atm_bp": (5.0, 500.0), "rho": (-0.99, 0.99), "nu": (0.0, 5.0)}
        for name, (low, high) in rules.items():
            values = np.asarray(getattr(self, name), dtype=float)
            if values.shape != shape:
                raise ValueError(f"{name}: expected {shape[0]} x {shape[1]} values")
            if not np.all((values >= low) & (values <= high)):  # also catches blanks (NaN)
                raise ValueError(f"{name}: every value must lie in [{low:g}, {high:g}]")


def sample_vol_grid() -> VolGrid:
    """The synthetic vols of `eurates.data.synthetic`, as a grid."""
    cube, *_ = s.sample_swaption_market()

    def table(f):
        return np.array([[f(p) for p in row] for row in cube.grid])

    return VolGrid(tuple(s.SAMPLE_EXPIRY_TENORS), tuple(s.SAMPLE_SWAP_TENORS),
                   table(lambda p: p.vol(p.forward) * 1e4), table(lambda p: p.rho),
                   table(lambda p: p.nu))


def with_vols(quotes: MarketQuotes, grid: VolGrid) -> MarketQuotes:
    """`quotes` with a cube that hits every ATM vol of `grid` on its curves."""
    grid.check()
    market = quotes.market()
    times, nodes = [], []
    for i, expiry in enumerate(grid.expiries):
        row = []
        for j, tenor in enumerate(grid.tenors):
            swaption = make_swaption(quotes.valuation_date, expiry, tenor, strike=0.0)
            t = swaption.expiry_time(market.estr)
            forward = swaption.forward(market.euribor, market.estr)
            rho, nu = float(grid.rho[i][j]), max(float(grid.nu[i][j]), 1e-6)
            alpha = alpha_from_atm(float(grid.atm_bp[i][j]) * 1e-4, forward, t, s.SABR_BETA,
                                   rho, nu, s.SABR_SHIFT)
            row.append(SABRParams(alpha, s.SABR_BETA, rho, nu, s.SABR_SHIFT, forward, t))
        times.append(t)
        nodes.append(row)
    tenors = np.array([float(whole_years(t)) for t in grid.tenors])
    return replace(quotes, cube=VolCube(np.array(times), tenors, nodes))
