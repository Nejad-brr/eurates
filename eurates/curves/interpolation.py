"""Interpolation schemes on log-discount factors.

We always interpolate ln P(0, t) in time t (ACT/365F). Why log-DF and not
zero rates or DFs directly?

- Linear interpolation of ln P(t) <=> *piecewise-constant instantaneous
  forwards*: f(t) = -d ln P / dt is a step function. This is the most
  robust scheme: forwards can never explode, and P(t) stays positive and
  decreasing as long as node values are. Its drawback: the forward curve
  is discontinuous at the nodes ("staircase"), which produces jagged
  carry/roll profiles.

- Monotone cubic (PCHIP) on ln P(t) gives a continuous, visually smooth
  forward curve while preserving monotonicity of the interpolated values
  between nodes (no spurious oscillation, unlike a natural cubic spline).
  Drawback: forwards become *non-local* -- bumping one quote moves hedges
  on neighbouring pillars. This is exactly the classic trade-off discussed
  in Hagan & West (2006), "Interpolation methods for curve construction".

Both schemes extrapolate linearly in ln P (i.e. flat forward) beyond the
last node.
"""
from __future__ import annotations

from typing import Callable

import numpy as np
from scipy.interpolate import PchipInterpolator

Interpolator = Callable[[np.ndarray], np.ndarray]


def log_linear(times: np.ndarray, values: np.ndarray) -> Interpolator:
    """Piecewise-linear in ln P(t) => piecewise-constant forwards."""
    times = np.asarray(times, dtype=float)
    values = np.asarray(values, dtype=float)

    def f(t):
        t = np.asarray(t, dtype=float)
        out = np.interp(t, times, values)
        # linear extrapolation with the end slopes (flat forward)
        if times.size >= 2:
            left_slope = (values[1] - values[0]) / (times[1] - times[0])
            right_slope = (values[-1] - values[-2]) / (times[-1] - times[-2])
            out = np.where(t < times[0], values[0] + (t - times[0]) * left_slope, out)
            out = np.where(t > times[-1], values[-1] + (t - times[-1]) * right_slope, out)
        return out

    return f


def monotone_cubic(times: np.ndarray, values: np.ndarray) -> Interpolator:
    """Monotone cubic Hermite (PCHIP) in ln P(t) => smooth forwards."""
    times = np.asarray(times, dtype=float)
    values = np.asarray(values, dtype=float)
    inner = PchipInterpolator(times, values, extrapolate=False)

    def f(t):
        t = np.asarray(t, dtype=float)
        out = inner(t)
        if times.size >= 2:
            left_slope = (values[1] - values[0]) / (times[1] - times[0])
            right_slope = (values[-1] - values[-2]) / (times[-1] - times[-2])
            out = np.where(t < times[0], values[0] + (t - times[0]) * left_slope, out)
            out = np.where(t > times[-1], values[-1] + (t - times[-1]) * right_slope, out)
        return out

    return f


INTERPOLATORS = {
    "log_linear": log_linear,
    "monotone_cubic": monotone_cubic,
}
