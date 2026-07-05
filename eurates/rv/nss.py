"""Nelson-Siegel-Svensson curve fitting.

The parametric form every sovereign desk speaks:

    y(t) = b0 + b1 (1-e^-x1)/x1 + b2 [(1-e^-x1)/x1 - e^-x1]
              + b3 [(1-e^-x2)/x2 - e^-x2],      x_i = t / tau_i

Interpretation (the part to remember): b0 = long-end level (y(inf)),
b0 + b1 = short-end level (y(0)), b2/b3 = two humps located around
tau1/tau2. NSS is NOT arbitrage-free -- it is a smoother: its purpose is
relative value. The fitted curve is the "fair" curve; the residual of
each bond against it is the cheap/rich signal. (This is also the form
used by the ECB and Bundesbank for their published curves, so fitting it
to their data is a like-for-like exercise.)
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.optimize import least_squares


@dataclass(frozen=True)
class NSSParams:
    b0: float
    b1: float
    b2: float
    b3: float
    tau1: float
    tau2: float

    def __call__(self, t):
        t = np.maximum(np.asarray(t, dtype=float), 1e-8)
        x1, x2 = t / self.tau1, t / self.tau2
        f1 = (1 - np.exp(-x1)) / x1
        f2 = f1 - np.exp(-x1)
        f3 = (1 - np.exp(-x2)) / x2 - np.exp(-x2)
        return self.b0 + self.b1 * f1 + self.b2 * f2 + self.b3 * f3


@dataclass(frozen=True)
class NSSFit:
    params: NSSParams
    rmse_bp: float
    residuals_bp: np.ndarray  # market - model: the RV signal, in bp


def fit_nss(maturities, yields, x0: NSSParams | None = None) -> NSSFit:
    """Least-squares fit; taus reparametrised as exp() to stay positive."""
    t = np.asarray(maturities, dtype=float)
    y = np.asarray(yields, dtype=float)

    def unpack(x) -> NSSParams:
        return NSSParams(x[0], x[1], x[2], x[3], float(np.exp(x[4])), float(np.exp(x[5])))

    def resid(x):
        return (unpack(x)(t) - y) * 1e4

    if x0 is None:
        x0 = NSSParams(y[-1], y[0] - y[-1], 0.0, 0.0, 2.0, 10.0)
    start = np.array([x0.b0, x0.b1, x0.b2, x0.b3, np.log(x0.tau1), np.log(x0.tau2)])
    res = least_squares(resid, start, xtol=1e-15, ftol=1e-15)
    params = unpack(res.x)
    errors = y * 1e4 - params(t) * 1e4
    return NSSFit(params, float(np.sqrt(np.mean(errors**2))), errors)
