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

2. GAUSSIAN COPULA with smile-consistent marginals. Each marginal law is
   extracted from its SABR smile by Breeden-Litzenberger, moved from the
   annuity measure to the payment measure by the SAME weight G(S) that
   gives the CMS rate (convexity module), and the two are coupled by a
   Gaussian copula with parameter rho. This keeps the skew/wings of each
   rate -- which matter, because a steepener struck near zero lives in the
   joint tail -- while confining all dependence into a single number.

   Merely shifting the annuity-measure law to the CMS mean is NOT enough:
   it gets E[S] right and every caplet wrong, because G(S) moves mass to
   the right wing instead of translating the whole law.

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
from scipy.special import ndtr, ndtri

from ..vol import bachelier
from ..vol.calibration import SABRParams
from .convexity import AnnuityMapping, cms_rate
from .replication import _default_mesh_prices


def spread_option_normal(
    fwd1: float, fwd2: float, sigma1: float, sigma2: float,
    rho: float, strike: float, expiry: float, payer: bool = True,
) -> float:
    """Bivariate-normal spread caplet, undiscounted. fwd_i should be the
    CMS-adjusted forwards when pricing CMS spreads."""
    spread_vol = math.sqrt(max(sigma1**2 + sigma2**2 - 2 * rho * sigma1 * sigma2, 1e-16))
    return bachelier.price(fwd1 - fwd2, strike, expiry, spread_vol, 1.0, payer)


