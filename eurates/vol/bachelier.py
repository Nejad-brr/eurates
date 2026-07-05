"""Bachelier (normal) model for swaptions.

The EUR swaption market quotes *normal* implied volatilities (in bp/year).
Under the annuity measure the forward swap rate S is a martingale, and the
Bachelier model assumes

    dS = sigma_N dW        (arithmetic Brownian motion)

The undiscounted payer swaption value per unit annuity is

    B(F, K, T, s) = (F - K) Phi(d) + s sqrt(T) phi(d),   d = (F-K)/(s sqrt(T))

and the full price is  annuity * B.  Key facts:

- rates can go negative (unlike Black/lognormal): the natural model post-2015;
- sigma_N is in *rate units* (bp/year), the way traders think about daily moves;
- ATM:  price = annuity * sigma sqrt(T) / sqrt(2 pi)  -- a formula to know.
"""
from __future__ import annotations

import math

from scipy.optimize import brentq

_SQRT_2PI = math.sqrt(2.0 * math.pi)


def _phi(x: float) -> float:
    return math.exp(-0.5 * x * x) / _SQRT_2PI


def _Phi(x: float) -> float:
    return 0.5 * math.erfc(-x / math.sqrt(2.0))


def price(
    forward: float,
    strike: float,
    expiry: float,
    sigma: float,
    annuity: float = 1.0,
    payer: bool = True,
) -> float:
    """Bachelier swaption price = annuity * E[(S_T - K)^+] under annuity measure."""
    if expiry <= 0 or sigma <= 0:
        intrinsic = max(forward - strike, 0.0) if payer else max(strike - forward, 0.0)
        return annuity * intrinsic
    stdev = sigma * math.sqrt(expiry)
    d = (forward - strike) / stdev
    call = (forward - strike) * _Phi(d) + stdev * _phi(d)
    if payer:
        return annuity * call
    # receiver via put-call parity: put = call - (F - K)
    return annuity * (call - (forward - strike))


def vega(forward: float, strike: float, expiry: float, sigma: float, annuity: float = 1.0) -> float:
    """dPrice/dsigma_N -- same for payer and receiver."""
    stdev = sigma * math.sqrt(expiry)
    d = (forward - strike) / stdev
    return annuity * math.sqrt(expiry) * _phi(d)


def implied_normal_vol(
    target_price: float,
    forward: float,
    strike: float,
    expiry: float,
    annuity: float = 1.0,
    payer: bool = True,
) -> float:
    """Invert the Bachelier formula by root bracketing (robust, pedagogical)."""
    f = lambda s: price(forward, strike, expiry, s, annuity, payer) - target_price
    return brentq(f, 1e-8, 1.0, xtol=1e-14)
