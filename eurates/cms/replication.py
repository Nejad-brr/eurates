"""Static replication of European payoffs by portfolios of swaptions.

The mathematical fact (Carr-Madan / Breeden-Litzenberger): any European
payoff f(S_T) can be written as cash + a forward + a continuum of calls
and puts. We use its *discrete*, desk-friendly form: approximate f by a
piecewise-linear function with kinks on a strike mesh {x_j}. A kink of
slope-change w at strike x IS a position of w swaptions struck at x:

    f_PL(S) = f(F) + s_R (S-F)^+ - s_L (F-S)^+
              + sum_{x_j > F} w_j (S - x_j)^+  + sum_{x_j < F} w_j (x_j - S)^+

with s_R, s_L the slopes just right/left of the forward and
w_j = slope(right of x_j) - slope(left of x_j). Taking annuity-measure
expectations (E^A[S] = F kills the linear term through the ATM call/put):

    E^A[f(S)] = f(F) + s_R c(F) - s_L p(F) + sum w_j c(x_j) + sum w_j p(x_j)

where c(x), p(x) are UNDISCOUNTED Bachelier payer/receiver prices with the
SABR vol at strike x. Two things to appreciate:

1. The weights w_j are literally the notionals of the hedge portfolio a
   desk would put on: replication = hedge recipe, not just a formula.
2. Only *values* of f on the mesh are needed -- no derivatives of f. The
   convergence is O(mesh^2) for smooth f.

Truncation: the mesh runs over (kmin, kmax). kmin sits just above -shift
(the SABR domain boundary, where the Hagan wing is least trustworthy
anyway -- see course notes on wing arbitrage) and kmax several standard
deviations above the forward. Both are explicit, documented parameters:
the CMS adjustment is wing-sensitive and the truncation IS a modelling
choice, not a numerical detail.
"""
from __future__ import annotations

from functools import lru_cache
from typing import Callable

import numpy as np

from ..vol import bachelier
from ..vol.calibration import SABRParams


def default_mesh(params: SABRParams, n_left: int = 400, n_right: int = 1200,
                 n_stdev: float = 8.0) -> np.ndarray:
    """Strike mesh (kmin, ..., F, ..., kmax) with F exactly on a node."""
    atm_vol = params.vol(params.forward)
    width = n_stdev * atm_vol * np.sqrt(params.expiry)
    kmin = max(-params.shift + 1e-4, params.forward - width)
    kmax = params.forward + width
    left = np.linspace(kmin, params.forward, n_left, endpoint=False)
    right = np.linspace(params.forward, kmax, n_right)
    return np.concatenate([left, right])


@lru_cache(maxsize=256)
def _default_mesh_prices(params: SABRParams) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(mesh, calls, puts) on the default mesh. SABRParams is frozen, so the
    result is cached: one smile is replicated against many payoffs."""
    x = default_mesh(params)
    calls, puts = _otm_prices(params, x)
    for a in (x, calls, puts):
        a.setflags(write=False)
    return x, calls, puts


def _otm_prices(params: SABRParams, x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    F, T = params.forward, params.expiry
    vols = [params.vol(k) for k in x]
    calls = np.array([bachelier.price(F, k, T, v, 1.0, True) for k, v in zip(x, vols)])
    puts = np.array([bachelier.price(F, k, T, v, 1.0, False) for k, v in zip(x, vols)])
    return calls, puts


def replicate(
    payoff: Callable[[np.ndarray], np.ndarray],
    params: SABRParams,
    mesh: np.ndarray | None = None,
) -> float:
    """E^A[payoff(S_T)] by piecewise-linear static replication on the smile."""
    if mesh is None:
        x, calls, puts = _default_mesh_prices(params)
    else:
        x = np.asarray(mesh, dtype=float)
        calls, puts = _otm_prices(params, x)
    F = params.forward
    m = int(np.argmin(np.abs(x - F)))  # forward node

    f = np.asarray(payoff(x), dtype=float)
    slopes = np.diff(f) / np.diff(x)           # slope on each interval
    kink = np.diff(slopes)                     # slope change at interior nodes x[1:-1]

    value = f[m]
    value += slopes[m] * calls[m] - slopes[m - 1] * puts[m]   # kink at the forward
    for j in range(1, len(x) - 1):
        if j == m:
            continue
        value += kink[j - 1] * (calls[j] if x[j] > F else puts[j])
    return float(value)
