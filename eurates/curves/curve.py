"""The Curve object: the central abstraction of the library.

A curve is a mapping t -> P(0, t) (discount factor), stored as ln P at a
set of node dates and interpolated in between. Everything else -- zero
rates, simple forwards, instantaneous forwards -- derives from P.

Two distinct *roles* use the same object:

- discount curve  : P is an actual price of money (ESTR/OIS curve).
- projection curve: P is a "pseudo discount factor" whose only purpose is
  to generate index forwards via F(t1,t2) = (P(t1)/P(t2) - 1)/tau.
  Post-2008 (and post benchmark reform), projection != discounting: this
  is the whole point of the multi-curve framework.

Time is always measured in ACT/365F years from the valuation date.
"""
from __future__ import annotations

from datetime import date

import numpy as np

from ..conventions.daycount import DayCount, year_fraction
from .interpolation import INTERPOLATORS

_TIME_CONVENTION = DayCount.ACT_365F


class Curve:
    def __init__(
        self,
        valuation_date: date,
        node_dates: list[date],
        log_dfs: np.ndarray,
        interpolation: str = "log_linear",
    ):
        if len(node_dates) != len(log_dfs):
            raise ValueError("node_dates and log_dfs must have equal length")
        self.valuation_date = valuation_date
        self.node_dates = list(node_dates)
        self.node_times = np.array(
            [year_fraction(valuation_date, d, _TIME_CONVENTION) for d in node_dates]
        )
        if np.any(np.diff(self.node_times) <= 0):
            raise ValueError("node dates must be strictly increasing")
        self.log_dfs = np.asarray(log_dfs, dtype=float)
        self.interpolation = interpolation
        self._interp = INTERPOLATORS[interpolation](self.node_times, self.log_dfs)

    # ------------------------------------------------------------------ #
    # construction helpers
    # ------------------------------------------------------------------ #
    def with_log_dfs(self, log_dfs: np.ndarray) -> "Curve":
        """Same nodes/interpolation, new values (used by the bootstrapper)."""
        return Curve(self.valuation_date, self.node_dates, log_dfs, self.interpolation)

    def time(self, d: date) -> float:
        return year_fraction(self.valuation_date, d, _TIME_CONVENTION)

    # ------------------------------------------------------------------ #
    # quantities derived from P(0, t)
    # ------------------------------------------------------------------ #
    def df(self, d) -> float:
        """Discount factor P(0, t). Accepts a date or a time in years."""
        t = self.time(d) if isinstance(d, date) else float(d)
        return float(np.exp(self._interp(t)))

    def zero_rate(self, d) -> float:
        """Continuously-compounded zero rate: P(0,t) = exp(-z t)."""
        t = self.time(d) if isinstance(d, date) else float(d)
        if t <= 0:
            raise ValueError("zero rate undefined at t <= 0")
        return -float(self._interp(t)) / t

    def forward_rate(
        self, start: date, end: date, convention: DayCount = DayCount.ACT_360
    ) -> float:
        """Simply-compounded forward over [start, end]:
        F = (P(start)/P(end) - 1) / tau."""
        tau = year_fraction(start, end, convention)
        return (self.df(start) / self.df(end) - 1.0) / tau

    def instantaneous_forward(self, t: float, h: float = 1e-5) -> float:
        """f(0,t) = -d ln P / dt, by central finite difference. Diagnostic
        tool: this is the curve you plot to *see* what interpolation does."""
        lo = max(t - h, 1e-8)
        return -float(self._interp(t + h) - self._interp(lo)) / (t + h - lo)
