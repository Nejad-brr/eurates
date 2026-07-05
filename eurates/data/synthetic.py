"""Illustrative EUR market snapshot.

IMPORTANT -- DATA POLICY
------------------------
These quotes are SYNTHETIC. They are shaped to be *realistic* for a
mid-2026 EUR market (short end anchored near the policy rate, mild hump in
the belly, convexity-driven dip at the very long end, Euribor6M/ESTR basis
of ~15-20 bp) but they are NOT market data and must not be used for
anything but demonstrating the library.

To use real quotes, drop a CSV in ``data/private/`` (gitignored) with
columns ``tenor,rate`` (rate in decimal) and load it with
``eurates.data.csv_loader.load_quotes``. Never commit licensed data
(e.g. Bloomberg exports) to a public repository.
"""
from __future__ import annotations

from datetime import date

from ..curves.bootstrap import bootstrap
from ..curves.curve import Curve
from ..instruments.linear import make_deposit, make_irs, make_ois

# ESTR OIS par rates (annual ACT/360), decimal
SAMPLE_ESTR_OIS = {
    "1W": 0.0190,
    "1M": 0.0190,
    "3M": 0.0188,
    "6M": 0.0185,
    "9M": 0.0183,
    "1Y": 0.0182,
    "18M": 0.0183,
    "2Y": 0.0186,
    "3Y": 0.0195,
    "4Y": 0.0203,
    "5Y": 0.0210,
    "7Y": 0.0222,
    "10Y": 0.0235,
    "12Y": 0.0242,
    "15Y": 0.0248,
    "20Y": 0.0250,
    "25Y": 0.0247,
    "30Y": 0.0242,
}

# Euribor 6M: index fixing (deposit) + par swap rates (annual 30E/360 vs 6M)
SAMPLE_EURIBOR6M_DEPOSIT = {"6M": 0.0205}
SAMPLE_EURIBOR6M_IRS = {
    "1Y": 0.0200,
    "2Y": 0.0202,
    "3Y": 0.0210,
    "4Y": 0.0217,
    "5Y": 0.0224,
    "7Y": 0.0235,
    "10Y": 0.0247,
    "12Y": 0.0254,
    "15Y": 0.0259,
    "20Y": 0.0261,
    "25Y": 0.0257,
    "30Y": 0.0252,
}

SAMPLE_VALUATION_DATE = date(2026, 7, 3)


def sample_market(
    valuation_date: date = SAMPLE_VALUATION_DATE,
    interpolation: str = "log_linear",
) -> tuple[Curve, Curve]:
    """Bootstrap (ESTR discount curve, Euribor 6M projection curve)."""
    from ..curves.market import build_eur_market

    return build_eur_market(
        valuation_date, SAMPLE_ESTR_OIS, SAMPLE_EURIBOR6M_DEPOSIT,
        SAMPLE_EURIBOR6M_IRS, interpolation,
    )


# ===================================================================== #
# Milestone 2: synthetic swaption vol quotes
# ===================================================================== #
# Same data policy as above: the "market" smiles below are GENERATED from
# a reference set of SABR parameters with realistic shapes (ATM normal
# vols in the 70-90 bp range, negative skew, vol-of-vol decaying with
# expiry). This gives us a controlled environment where calibration can
# be tested for exact parameter recovery. Real desk data stays local.

import numpy as np

from ..conventions.daycount import DayCount, year_fraction
from ..instruments.swaption import make_swaption
from ..vol.calibration import SABRParams, calibrate_smile
from ..vol.cube import VolCube
from ..vol.sabr import alpha_from_atm

SAMPLE_EXPIRY_TENORS = ["3M", "6M", "1Y", "2Y", "5Y", "10Y"]
SAMPLE_SWAP_TENORS = ["1Y", "2Y", "5Y", "10Y", "30Y"]
SAMPLE_STRIKE_OFFSETS_BP = [-200, -100, -50, -25, 0, 25, 50, 100, 200]

SABR_BETA = 0.5
SABR_SHIFT = 0.03


def _true_atm_vol(expiry_years: float) -> float:
    """Reference ATM normal vol term structure (hump around 2Y expiry)."""
    return 0.0070 + 0.0018 * np.exp(-((np.log(expiry_years) - np.log(2.0)) ** 2) / 2.0)


def _true_rho(tenor_years: float) -> float:
    return -0.20 - 0.005 * min(tenor_years, 30.0)


