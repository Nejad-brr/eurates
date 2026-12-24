import math
from datetime import date

import numpy as np
import pytest

from eurates.data.synthetic import (
    SABR_BETA,
    SABR_SHIFT,
    SAMPLE_VALUATION_DATE,
    sample_market,
    sample_swaption_market,
)
from eurates.instruments.swaption import make_swaption
from eurates.vol import bachelier
from eurates.vol.cube import OutsideCalibratedDomain
from eurates.vol.calibration import SABRParams, calibrate_smile
from eurates.vol.sabr import alpha_from_atm, sabr_normal_vol

VAL = SAMPLE_VALUATION_DATE


# --------------------------------------------------------------------- #
# Bachelier
# --------------------------------------------------------------------- #
def test_bachelier_atm_closed_form():
    # ATM: price = A * sigma * sqrt(T) / sqrt(2 pi)
    F, sigma, T, A = 0.02, 0.008, 5.0, 8.7
    expected = A * sigma * math.sqrt(T) / math.sqrt(2 * math.pi)
    assert bachelier.price(F, F, T, sigma, A) == pytest.approx(expected, rel=1e-12)


def test_bachelier_payer_receiver_parity():
    F, K, sigma, T, A = 0.021, 0.018, 0.0075, 3.0, 6.2
    payer = bachelier.price(F, K, T, sigma, A, payer=True)
    receiver = bachelier.price(F, K, T, sigma, A, payer=False)
    assert payer - receiver == pytest.approx(A * (F - K), abs=1e-14)


def test_bachelier_implied_vol_roundtrip():
    F, K, sigma, T, A = 0.02, 0.005, 0.0082, 2.0, 4.5
    p = bachelier.price(F, K, T, sigma, A)
    assert bachelier.implied_normal_vol(p, F, K, T, A) == pytest.approx(sigma, abs=1e-10)


# --------------------------------------------------------------------- #
# SABR
# --------------------------------------------------------------------- #
def test_sabr_atm_consistency_and_alpha_inversion():
    F, T = 0.022, 2.0
    alpha, beta, rho, nu, shift = 0.035, 0.5, -0.25, 0.55, 0.03
    atm = sabr_normal_vol(F, F, T, alpha, beta, rho, nu, shift)
    # invert ATM for alpha: must recover the input
    assert alpha_from_atm(atm, F, T, beta, rho, nu, shift) == pytest.approx(alpha, abs=1e-12)


def test_sabr_skew_sign():
    # rho < 0 => vol higher for low strikes than high strikes (receiver skew)
    F, T = 0.02, 3.0
    p = SABRParams(0.035, 0.5, -0.3, 0.5, 0.03, F, T)
    assert p.vol(F - 0.01) > p.vol(F + 0.01)


def test_shift_allows_negative_strikes():
    F, T = 0.02, 2.0
    v = sabr_normal_vol(F, -0.01, T, 0.035, 0.5, -0.25, 0.5, shift=0.03)
    assert v > 0
    # without shift, a negative strike must raise
    with pytest.raises(ValueError):
        sabr_normal_vol(F, -0.01, T, 0.035, 0.5, -0.25, 0.5, shift=0.0)


def test_smile_calibration_recovers_parameters():
    F, T, beta, shift = 0.023, 2.0, 0.5, 0.03
    truth = SABRParams(0.034, beta, -0.28, 0.6, shift, F, T)
    strikes = F + np.array([-200, -100, -50, -25, 0, 25, 50, 100, 200]) / 1e4
    vols = np.array([truth.vol(k) for k in strikes])
    fit = calibrate_smile(F, T, strikes, vols, beta, shift)
    assert fit.params.rho == pytest.approx(truth.rho, abs=1e-6)
    assert fit.params.nu == pytest.approx(truth.nu, abs=1e-6)
    assert fit.params.alpha == pytest.approx(truth.alpha, abs=1e-8)
    assert fit.max_error_bp < 1e-6


# --------------------------------------------------------------------- #
# Cube (calibrated on the synthetic market)
# --------------------------------------------------------------------- #
@pytest.fixture(scope="module")
def swaption_market():
    return sample_swaption_market(VAL)


def test_cube_reprices_market_vols(swaption_market):
    cube, quotes, _, _ = swaption_market
    for (exp_tenor, swap_tenor), q in quotes.items():
        for k, v in zip(q["strikes"], q["vols"]):
            model = cube.vol(q["expiry"], q["tenor_years"], k)
            assert abs(model - v) * 1e4 < 0.01, (exp_tenor, swap_tenor, k)


def test_cube_interpolation_smoothness(swaption_market):
    cube, _, _, _ = swaption_market
    # between two expiry nodes, params must lie between the node values
    e1, e2 = cube.expiries[2], cube.expiries[3]
    mid = 0.5 * (e1 + e2)
    a1 = cube.params_at(e1, 10.0).alpha
    a2 = cube.params_at(e2, 10.0).alpha
    fwd = 0.5 * (cube.grid[2][3].forward + cube.grid[3][3].forward)
    am = cube.params_at(mid, 10.0, fwd).alpha
    assert min(a1, a2) <= am <= max(a1, a2)


def test_swaption_parity_with_cube_vol(swaption_market):
    cube, quotes, estr, euribor = swaption_market
    q = quotes[("1Y", "10Y")]
    K = q["forward"] - 0.005
    sigma = cube.vol(q["expiry"], 10.0, K)
    payer = make_swaption(VAL, "1Y", "10Y", K, payer=True)
    receiver = make_swaption(VAL, "1Y", "10Y", K, payer=False)
    lhs = payer.price(euribor, estr, sigma) - receiver.price(euribor, estr, sigma)
    rhs = payer.annuity(estr) * (payer.forward(euribor, estr) - K)
    assert lhs == pytest.approx(rhs, abs=1e-12)


def test_vega_positive(swaption_market):
    cube, quotes, estr, euribor = swaption_market
    q = quotes[("2Y", "5Y")]
    sigma = cube.atm_vol(q["expiry"], 5.0)
    swpt = make_swaption(VAL, "2Y", "5Y", q["forward"])
    assert swpt.vega(euribor, estr, sigma) > 0


@pytest.mark.parametrize("expiry, tenor", [("3Y", "15Y"), ("7Y", "7Y"), ("18M", "20Y")])
def test_off_node_smile_sits_on_the_curve_forward(swaption_market, expiry, tenor):
    cube, _, estr, euribor = swaption_market
    swpt = make_swaption(VAL, expiry, tenor, 0.0)
    t, n = swpt.expiry_time(estr), float(tenor[:-1])
    fwd = swpt.forward(euribor, estr)
    p = cube.params_at(t, n, fwd)
    assert p.forward == fwd
    assert p.vol(fwd) == pytest.approx(cube.atm_vol(t, n), abs=1e-10)
    with pytest.raises(ValueError, match="forward"):
        cube.params_at(t, n)


@pytest.mark.parametrize("expiry, tenor", [(0.0, 10.0), (15.0, 10.0), (5.0, 40.0), (5.0, 0.5)])
def test_cube_refuses_to_extrapolate(swaption_market, expiry, tenor):
    cube, *_ = swaption_market
    with pytest.raises(OutsideCalibratedDomain):
        cube.params_at(expiry, tenor, 0.025)
    with pytest.raises(OutsideCalibratedDomain):
        cube.atm_vol(expiry, tenor)
