from dataclasses import replace
from datetime import date, timedelta

import numpy as np
import pytest
from scipy.special import ndtr

from eurates.cms.convexity import AnnuityMapping
from eurates.cms.spread import SmileMarginal
from eurates.products import (
    Market, key_rate_ladder, make_cms_swap, make_steepener, make_swap_trade, make_swaption_trade,
    risk_summary, sample_quotes, vega_ladder,
)
from eurates.vol.cube import OutsideCalibratedDomain

N = 10e6
STEEP = dict(leverage=4.0, floor=0.0, cap=0.06, rho=0.75)


@pytest.fixture(scope="module")
def quotes():
    return sample_quotes()


@pytest.fixture(scope="module")
def market(quotes):
    return quotes.market()


# --------------------------------------------------------------------- #
# vanilla
# --------------------------------------------------------------------- #
def test_swap_is_worth_zero_at_the_quoted_rate(quotes, market):
    swap = make_swap_trade(quotes.valuation_date, "10Y", quotes.irs["10Y"], N)
    assert swap.pv_eur(market) == pytest.approx(0.0, abs=1.0)


def test_payer_and_receiver_are_opposite(quotes, market):
    pay, rec = (make_swap_trade(quotes.valuation_date, "7Y", 0.03, N, payer=p, forward_start="1Y")
                for p in (True, False))
    assert pay.pv_eur(market) == pytest.approx(-rec.pv_eur(market))
    assert pay.pv_eur(market) < 0.0  # paying 3% when the market is lower


def test_swaption_parity_gives_the_forward_swap(quotes, market):
    v = quotes.valuation_date
    payer = make_swaption_trade(v, "3Y", "10Y", 0.03, N)
    receiver = make_swaption_trade(v, "3Y", "10Y", 0.03, N, payer=False)
    s = payer.swaption
    forward_swap = N * s.annuity(market.estr) * (payer.fair_rate(market) - 0.03)
    assert payer.pv_eur(market) - receiver.pv_eur(market) == pytest.approx(forward_swap, abs=0.01)
    sold = make_swaption_trade(v, "3Y", "10Y", 0.03, N, bought=False)
    assert sold.pv_eur(market) == -payer.pv_eur(market)


def test_atm_swaption_vega_matches_closed_form(quotes, market):
    v = quotes.valuation_date
    k = make_swaption_trade(v, "5Y", "10Y", 0.03, N).fair_rate(market)
    trade = make_swaption_trade(v, "5Y", "10Y", k, N)
    closed = N * 1e-4 * trade.swaption.vega(market.euribor, market.estr, trade.normal_vol(market))
    assert risk_summary(trade, quotes).vega_eur_per_bp == pytest.approx(closed, rel=1e-3)


# --------------------------------------------------------------------- #
# CMS swap and steepener
# --------------------------------------------------------------------- #
def test_fair_spread_brings_pv_to_zero(quotes, market):
    v = quotes.valuation_date
    for make in (lambda s: make_cms_swap(v, "5Y", "10Y", N, s, frequency_months=3),
                 lambda s: make_steepener(v, "5Y", N, funding_spread=s, **STEEP)):
        assert make(make(0.0).fair_funding_spread(market)).pv_eur(market) == pytest.approx(
            0.0, abs=0.01)


def test_first_coupon_is_known_and_pays_at_period_end(quotes, market):
    c = make_steepener(quotes.valuation_date, "5Y", N, **STEEP).coupons(market)[0]
    assert c.fixing == quotes.valuation_date
    assert c.forwards == (pytest.approx(quotes.irs["30Y"]), pytest.approx(quotes.irs["2Y"]))
    assert c.expected_rate == pytest.approx(4.0 * (quotes.irs["30Y"] - quotes.irs["2Y"]))
    assert c.pv_eur == pytest.approx(N * c.accrual * market.estr.df(c.period.end)
                                     * c.expected_rate)


def test_steepener_limits(quotes, market):
    v = quotes.valuation_date
    fixed = make_steepener(v, "10Y", N, leverage=4.0, floor=0.02, cap=0.02, rho=0.75)
    annuity = sum(c.accrual * c.discount for c in fixed.coupons(market))
    assert fixed.structured_leg_eur(market) == pytest.approx(0.02 * N * annuity)
    # a collar out of reach leaves leverage x (CMS30 - CMS2), whatever rho is
    for rho in (0.0, 0.9):
        linear = make_steepener(v, "10Y", N, leverage=4.0, floor=-9.0, cap=9.0, rho=rho)
        for c in linear.coupons(market):
            assert c.expected_rate == pytest.approx(4.0 * (c.cms_rates[0] - c.cms_rates[1]),
                                                    abs=1e-6)


