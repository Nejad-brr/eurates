"""The swaption volatility cube.

A "cube" = vol(expiry, tenor, strike). We store one calibrated SABRParams
per (expiry, tenor) grid node and, when queried between nodes, we
interpolate the ATM normal vol, rho and nu bilinearly in (expiry, tenor),
re-imply alpha at the TRUE forward, then evaluate the Hagan formula.

The forward is never interpolated: it is a curve quantity, and blending it
between nodes misses the curve by several bp. Off a node the caller must
supply it. Outside the calibrated grid there is no information at all, so
the cube refuses (`OutsideCalibratedDomain`) rather than extrapolate.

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
from .sabr import alpha_from_atm

_NODE_TOL = 1e-9  # years


class OutsideCalibratedDomain(ValueError):
    """The requested (expiry, tenor) lies outside the calibrated vol grid."""


def _bracket(grid: np.ndarray, x: float) -> tuple[int, int, float]:
    """Indices (i, j) and weight w such that value = (1-w)*v[i] + w*v[j].
    x must lie inside the grid (see `VolCube.check_domain`)."""
    k = int(np.argmin(np.abs(grid - x)))
    if abs(grid[k] - x) <= _NODE_TOL:
        return k, k, 0.0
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

        self._atm = [[p.vol(p.forward) for p in row] for row in params_grid]

    def check_domain(self, expiry: float, tenor: float) -> None:
        """Raise OutsideCalibratedDomain unless (expiry, tenor) is in the grid."""
        for name, x, g in (("expiry", expiry, self.expiries), ("tenor", tenor, self.tenors)):
            if not g[0] - _NODE_TOL <= x <= g[-1] + _NODE_TOL:
                raise OutsideCalibratedDomain(
                    f"{name} {x:.4g}y is outside the calibrated range "
                    f"[{g[0]:.4g}y, {g[-1]:.4g}y]"
                )

    def _blend(self, values: list[list[float]], expiry: float, tenor: float) -> float:
        i1, i2, wx = _bracket(self.expiries, expiry)
        j1, j2, wy = _bracket(self.tenors, tenor)
        v11, v21 = values[i1][j1], values[i2][j1]
        v12, v22 = values[i1][j2], values[i2][j2]
        return (
            (1 - wx) * (1 - wy) * v11
            + wx * (1 - wy) * v21
            + (1 - wx) * wy * v12
            + wx * wy * v22
        )

    def params_at(self, expiry: float, tenor: float,
                  forward: float | None = None) -> SABRParams:
        """Effective SABR parameters at (expiry, tenor).

        `forward` is the forward swap rate read off the curves. It may be
        omitted only at a grid node, where the calibrated forward is known.
        """
        self.check_domain(expiry, tenor)
        i1, i2, _ = _bracket(self.expiries, expiry)
        j1, j2, _ = _bracket(self.tenors, tenor)
        if i1 == i2 and j1 == j2:
            node = self.grid[i1][j1]
            if forward is None or abs(forward - node.forward) < 1e-12:
                return node
        elif forward is None:
            raise ValueError(
                f"({expiry:.4g}y, {tenor:.4g}y) is not a grid node: pass the forward "
                "swap rate from the curves (it must not be interpolated)"
            )
        rho = self._blend([[p.rho for p in row] for row in self.grid], expiry, tenor)
        nu = self._blend([[p.nu for p in row] for row in self.grid], expiry, tenor)
        atm = self._blend(self._atm, expiry, tenor)
        alpha = alpha_from_atm(atm, forward, expiry, self.beta, rho, nu, self.shift)
        return SABRParams(alpha, self.beta, rho, nu, self.shift, forward, expiry)

    def vol(self, expiry: float, tenor: float, strike: float,
            forward: float | None = None) -> float:
        return self.params_at(expiry, tenor, forward).vol(strike)

    def atm_vol(self, expiry: float, tenor: float) -> float:
        """ATM normal vol (interpolated directly: needs no forward)."""
        self.check_domain(expiry, tenor)
        return self._blend(self._atm, expiry, tenor)
