"""Independent benchmark: the same inputs priced by QuantLib.

The other suites check eurates against itself and closed forms; this one is
the only outside opinion. Installed with the `dev` extra."""
import numpy as np
import pytest

from eurates.cms.convexity import AnnuityMapping, convexity_adjustment
from eurates.cms.spread import spread_option_normal
from eurates.data.synthetic import (
    SAMPLE_ESTR_OIS,
    SAMPLE_EURIBOR6M_DEPOSIT,
    SAMPLE_EURIBOR6M_IRS,
    SAMPLE_VALUATION_DATE,
    sample_market,
)
from eurates.instruments.swaption import make_swaption
from eurates.products import Market, make_cms_swap, make_steepener, make_swap_trade
from eurates.vol.calibration import SABRParams
from eurates.vol.cube import VolCube
from eurates.vol.sabr import sabr_normal_vol

ql = pytest.importorskip("QuantLib")

V = SAMPLE_VALUATION_DATE
TODAY = ql.Date(V.day, V.month, V.year)
ACT365 = ql.Actual365Fixed()
THIRTY_E = ql.Thirty360(ql.Thirty360.European)


def _quote(x):
    return ql.QuoteHandle(ql.SimpleQuote(x))


@pytest.fixture(scope="module")
def ql_market():
    ql.Settings.instance().evaluationDate = TODAY
    estr_index = ql.Estr()
    ois = [ql.OISRateHelper(2, ql.Period(t), _quote(r), estr_index)
           for t, r in SAMPLE_ESTR_OIS.items()]
    estr = ql.PiecewiseLogLinearDiscount(TODAY, ois, ACT365)
    estr.enableExtrapolation()
    disc = ql.YieldTermStructureHandle(estr)
    e6 = ql.Euribor6M()
    helpers = [ql.DepositRateHelper(_quote(SAMPLE_EURIBOR6M_DEPOSIT["6M"]), e6)] + [
        ql.SwapRateHelper(_quote(r), ql.Period(t), ql.TARGET(), ql.Annual,
                          ql.ModifiedFollowing, THIRTY_E, e6, ql.QuoteHandle(),
                          ql.Period(0, ql.Days), disc)
        for t, r in SAMPLE_EURIBOR6M_IRS.items()]
    euribor = ql.PiecewiseLogLinearDiscount(TODAY, helpers, ACT365)
    euribor.enableExtrapolation()
    return estr, euribor


@pytest.fixture(scope="module")
def curves():
    return sample_market()


def test_curves_match_quantlib(ql_market, curves):
    for ours, theirs in zip(curves, ql_market):
        for t in np.arange(0.5, 30.0, 0.5):
            zero = theirs.zeroRate(float(t), ql.Continuous).rate()
            assert ours.zero_rate(t) == pytest.approx(zero, abs=1e-8), t


@pytest.mark.parametrize("expiry", ["1Y", "5Y", "10Y"])
@pytest.mark.parametrize("tenor", ["2Y", "10Y", "30Y"])
def test_forward_swaps_and_swaptions_match_quantlib(ql_market, curves, expiry, tenor):
    estr, euribor = curves
    disc = ql.YieldTermStructureHandle(ql_market[0])
    index = ql.Euribor6M(ql.YieldTermStructureHandle(ql_market[1]))
    exercise = ql.TARGET().advance(TODAY, ql.Period(expiry), ql.ModifiedFollowing)
    start = ql.TARGET().advance(exercise, 2, ql.Days)
    strike, vol = 0.03, 0.0080
    swap = ql.MakeVanillaSwap(ql.Period(tenor), index, strike, ql.Period(0, ql.Days),
                              effectiveDate=start, fixedLegDayCount=THIRTY_E,
                              pricingEngine=ql.DiscountingSwapEngine(disc))
    ours = make_swaption(V, expiry, tenor, strike)
    assert ours.forward(euribor, estr) == pytest.approx(swap.fairRate(), abs=1e-8)
    assert ours.annuity(estr) == pytest.approx(abs(swap.fixedLegBPS()) * 1e4, rel=1e-8)

    option = ql.Swaption(swap, ql.EuropeanExercise(exercise))
    option.setPricingEngine(ql.BachelierSwaptionEngine(disc, _quote(vol)))
    assert ours.price(euribor, estr, vol) == pytest.approx(option.NPV(), abs=1e-8)


