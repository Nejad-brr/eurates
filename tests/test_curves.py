from datetime import date

import numpy as np
import pytest

from eurates.curves.curve import Curve
from eurates.data.synthetic import (
    SAMPLE_ESTR_OIS,
    SAMPLE_EURIBOR6M_DEPOSIT,
    SAMPLE_EURIBOR6M_IRS,
    SAMPLE_VALUATION_DATE,
    sample_market,
)
from eurates.instruments.linear import make_deposit, make_irs, make_ois

VAL = SAMPLE_VALUATION_DATE
TOL_BP = 0.01  # acceptance: every calibration instrument reprices within 0.01 bp


# --------------------------------------------------------------------- #
# Curve object
# --------------------------------------------------------------------- #
def _flat_curve(rate=0.02, interpolation="log_linear"):
    dates = [VAL, date(2027, 7, 3), date(2031, 7, 3), date(2056, 7, 3)]
    curve_tmp = Curve(VAL, dates, np.zeros(4), interpolation)
    log_dfs = -rate * curve_tmp.node_times
    return Curve(VAL, dates, log_dfs, interpolation)


@pytest.mark.parametrize("interp", ["log_linear", "monotone_cubic"])
def test_flat_curve_recovers_rate(interp):
    c = _flat_curve(0.02, interp)
    assert c.zero_rate(5.0) == pytest.approx(0.02, abs=1e-10)
    assert c.instantaneous_forward(7.0) == pytest.approx(0.02, abs=1e-6)
    assert c.df(0.0) == pytest.approx(1.0)


def test_df_decreasing_on_flat_curve():
    c = _flat_curve()
    ts = np.linspace(0.01, 35, 200)
    dfs = [c.df(t) for t in ts]
    assert all(a > b for a, b in zip(dfs[:-1], dfs[1:]))


# --------------------------------------------------------------------- #
# Bootstrap: the acceptance tests of milestone 1
# --------------------------------------------------------------------- #
@pytest.fixture(scope="module", params=["log_linear", "monotone_cubic"])
def market(request):
    estr, euribor = sample_market(VAL, interpolation=request.param)
    return request.param, estr, euribor


def test_ois_reprice(market):
    _, estr, _ = market
    for tenor, quote in SAMPLE_ESTR_OIS.items():
        ins = make_ois(VAL, tenor, quote)
        error_bp = abs(ins.par_rate(estr) - quote) * 1e4
        assert error_bp < TOL_BP, f"OIS {tenor}: {error_bp:.4f} bp"


def test_euribor_reprice(market):
    _, estr, euribor = market
    for tenor, quote in SAMPLE_EURIBOR6M_DEPOSIT.items():
        ins = make_deposit(VAL, tenor, quote)
        assert abs(ins.par_rate(euribor) - quote) * 1e4 < TOL_BP
    for tenor, quote in SAMPLE_EURIBOR6M_IRS.items():
        ins = make_irs(VAL, tenor, quote)
        error_bp = abs(ins.par_rate(euribor, estr) - quote) * 1e4
        assert error_bp < TOL_BP, f"IRS {tenor}: {error_bp:.4f} bp"


def test_no_arbitrage_positive_forwards(market):
    _, estr, euribor = market
    ts = np.linspace(0.05, 30.0, 400)
    for curve in (estr, euribor):
        dfs = np.array([curve.df(t) for t in ts])
        assert np.all(np.diff(dfs) < 0), "discount factors must be decreasing"


def test_multi_curve_basis_is_positive(market):
    # Euribor 6M forwards should sit above ESTR forwards (credit/liquidity basis)
    _, estr, euribor = market
    d1, d2 = date(2029, 7, 9), date(2030, 1, 9)
    basis = euribor.forward_rate(d1, d2) - estr.forward_rate(d1, d2)
    assert basis > 0


def test_interpolation_changes_forwards_not_calibration():
    """Both schemes reprice the quotes exactly, yet imply different forwards
    between pillars: THE pedagogical point of milestone 1."""
    estr_ll, _ = sample_market(VAL, "log_linear")
    estr_mc, _ = sample_market(VAL, "monotone_cubic")
    # same DF at the pillars (calibration), different in between
    t_pillar = estr_ll.node_times[10]
    assert estr_ll.df(t_pillar) == pytest.approx(estr_mc.df(t_pillar), abs=5e-6)
    mid = 0.5 * (estr_ll.node_times[10] + estr_ll.node_times[11])
    f_ll = estr_ll.instantaneous_forward(mid)
    f_mc = estr_mc.instantaneous_forward(mid)
    assert f_ll != pytest.approx(f_mc, abs=1e-6)
