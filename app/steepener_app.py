"""Interactive steepener demo (Streamlit).

Run from the repo root:   streamlit run app/steepener_app.py

Sliders move the market (parallel shift, 2s30s re-steepening, ATM vol,
correlation); the app re-bootstraps the curves, recalibrates the two
relevant smiles, recomputes the CMS-adjusted forwards and reprices the
5Y-expiry CMS 30Y-2Y structures live. The point of the demo: SEE which
market moves the product actually responds to (spoiler: correlation and
the slope -- not the level).

The pricing logic lives in `compute_scenario`, importable and testable
without streamlit.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np

from eurates.cms.convexity import AnnuityMapping, cms_rate
from eurates.cms.spread import (SmileMarginal, capped_floored_spread_coupon,
                                spread_option_copula)
from eurates.curves.market import build_eur_market
from eurates.data.synthetic import (SABR_BETA, SABR_SHIFT, SAMPLE_ESTR_OIS,
                                    SAMPLE_EURIBOR6M_DEPOSIT,
                                    SAMPLE_EURIBOR6M_IRS,
                                    SAMPLE_VALUATION_DATE, _true_atm_vol,
                                    _true_nu, _true_rho)
from eurates.instruments.swaption import make_swaption
from eurates.vol.calibration import SABRParams
from eurates.vol.sabr import alpha_from_atm


def _slope_bump(tenor: str, slope_bp: float) -> float:
    """Linear re-steepening: -slope/2 at 2Y, +slope/2 at 30Y, pivot ~10Y."""
    years = {"W": 1 / 52, "M": 1 / 12, "Y": 1.0}[tenor[-1]] * float(tenor[:-1])
    return (np.clip((years - 10.0) / 20.0, -0.5, 0.5)) * slope_bp * 1e-4


def compute_scenario(parallel_bp: float = 0.0, slope_bp: float = 0.0,
                     vol_bp: float = 0.0, rho: float = 0.75) -> dict:
    val = SAMPLE_VALUATION_DATE
    bump = lambda quotes: {
        t: q + parallel_bp * 1e-4 + _slope_bump(t, slope_bp)
        for t, q in quotes.items()
    }
    estr, euribor = build_eur_market(val, bump(SAMPLE_ESTR_OIS),
                                     bump(SAMPLE_EURIBOR6M_DEPOSIT),
                                     bump(SAMPLE_EURIBOR6M_IRS))

    def smile(swap_tenor: str, n_pay: int):
        swpt = make_swaption(val, "5Y", swap_tenor, strike=0.02)
        fwd = swpt.forward(euribor, estr)
        t_exp = swpt.expiry_time(estr)
        atm = _true_atm_vol(t_exp) + vol_bp * 1e-4
        rho_s, nu = _true_rho(float(swap_tenor[:-1])), _true_nu(t_exp)
        alpha = alpha_from_atm(atm, fwd, t_exp, SABR_BETA, rho_s, nu, SABR_SHIFT)
        params = SABRParams(alpha, SABR_BETA, rho_s, nu, SABR_SHIFT, fwd, t_exp)
        adj = cms_rate(params, AnnuityMapping(n_pay, 1.0))
        return params, adj

    p30, cms30 = smile("30Y", 30)
    p2, cms2 = smile("2Y", 2)
    m30 = SmileMarginal(p30, mapping=AnnuityMapping(30, 1.0))
    m2 = SmileMarginal(p2, mapping=AnnuityMapping(2, 1.0))

    return {
        "fwd30": p30.forward, "fwd2": p2.forward,
        "cms30": cms30, "cms2": cms2,
        "raw_spread_bp": (p30.forward - p2.forward) * 1e4,
        "cms_spread_bp": (cms30 - cms2) * 1e4,
        "caplet_bp": spread_option_copula(m30, m2, rho, strike=0.0) * 1e4,
        "coupon_pct": capped_floored_spread_coupon(
            m30, m2, rho, leverage=4.0, floor=0.0, cap=0.06) * 100,
    }


def main():
    import streamlit as st

    st.set_page_config(page_title="CMS 30Y-2Y steepener", layout="wide")
    st.title("CMS 30Y–2Y steepener — live repricing")
    st.caption("eurates demo · synthetic market · 5Y expiry · "
               "coupon = min(max(4×(CMS30−CMS2), 0%), 6%)")

    c1, c2, c3, c4 = st.columns(4)
    parallel = c1.slider("Parallel shift (bp)", -100, 100, 0, 5)
    slope = c2.slider("2s30s re-steepening (bp)", -60, 60, 0, 5)
    vol = c3.slider("ATM vol shift (bp)", -30, 30, 0, 1)
    rho = c4.slider("CMS correlation ρ", -0.50, 0.99, 0.75, 0.01)

    with st.spinner("Re-bootstrapping curves, recalibrating smiles..."):
        out = compute_scenario(parallel, slope, vol, rho)

    m1, m2c, m3, m4 = st.columns(4)
    m1.metric("Fwd spread (bp)", f"{out['raw_spread_bp']:+.1f}")
    m2c.metric("CMS-adj. spread (bp)", f"{out['cms_spread_bp']:+.1f}",
               f"{out['cms_spread_bp'] - out['raw_spread_bp']:+.1f} convexity")
    m3.metric("Spread caplet K=0 (bp)", f"{out['caplet_bp']:.1f}")
    m4.metric("Steepener coupon", f"{out['coupon_pct']:.2f} %")

    st.markdown(
        f"CMS 30Y: **{out['cms30']*100:.3f}%** (fwd {out['fwd30']*100:.3f}%) · "
        f"CMS 2Y: **{out['cms2']*100:.3f}%** (fwd {out['fwd2']*100:.3f}%)"
    )
    st.info("Move each slider and watch: the coupon barely reacts to the "
            "parallel shift, but responds strongly to the slope and to ρ — "
            "the product is a slope/correlation trade, not a duration trade.")


if __name__ == "__main__":
    main()
