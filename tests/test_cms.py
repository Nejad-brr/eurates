import math
from dataclasses import replace

import numpy as np
import pytest
from scipy.special import ndtr

from eurates.cms.convexity import (
    AnnuityMapping,
    cms_caplet_expectation,
    cms_rate,
    convexity_adjustment,
    convexity_adjustment_hagan,
)
from eurates.cms.replication import replicate
from eurates.cms.spread import (
    SmileMarginal,
    capped_floored_spread_coupon,
    implied_correlation,
    spread_option_copula,
    spread_option_normal,
)
from eurates.vol import bachelier
from eurates.vol.calibration import SABRParams

# a representative 5Y x 30Y smile and a 5Y x 2Y smile (synthetic levels)
P30 = SABRParams(alpha=0.033, beta=0.5, rho=-0.35, nu=0.41, shift=0.03,
                 forward=0.0255, expiry=5.0)
P2 = SABRParams(alpha=0.033, beta=0.5, rho=-0.21, nu=0.41, shift=0.03,
                forward=0.0265, expiry=5.0)
MAP30 = AnnuityMapping(n_payments=30, payment_delay=1.0)
MAP2 = AnnuityMapping(n_payments=2, payment_delay=1.0)


# --------------------------------------------------------------------- #
# replication engine
# --------------------------------------------------------------------- #
def test_replicate_constant_and_martingale():
    assert replicate(lambda s: np.ones_like(s), P30) == pytest.approx(1.0, abs=1e-12)
    assert replicate(lambda s: s, P30) == pytest.approx(P30.forward, abs=1e-12)


def test_replicate_recovers_vanilla_price():
    K = P30.forward + 0.005
    direct = bachelier.price(P30.forward, K, P30.expiry, P30.vol(K), 1.0, True)
    via_replication = replicate(lambda s: np.maximum(s - K, 0.0), P30)
    assert via_replication == pytest.approx(direct, abs=2e-6)


def test_replicate_second_moment_gaussian_case():
    # beta=0, nu~0: SABR degenerates to the exact normal model,
    # so E[S^2] = F^2 + sigma^2 T must be recovered by the mesh.
    p = SABRParams(alpha=0.006, beta=0.0, rho=0.0, nu=1e-9, shift=1.0,
                   forward=0.02, expiry=2.0)
    got = replicate(lambda s: s**2, p)
    expected = p.forward**2 + p.alpha**2 * p.expiry
    assert got == pytest.approx(expected, rel=1e-4)


# --------------------------------------------------------------------- #
# convexity adjustment
# --------------------------------------------------------------------- #
def test_cms_adjustment_positive_and_tenor_ordered():
    ca30 = convexity_adjustment(P30, MAP30)
    ca2 = convexity_adjustment(P2, MAP2)
    assert ca30 > 0 and ca2 > 0
    assert ca30 > 10 * ca2  # 30Y annuity duration >> 2Y: adjustment much larger


def test_cms_adjustment_increases_with_vol():
    bumped = SABRParams(P30.alpha * 1.5, P30.beta, P30.rho, P30.nu, P30.shift,
                        P30.forward, P30.expiry)
    assert convexity_adjustment(bumped, MAP30) > convexity_adjustment(P30, MAP30)


def test_cms_zero_vol_limit():
    quiet = SABRParams(1e-6, 0.5, -0.3, 1e-6, 0.03, 0.025, 5.0)
    assert cms_rate(quiet, MAP30) == pytest.approx(quiet.forward, abs=1e-8)


def test_hagan_simple_vs_replication():
    # same sign, same order of magnitude; replication (full smile) differs
    full = convexity_adjustment(P30, MAP30)
    quick = convexity_adjustment_hagan(P30, MAP30)
    assert quick > 0
    assert quick == pytest.approx(full, rel=0.35)


def test_cms_caplet_bounds():
    # E[(S-K)^+] under Tp: positive, below E[S] - style bounds, decreasing in K
    e1 = cms_caplet_expectation(P30, MAP30, 0.02)
    e2 = cms_caplet_expectation(P30, MAP30, 0.03)
    assert e1 > e2 > 0


# --------------------------------------------------------------------- #
# spread options
# --------------------------------------------------------------------- #
def test_spread_normal_correlation_monotonicity():
    args = dict(fwd1=0.030, fwd2=0.027, sigma1=0.0082, sigma2=0.0082,
                strike=0.0, expiry=5.0)
    prices = [spread_option_normal(rho=r, **args) for r in (-0.5, 0.0, 0.5, 0.9)]
    assert all(a > b for a, b in zip(prices, prices[1:]))  # long spread vol = short corr


def test_spread_normal_perfect_correlation_limit():
    # rho=1, equal vols: the spread is deterministic -> intrinsic value
    p = spread_option_normal(0.030, 0.027, 0.008, 0.008, 0.999999, 0.0, 5.0)
    assert p == pytest.approx(0.003, abs=1e-5)


def test_copula_matches_bivariate_normal_in_gaussian_case():
    g1 = SABRParams(0.0080, 0.0, 0.0, 1e-9, 1.0, 0.030, 5.0)
    g2 = SABRParams(0.0060, 0.0, 0.0, 1e-9, 1.0, 0.027, 5.0)
    m1, m2 = SmileMarginal(g1), SmileMarginal(g2)
    for rho in (-0.3, 0.0, 0.6, 0.9):
        copula = spread_option_copula(m1, m2, rho, strike=0.0)
        closed = spread_option_normal(0.030, 0.027, 0.0080, 0.0060, rho, 0.0, 5.0)
        assert copula == pytest.approx(closed, rel=2e-3), rho


