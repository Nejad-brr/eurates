"""CMS convexity adjustment by static replication (+ Hagan's quick formula).

THE PROBLEM. A CMS coupon pays the swap rate S(T) observed at fixing T,
at a single payment date Tp -- NOT through the swap's own annuity. Its
value is P(0,Tp) E^{Tp}[S(T)] under the Tp-forward measure, but the smile
lives under the ANNUITY measure Q^A (where S is a martingale, E^A[S] = F).
The two measures differ, so E^{Tp}[S] != F: the difference is the
*convexity adjustment*, and it is pure measure-change mathematics.

THE MAPPING. The Radon-Nikodym density is proportional to
P(T,Tp)/A(T). The market-standard trick (Hagan 2003, "terminal swap rate"
models) approximates this ratio as a deterministic function G(S) of the
swap rate alone, using flat-curve bond math:

    G(S) = (1+S)^(-delta) / sum_{i=1..n} (1+S)^(-i)

(annual fixed leg, payment delay delta). G is INCREASING in S: when rates
rise, the annuity loses more value than the single payment -- so the
Tp-measure overweights high-S states, and the CMS rate exceeds the
forward. That is the sign and the mechanism of the adjustment.

THE FORMULA. With the normalized change of measure,

    E^{Tp}[S] = E^A[S G(S)] / E^A[G(S)]

and both expectations are computed by static replication on the FULL SABR
smile: the CMS adjustment is a smile-weighted quantity, dominated by the
wings -- which is exactly why milestone 2 had to produce arbitrage-aware
vols at all strikes.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from ..vol.calibration import SABRParams
from .replication import replicate


@dataclass(frozen=True)
class AnnuityMapping:
    """Flat-curve ('bond math') annuity mapping G(S) = P(S)/A(S)."""

    n_payments: int        # swap tenor in years (annual fixed leg)
    payment_delay: float   # Tp - T, in years (0 = paid at fixing)

    def annuity(self, s):
        s = np.asarray(s, dtype=float)
        return sum((1.0 + s) ** (-i) for i in range(1, self.n_payments + 1))

    def bond(self, s):
        s = np.asarray(s, dtype=float)
        return (1.0 + s) ** (-self.payment_delay)

    def __call__(self, s):
        return self.bond(s) / self.annuity(s)


def cms_rate(params: SABRParams, mapping: AnnuityMapping) -> float:
    """E^{Tp}[S(T)]: the CMS (convexity-adjusted) rate."""
    num = replicate(lambda s: s * mapping(s), params)
    den = replicate(lambda s: mapping(s), params)
    return num / den


def convexity_adjustment(params: SABRParams, mapping: AnnuityMapping) -> float:
    return cms_rate(params, mapping) - params.forward


def cms_caplet_expectation(
    params: SABRParams, mapping: AnnuityMapping, strike: float
) -> float:
    """E^{Tp}[(S(T) - K)^+]. Multiply by P(0,Tp) * accrual for a price."""
    num = replicate(lambda s: np.maximum(s - strike, 0.0) * mapping(s), params)
    den = replicate(lambda s: mapping(s), params)
    return num / den


def convexity_adjustment_hagan(params: SABRParams, mapping: AnnuityMapping) -> float:
    """Hagan's back-of-the-envelope formula: linearize G around F,

        CA ~= (G'(F)/G(F)) * sigma_ATM^2 * T

    (normal vol version). No smile, no wings: comparing it to the full
    replication isolates the *smile contribution* to the adjustment.
    """
    F, T = params.forward, params.expiry
    h = 1e-6
    dlogG = (np.log(mapping(F + h)) - np.log(mapping(F - h))) / (2 * h)
    sigma_atm = params.vol(F)
    return float(dlogG * sigma_atm**2 * T)
