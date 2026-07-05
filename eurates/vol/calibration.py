"""Smile calibration: fit shifted SABR to a strip of market normal vols.

Strategy (the market-standard nested calibration):

1. alpha is NOT a free parameter of the optimizer. For any (rho, nu) it is
   implied *exactly* from the quoted ATM vol by solving the ATM cubic
   (`alpha_from_atm`). The fitted smile therefore always passes through
   the ATM point -- the most liquid quote, and the one a trader will check
   first.
2. The optimizer searches (rho, nu) only, reparametrised as
       rho = tanh(x1)   in (-1, 1),
       nu  = exp(x2)    in (0, inf),
   so the least-squares problem is unconstrained and well-behaved.
3. Residuals are (model - market) vols in basis points across the strike
   strip: what we minimise is literally "bp of vol misfit".
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.optimize import least_squares

from .sabr import alpha_from_atm, sabr_normal_vol


@dataclass(frozen=True)
class SABRParams:
    alpha: float
    beta: float
    rho: float
    nu: float
    shift: float
    forward: float
    expiry: float  # in years, ACT/365F

    def vol(self, strike: float) -> float:
        return sabr_normal_vol(
            self.forward, strike, self.expiry,
            self.alpha, self.beta, self.rho, self.nu, self.shift,
        )


@dataclass(frozen=True)
class SmileFit:
    params: SABRParams
    rmse_bp: float
    max_error_bp: float


def calibrate_smile(
    forward: float,
    expiry: float,
    strikes: np.ndarray,
    market_vols: np.ndarray,
    beta: float = 0.5,
    shift: float = 0.03,
) -> SmileFit:
    strikes = np.asarray(strikes, dtype=float)
    market_vols = np.asarray(market_vols, dtype=float)

    atm_idx = int(np.argmin(np.abs(strikes - forward)))
    atm_vol = float(market_vols[atm_idx])

    def unpack(x):
        return float(np.tanh(x[0])), float(np.exp(x[1]))

    def residuals(x):
        rho, nu = unpack(x)
        alpha = alpha_from_atm(atm_vol, forward, expiry, beta, rho, nu, shift)
        model = np.array(
            [sabr_normal_vol(forward, k, expiry, alpha, beta, rho, nu, shift) for k in strikes]
        )
        return (model - market_vols) * 1e4  # bp of vol

    x0 = np.array([np.arctanh(-0.2), np.log(0.5)])
    result = least_squares(residuals, x0, xtol=1e-15, ftol=1e-15, gtol=1e-15)

    rho, nu = unpack(result.x)
    alpha = alpha_from_atm(atm_vol, forward, expiry, beta, rho, nu, shift)
    errors = residuals(result.x)
    params = SABRParams(alpha, beta, rho, nu, shift, forward, expiry)
    return SmileFit(
        params=params,
        rmse_bp=float(np.sqrt(np.mean(errors**2))),
        max_error_bp=float(np.max(np.abs(errors))),
    )
