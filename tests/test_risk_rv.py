import numpy as np
import pytest

from eurates.data.synthetic import (
    SAMPLE_ESTR_OIS,
    SAMPLE_EURIBOR6M_DEPOSIT,
    SAMPLE_EURIBOR6M_IRS,
    SAMPLE_SOVEREIGN_TENORS,
    SAMPLE_SOVEREIGN_YIELDS,
    SAMPLE_VALUATION_DATE,
    generate_rate_history,
    sample_swaption_market,
)
from eurates.instruments.linear import make_irs
from eurates.instruments.swaption import make_swaption
from eurates.risk.delta import key_rate_dv01, parallel_dv01
from eurates.risk.vega import vega_buckets
from eurates.rv.carry import carry_rolldown
from eurates.rv.nss import NSSParams, fit_nss
from eurates.rv.pca import butterfly_weights, pca

VAL = SAMPLE_VALUATION_DATE
QUOTES = (SAMPLE_ESTR_OIS, SAMPLE_EURIBOR6M_DEPOSIT, SAMPLE_EURIBOR6M_IRS)


# --------------------------------------------------------------------- #
# key-rate risk
# --------------------------------------------------------------------- #
@pytest.fixture(scope="module")
def swap_krd():
    swap = make_irs(VAL, "10Y", SAMPLE_EURIBOR6M_IRS["10Y"])  # par 10Y payer

    def pricer(estr, euribor):  # PV per unit notional of the PAYER swap
        return (swap.floating_pv(euribor, estr)
                - swap.quote * swap.annuity(estr))

    krd = key_rate_dv01(VAL, *QUOTES, pricer=pricer)
    return swap, pricer, krd


def test_par_swap_key_rate_concentrated_at_own_pillar(swap_krd):
    swap, _, krd = swap_krd
    irs_risk = {t: v for (fam, t), v in krd.items() if fam == "IRS"}
    assert max(irs_risk, key=lambda t: abs(irs_risk[t])) == "10Y"
    # payer swap gains when rates rise
    assert irs_risk["10Y"] > 0



def test_key_rates_sum_to_parallel(swap_krd):
    swap, pricer, krd = swap_krd
    total = sum(krd.values())
    parallel = parallel_dv01(VAL, *QUOTES, pricer=pricer)
    assert total == pytest.approx(parallel, rel=2e-2)


def test_par_swap_dv01_close_to_annuity(swap_krd):
    swap, pricer, krd = swap_krd
    from eurates.curves.market import build_eur_market
    estr, euribor = build_eur_market(VAL, *QUOTES)
    parallel = parallel_dv01(VAL, *QUOTES, pricer=pricer)
    assert parallel == pytest.approx(swap.annuity(estr) * 1e-4, rel=5e-2)


# --------------------------------------------------------------------- #
# vega buckets
# --------------------------------------------------------------------- #
def test_vega_concentrated_in_own_bucket():
    cube, quotes, estr, euribor = sample_swaption_market(VAL)
    q = quotes[("2Y", "10Y")]
    swpt = make_swaption(VAL, "2Y", "10Y", q["forward"])  # ATM payer

    def pricer(c):
        sigma = c.vol(q["expiry"], 10.0, swpt.strike)
        return swpt.price(euribor, estr, sigma)

    buckets = vega_buckets(cube, pricer)
    top = max(buckets, key=lambda k: abs(buckets[k]))
    # the dominant bucket must be the swaption's own node, and positive
    exp_node = min(cube.expiries, key=lambda e: abs(e - q["expiry"]))
    assert top == (float(exp_node), 10.0)
    assert buckets[top] > 0
    # off-diagonal buckets are (near) zero
    others = [abs(v) for k, v in buckets.items() if k != top]
    assert max(others) < 0.05 * abs(buckets[top])


# --------------------------------------------------------------------- #
# RV toolkit
# --------------------------------------------------------------------- #
def test_nss_roundtrip_and_fit_quality():
    truth = NSSParams(0.033, -0.013, 0.01, -0.005, 1.8, 12.0)
    t = SAMPLE_SOVEREIGN_TENORS
    fit = fit_nss(t, truth(t))
    assert fit.rmse_bp < 0.01  # exact recovery on NSS-generated data
    market_fit = fit_nss(t, SAMPLE_SOVEREIGN_YIELDS)
    assert market_fit.rmse_bp < 2.0  # realistic curve fits within 2bp


def test_pca_recovers_factor_structure():
    changes = generate_rate_history()
    result = pca(changes, SAMPLE_SOVEREIGN_TENORS)
    evr = result.explained_variance_ratio
    assert evr[0] > 0.75 and evr[:3].sum() > 0.95
    # PC1 = level: all loadings the same sign
    assert np.all(result.loadings[:, 0] > 0)
    # PC2 = slope: loadings change sign exactly once
    signs = np.sign(result.loadings[:, 1])
    assert np.sum(np.abs(np.diff(signs)) > 0) == 1


def test_butterfly_is_level_and_slope_neutral():
    changes = generate_rate_history()
    result = pca(changes, SAMPLE_SOVEREIGN_TENORS)
    i2, i5, i10 = 3, 5, 7  # tenors 2Y, 5Y, 10Y
    w = butterfly_weights(result, i2, i5, i10)
    fly = np.zeros(len(SAMPLE_SOVEREIGN_TENORS))
    fly[[i2, i5, i10]] = w
    assert fly @ result.loadings[:, 0] == pytest.approx(0.0, abs=1e-12)
    assert fly @ result.loadings[:, 1] == pytest.approx(0.0, abs=1e-12)
    # wings short vs long belly
    assert w[0] < 0 and w[2] < 0


def test_carry_rolldown_signs_on_steep_curve():
    fit = fit_nss(SAMPLE_SOVEREIGN_TENORS, SAMPLE_SOVEREIGN_YIELDS)
    out = carry_rolldown(fit.params, maturity=10.0, horizon=0.25,
                         funding_rate=0.019)
    assert out["carry"] > 0 and out["rolldown"] > 0
    assert out["total"] == pytest.approx(out["carry"] + out["rolldown"])
