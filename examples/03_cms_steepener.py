"""Milestone 3 demo: CMS convexity adjustments and the 30Y-2Y steepener.

Run:  PYTHONPATH=. python examples/03_cms_steepener.py
"""
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from eurates.cms.convexity import (AnnuityMapping, cms_rate,
                                   convexity_adjustment,
                                   convexity_adjustment_hagan)
from eurates.cms.spread import (SmileMarginal, capped_floored_spread_coupon,
                                implied_correlation, spread_option_copula,
                                spread_option_normal)
from eurates.data.synthetic import SAMPLE_VALUATION_DATE, sample_swaption_market

cube, quotes, estr, euribor = sample_swaption_market(SAMPLE_VALUATION_DATE)

# ------------------------------------------------------------------ #
# 1. convexity adjustments across expiries (replication vs quick formula)
# ------------------------------------------------------------------ #
print(f"{'node':>10} {'fwd':>8} {'CMS rate':>9} {'CA repl':>9} {'CA Hagan':>9}")
adjustments = {}
for exp_tenor in ["1Y", "2Y", "5Y", "10Y"]:
    for swap_tenor, n_pay in (("2Y", 2), ("30Y", 30)):
        p = quotes[(exp_tenor, swap_tenor)]["fit"].params
        mapping = AnnuityMapping(n_payments=n_pay, payment_delay=1.0)
        ca = convexity_adjustment(p, mapping)
        ca_h = convexity_adjustment_hagan(p, mapping)
        adjustments[(exp_tenor, swap_tenor)] = (p, ca, ca_h)
        print(f"{exp_tenor+'x'+swap_tenor:>10} {p.forward*100:7.3f}% "
              f"{(p.forward+ca)*100:8.3f}% {ca*1e4:8.1f}bp {ca_h*1e4:8.1f}bp")

# ------------------------------------------------------------------ #
# 2. the steepener: 5Y expiry, CMS30Y - CMS2Y
# ------------------------------------------------------------------ #
p30 = quotes[("5Y", "30Y")]["fit"].params
p2 = quotes[("5Y", "2Y")]["fit"].params
map30 = AnnuityMapping(30, 1.0)
map2 = AnnuityMapping(2, 1.0)
cms30, cms2 = cms_rate(p30, map30), cms_rate(p2, map2)
print(f"\n5Y-expiry CMS forwards: 30Y {cms30*100:.3f}%  |  2Y {cms2*100:.3f}%")
print(f"raw fwd spread: {(p30.forward-p2.forward)*1e4:+.1f} bp  ->  "
      f"CMS-adjusted spread: {(cms30-cms2)*1e4:+.1f} bp   (convexity flips the sign!)")

m30 = SmileMarginal(p30, mean=cms30)
m2 = SmileMarginal(p2, mean=cms2)
sig30, sig2 = p30.vol(p30.forward), p2.vol(p2.forward)

rhos = np.linspace(-0.5, 0.99, 60)
copula_px = [spread_option_copula(m30, m2, r, strike=0.0) * 1e4 for r in rhos]
normal_px = [spread_option_normal(cms30, cms2, sig30, sig2, r, 0.0, 5.0) * 1e4
             for r in rhos]

fig, ax = plt.subplots(figsize=(10, 5.5))
ax.plot(rhos, copula_px, lw=1.8, label="Gaussian copula, SABR marginals")
ax.plot(rhos, normal_px, lw=1.4, ls="--", label="bivariate normal (ATM vols)")
ax.set_xlabel("correlation rho")
ax.set_ylabel("spread caplet premium (bp, undiscounted)")
ax.set_title("CMS 30Y-2Y spread caplet, 5Y expiry, strike 0%:\n"
             "the price is (almost) a pure bet on correlation")
ax.grid(alpha=0.3)
ax.legend(frameon=False)
fig.tight_layout()
fig.savefig("examples/steepener_vs_correlation.png", dpi=150)
print("\nChart written to examples/steepener_vs_correlation.png")

# a full coupon: min(max(4 x (CMS30 - CMS2), 0%), 6%) at rho = 0.75
coupon = capped_floored_spread_coupon(m30, m2, rho=0.75, leverage=4.0,
                                      floor=0.0, cap=0.06)
print(f"\nSteepener coupon E[min(max(4x(S30-S2), 0%), 6%)] at rho=0.75: "
      f"{coupon*100:.2f}%  (floor 0%, cap 6%)")

# implied correlation: invert a hypothetical market premium of 60 bp
rho_imp = implied_correlation(0.0060, m30, m2, strike=0.0)
print(f"Implied correlation from a 60bp market premium: {rho_imp:.3f}")
