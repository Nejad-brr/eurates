"""Independent benchmark: the same inputs priced by QuantLib.

The other suites check eurates against itself and closed forms; this one is
the only outside opinion. Installed with the `dev` extra."""
import numpy as np
import pytest

from eurates.cms.convexity import AnnuityMapping, convexity_adjustment
from eurates.data.synthetic import (
    SAMPLE_ESTR_OIS,
    SAMPLE_EURIBOR6M_DEPOSIT,
    SAMPLE_EURIBOR6M_IRS,
    SAMPLE_VALUATION_DATE,
    sample_market,
)
from eurates.instruments.swaption import make_swaption
from eurates.vol.calibration import SABRParams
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
