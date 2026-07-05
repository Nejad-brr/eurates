"""Assemble the EUR multi-curve setup from quote dictionaries.

Factored out of the synthetic-data module so that the risk engine can
rebuild the whole market from BUMPED quotes: key-rate risk is defined as
"what happens to my price if THIS market quote moves 1 bp", which
requires a full re-bootstrap per bump (see risk/ for why this is the
right definition).
"""
from __future__ import annotations

from datetime import date

from ..instruments.linear import make_deposit, make_irs, make_ois
from .bootstrap import bootstrap
from .curve import Curve


def build_eur_market(
    valuation_date: date,
    ois_quotes: dict[str, float],
    euribor_depo_quotes: dict[str, float],
    euribor_irs_quotes: dict[str, float],
    interpolation: str = "log_linear",
) -> tuple[Curve, Curve]:
    """Bootstrap (ESTR discount curve, Euribor 6M projection curve)."""
    ois_instruments = [
        make_ois(valuation_date, tenor, q) for tenor, q in ois_quotes.items()
    ]
    estr = bootstrap(valuation_date, ois_instruments, interpolation)

    euribor_instruments = [
        make_deposit(valuation_date, tenor, q)
        for tenor, q in euribor_depo_quotes.items()
    ] + [
        make_irs(valuation_date, tenor, q) for tenor, q in euribor_irs_quotes.items()
    ]
    euribor = bootstrap(valuation_date, euribor_instruments, interpolation,
                        discount_curve=estr)
    return estr, euribor
