"""Vega buckets on the swaption cube.

Vega is bucketed the way the vol market is organised: per (expiry, tenor)
node of the cube. For each node we shift the ATM vol by +1 bp, re-imply
alpha from the bumped ATM (keeping rho, nu -- i.e. we shift the smile
LEVEL, not its shape), rebuild the cube, and reprice. The bucket map
tells the trader WHERE on the cube the position lives -- e.g. a 5Y-expiry
CMS 30Y-2Y steepener shows up in the (5Y, 30Y) and (5Y, 2Y) buckets and
essentially nowhere else.
"""
from __future__ import annotations

from typing import Callable

from ..vol.calibration import SABRParams
from ..vol.cube import VolCube
from ..vol.sabr import alpha_from_atm

CubePricer = Callable[[VolCube], float]


def _with_atm_bump(p: SABRParams, bump: float) -> SABRParams:
    atm = p.vol(p.forward)
    new_alpha = alpha_from_atm(atm + bump, p.forward, p.expiry, p.beta, p.rho,
                               p.nu, p.shift)
    return SABRParams(new_alpha, p.beta, p.rho, p.nu, p.shift, p.forward, p.expiry)


def vega_buckets(cube: VolCube, pricer: CubePricer, bump: float = 1e-4
                 ) -> dict[tuple[float, float], float]:
    """Price change per +1 bp ATM normal vol bump, node by node."""
    base = pricer(cube)
    buckets: dict[tuple[float, float], float] = {}
    for i, expiry in enumerate(cube.expiries):
        for j, tenor in enumerate(cube.tenors):
            grid = [row[:] for row in cube.grid]
            grid[i][j] = _with_atm_bump(grid[i][j], bump)
            bumped = VolCube(cube.expiries, cube.tenors, grid)
            buckets[(float(expiry), float(tenor))] = pricer(bumped) - base
    return buckets