@pytest.mark.parametrize("strike", [-0.01, 0.0, 0.02, 0.03, 0.05, 0.10])
def test_sabr_normal_vol_matches_quantlib(strike):
    ours = sabr_normal_vol(0.0255, strike, 5.0, 0.045, 0.5, -0.35, 0.41, 0.03)
    theirs = ql.sabrVolatility(strike + 0.03, 0.0555, 5.0, 0.045, 0.5, 0.41, -0.35, ql.Normal)
    assert ours == pytest.approx(theirs, abs=1e-9)


@pytest.mark.parametrize("tenor", [2, 10, 30])
@pytest.mark.parametrize("vol", [0.006, 0.009])
def test_cms_convexity_matches_quantlib(tenor, vol):
    """Same bond-math mapping (Hagan's `Standard` G function), flat normal vol."""
    ql.Settings.instance().evaluationDate = TODAY
    curve = ql.YieldTermStructureHandle(
        ql.FlatForward(TODAY, 0.025, ACT365, ql.Compounded, ql.Annual))
    index = ql.SwapIndex("cms", ql.Period(tenor, ql.Years), 2, ql.EURCurrency(), ql.TARGET(),
                         ql.Period(1, ql.Years), ql.ModifiedFollowing, THIRTY_E,
                         ql.Euribor6M(curve), curve)
    start = ql.TARGET().advance(TODAY, 5, ql.Years)
    end = ql.TARGET().advance(start, 1, ql.Years)
    surface = ql.SwaptionVolatilityStructureHandle(ql.ConstantSwaptionVolatility(
        TODAY, ql.TARGET(), ql.Following, vol, ACT365, ql.Normal))
    coupon = ql.CmsCoupon(end, 1.0, start, end, 2, index)
    coupon.setPricer(ql.NumericHaganPricer(surface, ql.GFunctionFactory.Standard, _quote(0.0)))
    forward = index.fixing(coupon.fixingDate())
    theirs = coupon.rate() - forward

    expiry = ACT365.yearFraction(TODAY, coupon.fixingDate())
    flat = SABRParams(vol, 0.0, 0.0, 1e-9, 1.0, forward, expiry)
    ours = convexity_adjustment(flat, AnnuityMapping(tenor, 1.0))
    # 2% covers what the two mappings treat differently (real dates vs whole years)
    assert ours == pytest.approx(theirs, rel=0.02)


# ---------------------------------------------------------------------- #
# whole trades (eurates.products)
# ---------------------------------------------------------------------- #
NOTIONAL, FLAT_VOL = 10e6, 0.0085


def _d(d):
    return ql.Date(d.day, d.month, d.year)


@pytest.fixture(scope="module")
def flat_vol_market(curves):
    """Our curves with one flat normal vol: the setting both libraries share."""
    expiries, tenors = np.array([0.24, 15.0]), np.array([1.0, 30.0])
    node = [[SABRParams(FLAT_VOL, 0.0, 0.0, 1e-9, 1.0, 0.025, e) for _ in tenors]
            for e in expiries]
    return Market(*curves, VolCube(expiries, tenors, node))


@pytest.fixture(scope="module")
def ql_cms(ql_market):
    """(swap index by tenor, CMS pricer, discount handle)."""
    ql.Settings.instance().evaluationDate = TODAY
    disc = ql.YieldTermStructureHandle(ql_market[0])
    e6 = ql.Euribor6M(ql.YieldTermStructureHandle(ql_market[1]))

    def index(n):
        return ql.SwapIndex(f"cms{n}", ql.Period(n, ql.Years), 2, ql.EURCurrency(), ql.TARGET(),
                            ql.Period(1, ql.Years), ql.ModifiedFollowing, THIRTY_E, e6, disc)

    surface = ql.SwaptionVolatilityStructureHandle(ql.ConstantSwaptionVolatility(
        TODAY, ql.TARGET(), ql.Following, FLAT_VOL, ACT365, ql.Normal))
    return index, ql.NumericHaganPricer(surface, ql.GFunctionFactory.Standard, _quote(0.0)), disc


def _ql_cms_rate(ql_cms, c, tenor):
    index, pricer, _ = ql_cms
    coupon = ql.CmsCoupon(_d(c.period.payment), NOTIONAL, _d(c.period.start), _d(c.period.end), 2,
                          index(tenor), 1.0, 0.0, ql.Date(), ql.Date(), THIRTY_E)
    coupon.setPricer(pricer)
    return coupon.rate()


