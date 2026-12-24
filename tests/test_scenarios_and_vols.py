from dataclasses import replace

import numpy as np
import pytest

from eurates.instruments.swaption import make_swaption
from eurates.products import (
    Scenario, make_cms_swap, make_steepener, make_swap_trade, make_swaption_trade, risk_summary,
    sample_quotes, sample_vol_grid, scenario_breakdown, scenario_pv, with_vols,
)

N = 10e6


@pytest.fixture(scope="module")
def quotes():
    return sample_quotes()


# --------------------------------------------------------------------- #
# vols typed by the user
# --------------------------------------------------------------------- #
def test_sample_grid_rebuilds_the_sample_cube(quotes):
    trade = make_swaption_trade(quotes.valuation_date, "4Y", "7Y", 0.035, N)
    rebuilt = with_vols(quotes, sample_vol_grid())
    assert trade.pv_eur(rebuilt.market()) == pytest.approx(trade.pv_eur(quotes.market()), rel=1e-6)


def test_typed_vol_is_the_vol_used(quotes):
    grid = sample_vol_grid()
    atm = grid.atm_bp.copy()
    i, j = grid.expiries.index("5Y"), grid.tenors.index("10Y")
    atm[i, j] = 95.0
    moved = replace(quotes, irs={k: v + 0.01 for k, v in quotes.irs.items()})  # other curves
    market = with_vols(moved, replace(grid, atm_bp=atm)).market()
    forward = make_swaption(quotes.valuation_date, "5Y", "10Y", 0.0).forward(market.euribor,
                                                                            market.estr)
    trade = make_swaption_trade(quotes.valuation_date, "5Y", "10Y", forward, N)
    assert trade.normal_vol(market) == pytest.approx(95e-4, abs=1e-9)


@pytest.mark.parametrize("name, value", [
    ("atm_bp", np.nan), ("atm_bp", 0.0), ("atm_bp", 8000.0), ("rho", 1.0), ("nu", -0.1)])
def test_unusable_vol_grid_is_refused(quotes, name, value):
    grid = sample_vol_grid()
    table = getattr(grid, name).copy()
    table[0, 0] = value
    with pytest.raises(ValueError, match=name):
        with_vols(quotes, replace(grid, **{name: table}))


# --------------------------------------------------------------------- #
# scenarios
# --------------------------------------------------------------------- #
def test_slope_moves_the_30y_against_the_2y_by_its_size():
    s = Scenario(parallel_bp=10.0, slope_bp=20.0)
    assert s.quote_shift("30Y") - s.quote_shift("2Y") == pytest.approx(20e-4)
    assert (s.quote_shift("30Y") + s.quote_shift("2Y")) / 2 == pytest.approx(10e-4)
    assert s.quote_shift("6M") == s.quote_shift("1W") == s.quote_shift("2Y")
    assert s.quote_shift("40Y") == s.quote_shift("30Y")


def test_one_bp_scenario_is_the_dv01(quotes):
    trade = make_cms_swap(quotes.valuation_date, "5Y", "10Y", N)
    risk = risk_summary(trade, quotes)
    out = scenario_breakdown(trade, quotes, Scenario(parallel_bp=1.0))
    assert out["total"] == out["parallel_bp"] == pytest.approx(risk.dv01_eur, abs=0.01)
    assert out["cross"] == 0.0


def test_breakdown_adds_up(quotes):
    trade = make_steepener(quotes.valuation_date, "3Y", N, leverage=4.0, floor=0.0, cap=0.06,
                           rho=0.75)
    move = Scenario(parallel_bp=25.0, slope_bp=30.0, vol_bp=5.0, correlation_pts=-10.0)
    out = scenario_breakdown(trade, quotes, move)
    assert sum(v for k, v in out.items() if k != "total") == pytest.approx(out["total"])
    assert out["total"] == pytest.approx(
        scenario_pv(trade, quotes, move) - trade.pv_eur(quotes.market()))
    assert out["slope_bp"] > 0.0 and out["correlation_pts"] > 0.0  # what the trade is for


def test_correlation_scenario(quotes):
    swap = make_swap_trade(quotes.valuation_date, "5Y", 0.02, N)
    assert scenario_breakdown(swap, quotes, Scenario(correlation_pts=50.0))["total"] == 0.0
    steepener = make_steepener(quotes.valuation_date, "2Y", N, leverage=4.0, floor=0.0, cap=0.06,
                               rho=0.75)
    with pytest.raises(ValueError, match="correlation"):
        scenario_pv(steepener, quotes, Scenario(correlation_pts=30.0))
