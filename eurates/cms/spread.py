"""CMS spread options: the pricing engine of the 30Y-2Y steepener.

A spread caplet pays (S_long(T) - S_short(T) - K)^+ at Tp. Marginally,
each CMS rate is fully described by its smile (milestone 2) and its
convexity-adjusted forward (convexity module). What the vanilla market
does NOT give us is the JOINT law: the dependence between the two rates
is the genuinely new parameter of this product, and the market convention
is to quote it as a correlation. Two pricers, in increasing realism:

1. BIVARIATE NORMAL ("the desk quick quote"). Each rate is Gaussian with
   its ATM normal vol; the spread is then itself Gaussian with

       sigma_spread^2 = s1^2 + s2^2 - 2 rho s1 s2

   and the caplet is a one-line Bachelier price on the spread. Instant,
   and exact if the world were smile-less.

2. GAUSSIAN COPULA with smile-consistent marginals. Each marginal CDF is
   extracted from its SABR smile by Breeden-Litzenberger
   (F_S(x) = 1 + dC/dx), location-shifted to the CMS-adjusted mean, and
   the two are coupled by a Gaussian copula with parameter rho. Priced by
   2D Gauss-Hermite quadrature. This keeps the skew/wings of each rate --
   which matter, because a steepener struck near zero lives in the joint
   tail -- while confining all dependence into a single number.

Known criticism to be able to voice: the Gaussian copula has no tail
dependence and a single rho cannot fit spread options at all strikes
(there is a "correlation smile", exactly like the CDO correlation smile
of 2008 fame). rho is therefore best read as an IMPLIED, strike-level
quoting device -- hence `implied_correlation`.
"""
from __future__ import annotations

import math

import numpy as np
from scipy.optimize import brentq
from scipy.stats import norm

from ..vol import bachelier
from ..vol.calibration import SABRParams


def spread_option_normal(
    fwd1: float, fwd2: float, sigma1: float, sigma2: float,
    rho: float, strike: float, expiry: float, payer: bool = True,
) -> float:
    """Bivariate-normal spread caplet, undiscounted. fwd_i should be the
    CMS-adjusted forwards when pricing CMS spreads."""
    spread_vol = math.sqrt(max(sigma1**2 + sigma2**2 - 2 * rho * sigma1 * sigma2, 1e-16))
    return bachelier.price(fwd1 - fwd2, strike, expiry, spread_vol, 1.0, payer)


class SmileMarginal:
    """Distribution of S(T) implied by a SABR smile (Breeden-Litzenberger),
    optionally re-centred on the CMS-adjusted forward.

    F_S(x) = 1 + dC/dK: the CDF is the (shifted) slope of the call price
    in strike. We tabulate C on a strike grid, differentiate numerically,
    enforce monotonicity, and expose the quantile function -- which is all
    a copula needs.
    """

    def __init__(self, params: SABRParams, mean: float | None = None,
                 n: int = 2001, n_stdev: float = 8.0):
        F, T = params.forward, params.expiry
        atm = params.vol(F)
        lo = max(-params.shift + 1e-4, F - n_stdev * atm * math.sqrt(T))
        hi = F + n_stdev * atm * math.sqrt(T)
        self.grid = np.linspace(lo, hi, n)
        calls = np.array(
            [bachelier.price(F, k, T, params.vol(k), 1.0, True) for k in self.grid]
        )
        cdf = 1.0 + np.gradient(calls, self.grid)
        cdf = np.clip(cdf, 0.0, 1.0)
        self.cdf_values = np.maximum.accumulate(cdf)
        # Moment-match on the DISCRETIZED law (the one the copula will
        # actually sample): the raw BL mean can sit a few bp below the
        # forward because the shifted-SABR left tail piles mass near the
        # domain boundary (partly real absorption, partly the Hagan wing
        # artifact). Recentring on the measured mean makes the CMS-forward
        # calibration exact by construction.
        probs = np.diff(self.cdf_values)
        mids = 0.5 * (self.grid[1:] + self.grid[:-1])
        base_mean = (
            self.cdf_values[0] * self.grid[0]
            + float(probs @ mids)
            + (1.0 - self.cdf_values[-1]) * self.grid[-1]
        )
        self.shift_to_mean = 0.0 if mean is None else mean - base_mean

    def quantile(self, u):
        u = np.clip(np.asarray(u, dtype=float), self.cdf_values[0], self.cdf_values[-1])
        return np.interp(u, self.cdf_values, self.grid) + self.shift_to_mean


def spread_option_copula(
    marginal1: SmileMarginal, marginal2: SmileMarginal,
    rho: float, strike: float, n_quad: int = 64, payer: bool = True,
) -> float:
    """E[(S1 - S2 - K)^+] under a Gaussian copula, by 2D Gauss-Hermite."""
    z, w = np.polynomial.hermite_e.hermegauss(n_quad)
    w = w / math.sqrt(2.0 * math.pi)  # weights of a standard normal expectation

    # conditional structure: Z1 = rho Z2 + sqrt(1-rho^2) Z_perp
    z2 = z[:, None]                     # quadrature in Z2
    zp = z[None, :]                     # quadrature in the orthogonal factor
    z1 = rho * z2 + math.sqrt(max(1.0 - rho**2, 1e-16)) * zp

    s1 = marginal1.quantile(norm.cdf(z1))
    s2 = marginal2.quantile(norm.cdf(z2)) * np.ones_like(z1)
    payoff = np.maximum(s1 - s2 - strike, 0.0) if payer else np.maximum(strike - s1 + s2, 0.0)
    return float(w @ payoff @ w)


def implied_correlation(
    target: float, marginal1: SmileMarginal, marginal2: SmileMarginal,
    strike: float, payer: bool = True,
) -> float:
    """Back out the copula rho that reprices a given (undiscounted) premium."""
    f = lambda r: spread_option_copula(marginal1, marginal2, r, strike, payer=payer) - target
    return brentq(f, -0.999, 0.999, xtol=1e-10)


def capped_floored_spread_coupon(
    marginal1: SmileMarginal, marginal2: SmileMarginal,
    rho: float, leverage: float, floor: float, cap: float,
) -> float:
    """E[min(max(leverage * (S1 - S2), floor), cap)]: the steepener coupon.

    Decomposition (call-spread on the spread):
        coupon = floor + L * [ C(floor/L) - C(cap/L) ]
    -- the client is long a spread caplet at the floor strike, short one
    at the cap strike. Two calls to the copula pricer, done.
    """
    c_low = spread_option_copula(marginal1, marginal2, rho, floor / leverage)
    c_high = spread_option_copula(marginal1, marginal2, rho, cap / leverage)
    return floor + leverage * (c_low - c_high)
