"""Curve bootstrapping as a global least-squares problem.

Instead of the textbook sequential bootstrap (solve pillar 1, then pillar 2
given pillar 1, ...), we solve *all* node values simultaneously:

    unknowns  x = ln P at the pillar dates (one per calibration instrument)
    residuals r_i(x) = par_rate_i(curve(x)) - quote_i     [scaled to bp]

and minimise ||r(x)||^2 with scipy's Levenberg-Marquardt / TRF solver.
With as many instruments as pillars the system is square and the solver
drives residuals to numerical zero: every calibration instrument reprices
exactly.

Why global rather than sequential?

1. It is interpolation-agnostic: with non-local schemes (monotone cubic),
   the par rate of instrument i depends on nodes j > i, and a sequential
   bootstrap is simply wrong.
2. It handles overlapping/mixed instruments naturally.
3. The Jacobian d(par rates)/d(nodes) computed by the solver is exactly
   the object we will reuse in milestone 4 to convert node risk into
   market-quote risk (key-rate DV01s).
"""
from __future__ import annotations

from datetime import date

import numpy as np
from scipy.optimize import least_squares

from .curve import Curve

_RESIDUAL_SCALE = 1e4  # express residuals in basis points


class BootstrapError(RuntimeError):
    pass


def bootstrap(
    valuation_date: date,
    instruments: list,
    interpolation: str = "log_linear",
    discount_curve: Curve | None = None,
    initial_rate_guess: float = 0.02,
) -> Curve:
    """Calibrate a curve so that every instrument reprices at its quote.

    If ``discount_curve`` is None the curve being built discounts its own
    cash flows (OIS case). Otherwise the new curve acts as a *projection*
    curve and cash flows are discounted on ``discount_curve`` (Euribor
    case, multi-curve).
    """
    instruments = sorted(instruments, key=lambda ins: ins.pillar_date)
    pillar_dates = [ins.pillar_date for ins in instruments]
    if len(set(pillar_dates)) != len(pillar_dates):
        raise BootstrapError("duplicate pillar dates; check instrument set")

    node_dates = [valuation_date] + pillar_dates
    template = Curve(
        valuation_date, node_dates, np.zeros(len(node_dates)), interpolation
    )
    times = template.node_times[1:]

    def build(x: np.ndarray) -> Curve:
        return template.with_log_dfs(np.concatenate([[0.0], x]))

    def residuals(x: np.ndarray) -> np.ndarray:
        curve = build(x)
        disc = discount_curve if discount_curve is not None else curve
        return np.array(
            [ins.residual(curve, disc) * _RESIDUAL_SCALE for ins in instruments]
        )

    x0 = -initial_rate_guess * times  # flat curve at the guess rate
    result = least_squares(residuals, x0, xtol=1e-15, ftol=1e-15, gtol=1e-15)

    max_error_bp = float(np.max(np.abs(result.fun)))
    if max_error_bp > 1e-3:  # 0.001 bp
        raise BootstrapError(
            f"bootstrap did not converge: max repricing error {max_error_bp:.3e} bp"
        )
    return build(result.x)