def _convex_masses(x: np.ndarray, calls: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Strikes and slopes of the lower convex envelope of the call prices.

    Convexity in strike IS absence of butterfly arbitrage. The Hagan formula
    breaks it at low strikes and long expiries; the envelope is the closest
    arbitrage-free price curve from below."""
    hull = [0]
    for i in range(1, len(x)):
        while len(hull) > 1:
            a, b = hull[-2], hull[-1]
            if (calls[b] - calls[a]) * (x[i] - x[b]) < (calls[i] - calls[b]) * (x[b] - x[a]):
                break
            hull.pop()
        hull.append(i)
    xh, ch = x[hull], calls[hull]
    return xh, np.clip(np.diff(ch) / np.diff(xh), -1.0, 0.0)


class SmileMarginal:
    """Law of the swap rate S(T) implied by its SABR smile.

    Without `mapping`: the annuity-measure law, of mean F. With `mapping`:
    the payment-measure (CMS) law, i.e. the annuity law reweighted by G(S),
    of mean `cms_rate(params, mapping)`.

    The law is discrete, one atom per strike of the replication mesh. The
    mass beyond the last strike sits at its own conditional mean, so the
    law reprices every call on the mesh. Diagnostics:

    - `boundary_mass`: annuity-measure probability at or below the lowest strike;
    - `arbitrage_error`: largest call-price change made by the convex repair;
    - `residual_shift`: final translation onto the replicated mean. It is
      only the footprint of the repair and should be a fraction of a bp.
    """

    def __init__(self, params: SABRParams, mapping: AnnuityMapping | None = None):
        x, calls, puts = _default_mesh_prices(params)
        xh, slopes = _convex_masses(x, calls)
        self.arbitrage_error = float(np.max(calls - np.interp(x, xh, np.interp(xh, x, calls))))

        cdf = np.concatenate([1.0 + slopes, [1.0]])   # P(S <= node), top mass included
        probs = np.diff(cdf, prepend=0.0)
        self.boundary_mass = float(probs[0])
        nodes = xh.copy()
        if probs[0] > 1e-12:
            nodes[0] -= puts[0] / probs[0]
        if probs[-1] > 1e-12:
            nodes[-1] += calls[-1] / probs[-1]

        target = params.forward
        if mapping is not None:
            probs = probs * mapping(nodes)
            probs = probs / probs.sum()
            target = cms_rate(params, mapping)
        self.probs = probs
        self.mean = float(target)
        self.residual_shift = float(target - probs @ nodes)
        self.nodes = nodes + self.residual_shift
        self.cdf_values = np.minimum(np.cumsum(probs), 1.0)

    def quantile(self, u):
        """Quantile function of the discrete law (a step function)."""
        i = np.searchsorted(self.cdf_values, np.asarray(u, dtype=float))
        return self.nodes[np.minimum(i, len(self.nodes) - 1)]

    def call(self, strike: float) -> float:
        """E[(S - K)^+] under this law."""
        return float(self.probs @ np.maximum(self.nodes - strike, 0.0))


def spread_option_copula(
    marginal1: SmileMarginal, marginal2: SmileMarginal,
    rho: float, strike: float, n_quad: int = 200, payer: bool = True,
) -> float:
    """E[(S1 - S2 - K)^+] under a Gaussian copula.

    Conditionally on Z2 the call on S1 is the integral of its survival
    function, which is exact on a discrete law:

        E[(S1 - k)^+ | Z2] = int_k^inf Phi((rho Z2 - z1(x)) / sqrt(1-rho^2)) dx

    Only the outer integral in Z2 is numerical. (A 2D Gauss-Hermite grid
    across the payoff kink converges far too slowly at high rho.)
    """
    if not -1.0 <= rho <= 1.0:
        raise ValueError(f"rho must lie in [-1, 1], got {rho}")
    if not payer:  # parity on the same law
        call = spread_option_copula(marginal1, marginal2, rho, strike, n_quad)
        return call - (marginal1.mean - marginal2.mean - strike)

    # Cells in Z2: a uniform grid refined at every jump of S2, so S2 is exactly
    # constant in each cell. A plain grid would leave noise as large as a DV01.
    jumps = ndtri(marginal2.cdf_values[:-1])
    edges = np.union1d(np.linspace(-8.0, 8.0, n_quad + 1), jumps[np.abs(jumps) < 8.0])
    w = np.diff(ndtr(edges))
    keep = w > 1e-14
    left, right, w = edges[:-1][keep], edges[1:][keep], w[keep]
    density = np.exp(-0.5 * np.square([left, right])) / math.sqrt(2.0 * math.pi)
    z2 = np.clip((density[0] - density[1]) / w, left, right)  # conditional mean of Z2
    s2 = marginal2.quantile(ndtr(0.5 * (left + right)))

    x = marginal1.nodes
    z1 = ndtri(marginal1.cdf_values[:-1])
    root = math.sqrt(max(1.0 - rho**2, 1e-12))
    survival = ndtr((rho * z2[:, None] - z1[None, :]) / root)
    cells = survival * np.diff(x)[None, :]
    # call(x_j | z2) = area to the right of node j
    tail = np.zeros((len(z2), len(x)))
    tail[:, :-1] = np.cumsum(cells[:, ::-1], axis=1)[:, ::-1]

    k = s2 + strike
    j = np.clip(np.searchsorted(x, k, side="right") - 1, 0, len(x) - 2)
    rows = np.arange(len(z2))
    # linear inside a cell; below the lowest node the call is intrinsic + E[S1|z2]
    slope = survival[rows, j]
    value = tail[rows, j] - slope * (k - x[j])
    value = np.where(k < x[0], tail[:, 0] + (x[0] - k), value)
    value = np.where(k > x[-1], 0.0, value)
    return float(w @ value)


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

    Undiscounted expectation of ONE coupon rate, not the PV of a note.

    Decomposition (call-spread on the spread):
        coupon = floor + L * [ C(floor/L) - C(cap/L) ]
    -- the client is long a spread caplet at the floor strike, short one
    at the cap strike. Two calls to the copula pricer, done.
    """
    if not leverage > 0.0:
        raise ValueError(f"leverage must be > 0, got {leverage}")
    if not floor <= cap:
        raise ValueError(f"floor ({floor}) must not exceed cap ({cap})")
    c_low = spread_option_copula(marginal1, marginal2, rho, floor / leverage)
    c_high = spread_option_copula(marginal1, marginal2, rho, cap / leverage)
    return floor + leverage * (c_low - c_high)