def _true_nu(expiry_years: float) -> float:
    return 0.25 + 0.65 / (1.0 + 0.6 * expiry_years)


def sample_swaption_market(valuation_date: date = SAMPLE_VALUATION_DATE):
    """Build curves, generate synthetic smile quotes, calibrate the cube.

    Returns (cube, quotes, estr_curve, euribor_curve) where quotes maps
    (expiry_tenor, swap_tenor) -> dict(expiry, tenor_years, forward,
    strikes, vols, fit).
    """
    estr, euribor = sample_market(valuation_date)

    expiries_y, tenors_y = [], []
    quotes = {}
    params_grid: list[list[SABRParams]] = []

    for exp_tenor in SAMPLE_EXPIRY_TENORS:
        row = []
        swpt0 = make_swaption(valuation_date, exp_tenor, "10Y", strike=0.02)
        t_exp = year_fraction(valuation_date, swpt0.expiry, DayCount.ACT_365F)
        expiries_y.append(t_exp)
        for swap_tenor in SAMPLE_SWAP_TENORS:
            swpt = make_swaption(valuation_date, exp_tenor, swap_tenor, strike=0.02)
            fwd = swpt.forward(euribor, estr)
            tenor_years = float(swap_tenor[:-1])

            atm = _true_atm_vol(t_exp)
            rho = _true_rho(tenor_years)
            nu = _true_nu(t_exp)
            alpha = alpha_from_atm(atm, fwd, t_exp, SABR_BETA, rho, nu, SABR_SHIFT)
            truth = SABRParams(alpha, SABR_BETA, rho, nu, SABR_SHIFT, fwd, t_exp)

            strikes = np.array([fwd + b / 1e4 for b in SAMPLE_STRIKE_OFFSETS_BP])
            vols = np.array([truth.vol(k) for k in strikes])

            fit = calibrate_smile(fwd, t_exp, strikes, vols, SABR_BETA, SABR_SHIFT)
            row.append(fit.params)
            quotes[(exp_tenor, swap_tenor)] = {
                "expiry": t_exp,
                "tenor_years": tenor_years,
                "forward": fwd,
                "strikes": strikes,
                "vols": vols,
                "fit": fit,
                "truth": truth,
            }
        params_grid.append(row)

    tenors_y = [float(t[:-1]) for t in SAMPLE_SWAP_TENORS]
    cube = VolCube(np.array(expiries_y), np.array(tenors_y), params_grid)
    return cube, quotes, estr, euribor


# ===================================================================== #
# Milestone 4: synthetic sovereign data for the RV toolkit
# ===================================================================== #
# Same policy: shapes are realistic (an OAT-like curve; a 3-factor
# covariance structure consistent with Litterman-Scheinkman), values are
# synthetic. For real data, the ECB (data portal) and the Bundesbank
# publish daily NSS-fitted sovereign curves free of licensing issues.

SAMPLE_SOVEREIGN_TENORS = np.array([0.25, 0.5, 1, 2, 3, 5, 7, 10, 15, 20, 30])
SAMPLE_SOVEREIGN_YIELDS = np.array(
    [0.0205, 0.0207, 0.0212, 0.0224, 0.0237, 0.0262, 0.0284, 0.0308,
     0.0330, 0.0338, 0.0334]
)  # OAT-like: upward sloping, mild long-end flattening


def generate_rate_history(n_obs: int = 750, seed: int = 42) -> np.ndarray:
    """Daily yield-curve CHANGES from a 3-factor model (level, slope,
    curvature) + small idiosyncratic noise. Ground truth for PCA tests:
    the estimated components must recover this structure."""
    rng = np.random.default_rng(seed)
    t = SAMPLE_SOVEREIGN_TENORS
    level = np.ones_like(t)
    slope = (t - t.mean()) / t.std()
    curve = ((t - 7.0) ** 2 - ((t - 7.0) ** 2).mean())
    curve = -curve / np.linalg.norm(curve) * np.sqrt(len(t))
    loadings = np.column_stack([level, slope, curve])
    factor_vols_bp = np.array([4.0, 1.8, 0.9])
    factors = rng.standard_normal((n_obs, 3)) * factor_vols_bp / 1e4
    noise = rng.standard_normal((n_obs, len(t))) * 0.3 / 1e4
    return factors @ loadings.T + noise
