"""Carry and roll-down on a zero curve.

Setup: buy a zero-coupon bond of maturity m, hold for horizon h, assume
the CURVE DOES NOT MOVE (the whole point: carry/roll is the P&L of
"nothing happens"). Log-price today: -y(m) m. Log-price at horizon (the
bond has aged to maturity m-h on an unchanged curve): -y(m-h)(m-h).
Total log return, net of funding f over the horizon:

    total = y(m) m - y(m-h)(m-h) - f h

decomposed as (check: the two lines sum back to the total)

    carry     = (y(m) - f) h          -- yield accrual net of financing
    roll-down = (y(m) - y(m-h))(m-h)  -- price gain from sliding down the curve

On an upward-sloping curve both are positive: that is why "carry trades"
exist, and why they are structurally short curve-steepening risk (the
P&L assumes the curve stays put). Reported per annum, in bp.
"""
from __future__ import annotations

from typing import Callable


def carry_rolldown(zero_curve: Callable[[float], float], maturity: float,
                   horizon: float, funding_rate: float) -> dict[str, float]:
    if not 0 < horizon < maturity:
        raise ValueError("need 0 < horizon < maturity")
    y_m = zero_curve(maturity)
    y_rolled = zero_curve(maturity - horizon)
    carry = (y_m - funding_rate) * horizon
    rolldown = (y_m - y_rolled) * (maturity - horizon)
    return {
        "carry": carry,
        "rolldown": rolldown,
        "total": carry + rolldown,
        "carry_pa_bp": carry / horizon * 1e4,
        "rolldown_pa_bp": rolldown / horizon * 1e4,
        "total_pa_bp": (carry + rolldown) / horizon * 1e4,
    }
