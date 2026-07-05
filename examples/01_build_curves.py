"""Milestone 1 demo: bootstrap the EUR multi-curve setup and visualise
what the interpolation choice does to the forward curve.

Run:  python examples/01_build_curves.py
"""
from datetime import date

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from eurates.data.synthetic import SAMPLE_VALUATION_DATE, sample_market

VAL = SAMPLE_VALUATION_DATE

# ---------------------------------------------------------------- #
# 1. bootstrap under both interpolation schemes
# ---------------------------------------------------------------- #
estr_ll, euribor_ll = sample_market(VAL, "log_linear")
estr_mc, euribor_mc = sample_market(VAL, "monotone_cubic")

print(f"Valuation date: {VAL}\n")
print(f"{'pillar':>10} {'DF (ESTR)':>12} {'zero (ESTR)':>12} {'zero (E6M)':>12}")
for d in estr_ll.node_dates[1:]:
    print(
        f"{d.isoformat():>10} {estr_ll.df(d):12.6f} "
        f"{estr_ll.zero_rate(d)*100:11.3f}% {euribor_ll.zero_rate(d)*100:11.3f}%"
    )

# a couple of derived quantities a trader would eyeball
d1, d2 = date(2031, 7, 7), date(2032, 1, 7)
print(f"\n6M ESTR forward starting {d1}: {estr_ll.forward_rate(d1, d2)*100:.3f}%")
print(f"6M Euribor forward starting {d1}: {euribor_ll.forward_rate(d1, d2)*100:.3f}%")
print(f"=> Euribor6M/ESTR basis: {(euribor_ll.forward_rate(d1, d2)-estr_ll.forward_rate(d1, d2))*1e4:.1f} bp")

# ---------------------------------------------------------------- #
# 2. the pedagogical chart: instantaneous forwards, both schemes
# ---------------------------------------------------------------- #
ts = np.linspace(0.05, 30.0, 1500)
fwd_ll = [estr_ll.instantaneous_forward(t) * 100 for t in ts]
fwd_mc = [estr_mc.instantaneous_forward(t) * 100 for t in ts]

fig, ax = plt.subplots(figsize=(11, 5.5))
ax.plot(ts, fwd_ll, lw=1.2, label="log-linear on ln P  (piecewise-constant forwards)")
ax.plot(ts, fwd_mc, lw=1.6, label="monotone cubic on ln P  (smooth forwards)")
ax.plot(
    estr_ll.node_times[1:],
    [estr_ll.zero_rate(t) * 100 for t in estr_ll.node_times[1:]],
    "k.", ms=6, label="pillar zero rates (identical under both schemes)",
)
ax.set_title("ESTR instantaneous forwards: same calibration, different interpolation")
ax.set_xlabel("maturity (years)")
ax.set_ylabel("rate (%)")
ax.legend(frameon=False)
ax.grid(alpha=0.3)
fig.tight_layout()
fig.savefig("examples/forwards_interpolation.png", dpi=150)
print("\nChart written to examples/forwards_interpolation.png")
