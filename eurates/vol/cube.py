"""The swaption volatility cube.

A "cube" = vol(expiry, tenor, strike). We store one calibrated SABRParams
per (expiry, tenor) grid node and, when queried between nodes, we
interpolate *the SABR parameters* (alpha, rho, nu -- and the forward)
bilinearly in (expiry, tenor), then evaluate the Hagan formula.

Why interpolate parameters rather than vols?

- Interpolating vols strike-by-strike can create smiles that are not
  attainable by any diffusion (calendar/butterfly arbitrage between the
  interpolated points).
- Interpolating parameters guarantees that EVERY (expiry, tenor) exposes a
  full, internally consistent SABR smile -- exactly what the CMS
  replication of milestone 3 needs: it will ask for vols on a continuum of
  strikes far away from the quoted ones.
"""
from __future__ import annotations

import numpy as np

from .calibration import SABRParams


def _bracket(grid: np.ndarray, x: float) -> tuple[int, int, float]:
    """Indices (i, j) and weight w such that value = (1-w)*v[i] + w*v[j],
    with flat extrapolation outside the grid."""
    if x <= grid[0]:
        return 0, 0, 0.0
    if x >= grid[-1]:
        return len(grid) - 1, len(grid) - 1, 0.0
    j = int(np.searchsorted(grid, x))
    i = j - 1
    w = (x - grid[i]) / (grid[j] - grid[i])
    return i, j, w


class VolCube:
    def __init__(
        self,
        expiries: np.ndarray,          # in years
        tenors: np.ndarray,            # in years
        params_grid: list[list[SABRParams]],  # [i_expiry][j_tenor]
    ):
        self.expiries = np.asarray(expiries, dtype=float)
        self.tenors = np.asarray(tenors, dtype=float)
        self.grid = params_grid
        self.beta = params_grid[0][0].beta
        self.shift = params_grid[0][0].shift

    def _blend(self, field: str, expiry: float, tenor: float) -> float:
        i1, i2, wx = _bracket(self.expiries, expiry)
        j1, j2, wy = _bracket(self.tenors, tenor)
        g = self.grid
        v11 = getattr(g[i1][j1], field)
        v21 = getattr(g[i2][j1], field)
        v12 = getattr(g[i1][j2], field)
        v22 = getattr(g[i2][j2], field)
        return (
            (1 - wx) * (1 - wy) * v11
            + wx * (1 - wy) * v21
            + (1 - wx) * wy * v12
            + wx * wy * v22
        )

    def params_at(self, expiry: float, tenor: float) -> SABRParams:
        """Effective SABR parameters at an arbitrary (expiry, tenor)."""
        return SABRParams(
            alpha=self._blend("alpha", expiry, tenor),
            beta=self.beta,
            rho=self._blend("rho", expiry, tenor),
            nu=self._blend("nu", expiry, tenor),
            shift=self.shift,
            forward=self._blend("forward", expiry, tenor),
            expiry=expiry,
        )

    def vol(self, expiry: float, tenor: float, strike: float) -> float:
        return self.params_at(expiry, tenor).vol(strike)

    def atm_vol(self, expiry: float, tenor: float) -> float:
        p = self.params_at(expiry, tenor)
        return p.vol(p.forward)
