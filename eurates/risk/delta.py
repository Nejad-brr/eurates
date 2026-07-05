"""Key-rate deltas by bump-and-reprice of MARKET QUOTES.

The definition that matters on a desk: risk is expressed against the
instruments you can actually trade. We therefore bump each market quote
(the 10Y OIS rate, the 5Y IRS rate, ...) by 1 bp, re-bootstrap the WHOLE
multi-curve setup, and reprice. This differs from bumping zero-rate nodes:

- a quote bump propagates through the bootstrap (with non-local
  interpolation, one quote moves several nodes);
- the resulting vector is directly a hedge recipe: "sell 12.3k DV01 of
  10Y swaps" is actionable, "the 10Y zero node moves my book" is not;
- the sum of key-rate DV01s reproduces the parallel DV01 (up to
  convexity) -- a consistency check we test.

The Jacobian route (differentiate through the bootstrap least-squares)
gives the same numbers faster; bump-and-reprice is the readable,
model-agnostic reference implementation -- and the one used to VALIDATE
any Jacobian implementation.
"""
from __future__ import annotations

from datetime import date
from typing import Callable

from ..curves.curve import Curve
from ..curves.market import build_eur_market

Pricer = Callable[[Curve, Curve], float]  # (estr, euribor) -> price


def key_rate_dv01(
    valuation_date: date,
    ois_quotes: dict[str, float],
    depo_quotes: dict[str, float],
    irs_quotes: dict[str, float],
    pricer: Pricer,
    bump: float = 1e-4,
    interpolation: str = "log_linear",
) -> dict[tuple[str, str], float]:
    """Price change per +1 bp bump of each market quote, one at a time.

    Returns {(family, tenor): dPrice}. Central differences would halve the
    convexity error; one-sided keeps it cheap and matches desk convention.
    """
    base_curves = build_eur_market(valuation_date, ois_quotes, depo_quotes,
                                   irs_quotes, interpolation)
    base_price = pricer(*base_curves)

    sensitivities: dict[tuple[str, str], float] = {}

    def bumped_price(family: str, tenor: str) -> float:
        ois = dict(ois_quotes)
        depo = dict(depo_quotes)
        irs = dict(irs_quotes)
        {"OIS": ois, "DEPO": depo, "IRS": irs}[family][tenor] += bump
        curves = build_eur_market(valuation_date, ois, depo, irs, interpolation)
        return pricer(*curves)

    for tenor in ois_quotes:
        sensitivities[("OIS", tenor)] = bumped_price("OIS", tenor) - base_price
    for tenor in depo_quotes:
        sensitivities[("DEPO", tenor)] = bumped_price("DEPO", tenor) - base_price
    for tenor in irs_quotes:
        sensitivities[("IRS", tenor)] = bumped_price("IRS", tenor) - base_price
    return sensitivities


def parallel_dv01(
    valuation_date: date,
    ois_quotes: dict[str, float],
    depo_quotes: dict[str, float],
    irs_quotes: dict[str, float],
    pricer: Pricer,
    bump: float = 1e-4,
    interpolation: str = "log_linear",
) -> float:
    """All quotes bumped together: the classic DV01."""
    base = pricer(*build_eur_market(valuation_date, ois_quotes, depo_quotes,
                                    irs_quotes, interpolation))
    up = pricer(*build_eur_market(
        valuation_date,
        {k: v + bump for k, v in ois_quotes.items()},
        {k: v + bump for k, v in depo_quotes.items()},
        {k: v + bump for k, v in irs_quotes.items()},
        interpolation,
    ))
    return up - base