@pytest.mark.parametrize("params, mapping", [(P30, MAP30), (P2, MAP2)])
def test_marginal_reprices_cms_caplets(params, mapping):
    """The law fed to the copula must agree with the replicated CMS caplets at
    EVERY strike, not only in the mean (v0.1.0 missed this by up to 7 bp)."""
    m = SmileMarginal(params, mapping)
    assert m.mean == pytest.approx(cms_rate(params, mapping), abs=1e-15)
    assert m.probs @ m.nodes == pytest.approx(m.mean, abs=1e-12)
    assert np.all(m.probs >= 0.0)
    for k in np.arange(-0.01, 0.1001, 0.005):
        expected = cms_caplet_expectation(params, mapping, k)
        assert m.call(k) == pytest.approx(expected, abs=0.5e-4), k


def test_marginal_without_mapping_is_the_annuity_law():
    m = SmileMarginal(P30)
    for k in (0.0, 0.02, 0.03, 0.06):
        direct = bachelier.price(P30.forward, k, P30.expiry, P30.vol(k), 1.0, True)
        assert m.call(k) == pytest.approx(direct, abs=0.5e-4)


def test_marginal_stays_a_probability_law_when_the_hagan_wing_is_arbitrageable():
    long_dated = SABRParams(0.033, 0.5, -0.35, 0.34, 0.03, 0.0271, 10.0)
    m = SmileMarginal(long_dated, MAP30)
    assert m.arbitrage_error > 1e-5          # the raw smile IS arbitrageable
    assert np.all(m.probs >= 0.0)
    assert m.cdf_values[-1] == pytest.approx(1.0, abs=1e-12)


@pytest.mark.parametrize("rho", [-0.5, 0.0, 0.75, 0.95])
def test_steepener_coupon_matches_monte_carlo(rho):
    m1, m2 = SmileMarginal(P30, MAP30), SmileMarginal(P2, MAP2)
    z = np.random.default_rng(7).standard_normal((2, 1_000_000))
    s1 = m1.quantile(ndtr(rho * z[0] + math.sqrt(1 - rho**2) * z[1]))
    s2 = m2.quantile(ndtr(z[0]))
    payoff = np.clip(4.0 * (s1 - s2), 0.0, 0.06)
    coupon = capped_floored_spread_coupon(m1, m2, rho, 4.0, 0.0, 0.06)
    assert abs(coupon - payoff.mean()) < 4.0 * payoff.std() / 1000.0


def test_spread_option_parity_and_comonotone_limit():
    m1, m2 = SmileMarginal(P30, MAP30), SmileMarginal(P2, MAP2)
    call = spread_option_copula(m1, m2, 0.6, 0.002)
    put = spread_option_copula(m1, m2, 0.6, 0.002, payer=False)
    assert put >= 0.0
    assert call - put == pytest.approx(m1.mean - m2.mean - 0.002, abs=1e-12)
    assert spread_option_copula(m1, m1, 1.0, 0.0) == pytest.approx(0.0, abs=2e-5)


@pytest.mark.parametrize("kwargs", [
    dict(rho=0.75, leverage=0.0, floor=0.0, cap=0.06),
    dict(rho=0.75, leverage=-1.0, floor=0.0, cap=0.06),
    dict(rho=0.75, leverage=4.0, floor=0.06, cap=0.0),
    dict(rho=1.5, leverage=4.0, floor=0.0, cap=0.06),
    dict(rho=0.75, leverage=float("nan"), floor=0.0, cap=0.06),
])
def test_meaningless_steepener_terms_are_refused(kwargs):
    m1, m2 = SmileMarginal(P30, MAP30), SmileMarginal(P2, MAP2)
    with pytest.raises(ValueError):
        capped_floored_spread_coupon(m1, m2, **kwargs)


def test_implied_correlation_roundtrip():
    m1 = SmileMarginal(P30, MAP30)
    m2 = SmileMarginal(P2, MAP2)
    target = spread_option_copula(m1, m2, rho=0.72, strike=0.0)
    assert implied_correlation(target, m1, m2, 0.0) == pytest.approx(0.72, abs=1e-6)


def test_steepener_coupon_within_floor_cap():
    m1 = SmileMarginal(P30, MAP30)
    m2 = SmileMarginal(P2, MAP2)
    coupon = capped_floored_spread_coupon(m1, m2, rho=0.75,
                                          leverage=4.0, floor=0.0, cap=0.06)
    assert 0.0 <= coupon <= 0.06


def test_steepener_coupon_is_smooth_enough_to_bump():
    """Parallel 0.5 bp bumps must all give the same slope: it is a small
    difference between two large leg sensitivities, so quadrature noise shows."""
    def coupon_bp(bump_bp):
        p30, p2 = (replace(p, forward=p.forward + bump_bp * 1e-4) for p in (P30, P2))
        return 1e4 * capped_floored_spread_coupon(
            SmileMarginal(p30, MAP30), SmileMarginal(p2, MAP2), 0.75, 4.0, 0.0, 0.06)

    steps = np.diff([coupon_bp(b) for b in np.arange(0.0, 3.01, 0.5)])
    assert np.ptp(steps) < 0.003