def test_steepener_leg_matches_monte_carlo(quotes, market):
    """Whole leg simulated: same marginals and rho, none of the pricer's quadrature."""
    trade = make_steepener(quotes.valuation_date, "10Y", N, **STEEP)
    rng = np.random.default_rng(7)
    n = 400_000
    total, variance = 0.0, 0.0
    for c in trade.coupons(market):
        weight = N * c.accrual * c.discount
        if c.fixing == quotes.valuation_date:
            total += c.pv_eur
            continue
        delay = (c.period.payment - c.period.start).days / 365.0
        z = rng.standard_normal((2, n))
        z[1] = 0.75 * z[0] + np.sqrt(1 - 0.75**2) * z[1]
        rates = [
            SmileMarginal(
                market.cube.params_at(market.estr.time(c.fixing), float(tenor), f),
                AnnuityMapping(tenor, delay)).quantile(ndtr(z[i]))
            for i, (tenor, f) in enumerate(zip((30, 2), c.forwards))]
        coupon = np.clip(4.0 * (rates[0] - rates[1]), 0.0, 0.06) * weight
        total += coupon.mean()
        variance += coupon.var() / n
    assert trade.structured_leg_eur(market) == pytest.approx(total, abs=3.5 * np.sqrt(variance))


def test_note_is_coupons_plus_redemption(quotes, market):
    trade = make_steepener(quotes.valuation_date, "5Y", N, **STEEP)
    last = trade.structured_schedule[-1].payment
    assert trade.note_value_eur(market) - trade.structured_leg_eur(market) == pytest.approx(
        N * market.estr.df(last))


def test_coupons_report_how_far_they_reach_past_the_curve(quotes, market):
    rows = make_steepener(quotes.valuation_date, "10Y", N, **STEEP).coupons(market)
    assert rows[0].beyond_curve_years == 0.0
    assert rows[-1].beyond_curve_years == pytest.approx(9.0, abs=0.05)
    rows = make_cms_swap(quotes.valuation_date, "10Y", "10Y", N).coupons(market)
    assert all(c.beyond_curve_years == 0.0 for c in rows)


# --------------------------------------------------------------------- #
# risk
# --------------------------------------------------------------------- #
def test_steepener_risk(quotes, market):
    trade = make_steepener(quotes.valuation_date, "5Y", N, **STEEP)
    risk = risk_summary(trade, quotes)
    assert risk.pv_eur == pytest.approx(trade.pv_eur(market))
    # higher correlation, less spread volatility; the client is long the floor
    assert risk.correlation_eur_per_pt < 0.0
    ladder = vega_ladder(trade, market)
    assert sum(ladder.values()) == pytest.approx(risk.vega_eur_per_bp, rel=0.02)
    # only the 2Y and 30Y columns of the cube matter
    assert all(abs(v) < 1e-6 for (_, tenor), v in ladder.items() if tenor not in (2.0, 30.0))
    flipped = risk_summary(replace(trade, receive_structured=False), quotes)
    assert flipped.dv01_eur == pytest.approx(-risk.dv01_eur)
    assert flipped.correlation_eur_per_pt == pytest.approx(-risk.correlation_eur_per_pt)


def test_correlation_risk_at_the_upper_bound(quotes):
    trade = make_steepener(quotes.valuation_date, "2Y", N, **{**STEEP, "rho": 1.0})
    assert risk_summary(trade, quotes).correlation_eur_per_pt < 0.0


def test_key_rate_ladder_adds_up(quotes):
    trade = make_swap_trade(quotes.valuation_date, "10Y", 0.03, N)
    ladder = key_rate_ladder(trade, quotes)
    risk = risk_summary(trade, quotes)
    assert sum(ladder.values()) == pytest.approx(risk.dv01_eur, rel=5e-3)
    assert max(ladder, key=lambda k: abs(ladder[k])) == ("IRS", "10Y")
    assert risk.correlation_eur_per_pt is None


# --------------------------------------------------------------------- #
# refusals
# --------------------------------------------------------------------- #
def test_refuses_coupons_the_cube_cannot_price(quotes, market):
    with pytest.raises(OutsideCalibratedDomain):
        make_steepener(quotes.valuation_date, "15Y", N, **STEEP).pv_eur(market)


def test_refuses_without_a_cube(quotes, market):
    bare = Market(market.estr, market.euribor)
    v = quotes.valuation_date
    with pytest.raises(ValueError, match="vol cube"):
        make_steepener(v, "5Y", N, **STEEP).pv_eur(bare)
    assert risk_summary(make_swap_trade(v, "5Y", 0.02, N),
                        replace(quotes, cube=None)).vega_eur_per_bp is None


def test_refuses_seasoned_trades(quotes, market):
    trade = make_steepener(quotes.valuation_date - timedelta(days=28), "5Y", N, **STEEP)
    with pytest.raises(ValueError, match="already fixed"):
        trade.pv_eur(market)


@pytest.mark.parametrize("change", [
    {"leverage": 0.0}, {"floor": 0.07}, {"rho": 1.2}, {"long_tenor": "2Y"},
    {"short_tenor": "18M"}, {"frequency_months": 5},
])
def test_refuses_meaningless_terms(quotes, change):
    with pytest.raises(ValueError):
        make_steepener(quotes.valuation_date, "5Y", N, **{**STEEP, **change})


def test_refuses_bad_notional_and_non_business_day(quotes):
    for notional in (0.0, -1e6, float("nan")):
        with pytest.raises(ValueError, match="notional"):
            make_swap_trade(quotes.valuation_date, "5Y", 0.02, notional)
    with pytest.raises(ValueError, match="business day"):
        make_cms_swap(date(2026, 7, 4), "5Y", "10Y", N)