def _ql_steepener_rate(ql_cms, c, rho, floor, cap):
    index, pricer, disc = ql_cms
    spread = ql.SwapSpreadIndex("30-2", index(30), index(2))
    coupon = ql.CappedFlooredCmsSpreadCoupon(
        _d(c.period.payment), NOTIONAL, _d(c.period.start), _d(c.period.end), 2, spread, 4.0, 0.0,
        cap, floor, ql.Date(), ql.Date(), THIRTY_E)
    coupon.setPricer(ql.LognormalCmsSpreadPricer(pricer, _quote(rho), disc, 32))
    return coupon.rate()


def test_forward_starting_swap_trade_matches_quantlib(ql_market, curves):
    disc = ql.YieldTermStructureHandle(ql_market[0])
    index = ql.Euribor6M(ql.YieldTermStructureHandle(ql_market[1]))
    ours = make_swap_trade(V, "10Y", 0.031, NOTIONAL, payer=False, forward_start="2Y")
    theirs = ql.MakeVanillaSwap(
        ql.Period("10Y"), index, 0.031, ql.Period(0, ql.Days), nominal=NOTIONAL,
        swapType=ql.Swap.Receiver, effectiveDate=_d(ours.swap.fixed_schedule[0].start),
        fixedLegDayCount=THIRTY_E, pricingEngine=ql.DiscountingSwapEngine(disc))
    assert ours.pv_eur(Market(*curves)) == pytest.approx(theirs.NPV(), abs=1.0)


def test_cms_leg_matches_quantlib(ql_cms, flat_vol_market):
    trade = make_cms_swap(V, "10Y", "10Y", NOTIONAL)
    theirs = sum(_ql_cms_rate(ql_cms, c, 10) * NOTIONAL * c.accrual * c.discount
                 for c in trade.coupons(flat_vol_market))
    assert trade.structured_leg_eur(flat_vol_market) == pytest.approx(theirs, rel=2e-4)


def test_cms30_gap_to_quantlib_is_its_normalisation(ql_cms, flat_vol_market):
    """QuantLib divides by G(F), we divide by E[G(S)], which is what makes the
    payment measure a probability. Undoing that recovers its number."""
    c = make_cms_swap(V, "10Y", "30Y", NOTIONAL).coupons(flat_vol_market)[-1]
    forward, cms = c.forwards[0], c.cms_rates[0]
    expiry = (c.fixing - V).days / 365.0
    mapping = AnnuityMapping(30, (c.period.payment - c.period.start).days / 365.0)
    z = np.linspace(-8.0, 8.0, 20001)
    w = np.exp(-0.5 * z * z)
    mean_g = (w * mapping(forward + FLAT_VOL * np.sqrt(expiry) * z)).sum() / w.sum()
    theirs = _ql_cms_rate(ql_cms, c, 30) - forward
    assert theirs - (cms - forward) > 1.5e-4                       # a real gap, 1.8 bp
    assert (cms - forward) * mean_g / mapping(forward) == pytest.approx(theirs, abs=0.05e-4)


@pytest.mark.parametrize("rho", [0.5, 0.75, 0.9])
def test_steepener_matches_quantlib(ql_cms, flat_vol_market, rho):
    """Same option formula as QuantLib to 0.001 bp once it is fed QuantLib's
    CMS rates; the full copula leg stays within 1%."""
    trade = make_steepener(V, "10Y", NOTIONAL, leverage=4.0, floor=0.0, cap=0.06, rho=rho)
    theirs = 0.0
    for c in trade.coupons(flat_vol_market):
        rate = _ql_steepener_rate(ql_cms, c, rho, 0.0, 0.06)
        theirs += rate * NOTIONAL * c.accrual * c.discount
        if c.fixing > V:
            def call(k):
                return spread_option_normal(
                    _ql_cms_rate(ql_cms, c, 30), _ql_cms_rate(ql_cms, c, 2), FLAT_VOL, FLAT_VOL,
                    rho, k, (c.fixing - V).days / 365.0)
            assert 4.0 * (call(0.0) - call(0.015)) == pytest.approx(rate, abs=1e-7)
    assert trade.structured_leg_eur(flat_vol_market) == pytest.approx(theirs, rel=0.01)
