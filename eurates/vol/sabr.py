"""Shifted SABR under Hagan's normal-vol approximation.

Dynamics (under the annuity measure of the underlying swap), applied to the
*shifted* forward F + s so that negative rates remain admissible:

    d(F + s) = alpha (F + s)^beta dW_1
    d alpha  = nu alpha dW_2,          d<W_1, W_2> = rho dt

Parameter roles (the mental model to have in interviews):

- alpha : overall level of volatility (pins the ATM vol);
- beta  : the "backbone" -- how ATM vol moves when the forward moves.
          beta is statistically unidentifiable from a single smile
          (a change in beta can be almost perfectly compensated by rho),
          so the market convention is to FIX it (we use beta = 0.5);
- rho   : spot/vol correlation -> skew (rho < 0: higher vol for lower rates);
- nu    : vol-of-vol -> smile curvature (the "wings");
- s     : shift, extends the domain to F > -s (we use s = 3%).

The function below implements Hagan et al. (2002) eq. (A.30a): the
asymptotic expansion of the *normal* implied vol. It is accurate for
moderate expiries/vol-of-vol but is known to (a) lose precision for very
long expiries or large nu, and (b) admit arbitrage (negative density) in
the far wings -- the classic criticism addressed by later literature
(Obloj corrections, Doust, Antonov's exact zero-correlation SABR).
Knowing the limits of the formula matters as much as knowing the formula.
"""
from __future__ import annotations

import math

import numpy as np


def sabr_normal_vol(
    forward: float,
    strike: float,
    expiry: float,
    alpha: float,
    beta: float,
    rho: float,
    nu: float,
    shift: float = 0.0,
) -> float:
    """Hagan normal (Bachelier) implied vol for shifted SABR."""
    Fs = forward + shift
    Ks = strike + shift
    if Fs <= 0.0 or Ks <= 0.0:
        raise ValueError(
            f"shifted forward/strike must be positive (F+s={Fs:.6f}, K+s={Ks:.6f}); "
            "increase the shift"
        )

    FK = Fs * Ks
    L = math.log(Fs / Ks)
    L2 = L * L
    omb = 1.0 - beta

    # strike-dependence factor
    num = 1.0 + L2 / 24.0 + L2 * L2 / 1920.0
    den = 1.0 + omb**2 * L2 / 24.0 + omb**4 * L2 * L2 / 1920.0
    A = FK ** (beta / 2.0) * num / den

    # first-order-in-T correction
    C = 1.0 + (
        beta * (beta - 2.0) / 24.0 * alpha**2 / FK ** (1.0 - beta)
        + rho * beta * nu * alpha / (4.0 * FK ** ((1.0 - beta) / 2.0))
        + (2.0 - 3.0 * rho**2) / 24.0 * nu**2
    ) * expiry

    # zeta / x_hat(zeta): the stochastic-vol "distance" factor
    zeta = (nu / alpha) * FK ** (omb / 2.0) * L
    if abs(zeta) < 1e-8:
        ratio = 1.0 - 0.5 * rho * zeta  # series expansion near ATM
    else:
        xhat = math.log(
            (math.sqrt(1.0 - 2.0 * rho * zeta + zeta * zeta) + zeta - rho) / (1.0 - rho)
        )
        ratio = zeta / xhat

    return alpha * A * ratio * C


def alpha_from_atm(
    atm_vol: float,
    forward: float,
    expiry: float,
    beta: float,
    rho: float,
    nu: float,
    shift: float = 0.0,
) -> float:
    """Invert the ATM equation for alpha.

    At K = F the Hagan formula collapses to

        sigma_ATM = alpha Fs^beta [1 + (b(b-2)/24 alpha^2 Fs^(2b-2)
                     + rho b nu alpha /(4 Fs^(1-b)) + (2-3rho^2)/24 nu^2) T]

    which is a CUBIC in alpha: we solve it exactly (np.roots) and keep the
    smallest positive real root. This is the standard "ATM-exact"
    calibration trick (West 2005): it guarantees the calibrated smile
    passes exactly through the most liquid point of the market.
    """
    Fs = forward + shift
    c3 = beta * (beta - 2.0) * expiry / 24.0 * Fs ** (3.0 * beta - 2.0)
    c2 = rho * beta * nu * expiry / 4.0 * Fs ** (2.0 * beta - 1.0)
    c1 = (1.0 + (2.0 - 3.0 * rho**2) * nu**2 * expiry / 24.0) * Fs**beta
    roots = np.roots([c3, c2, c1, -atm_vol])
    candidates = [r.real for r in roots if abs(r.imag) < 1e-10 and r.real > 0.0]
    if not candidates:
        raise ValueError("no positive real root for alpha (check inputs)")
    return min(candidates)
