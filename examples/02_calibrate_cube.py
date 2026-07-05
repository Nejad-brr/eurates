"""Milestone 2 demo: calibrate the swaption cube and inspect the smiles.

Run:  PYTHONPATH=. python examples/02_calibrate_cube.py
"""
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from eurates.data.synthetic import SAMPLE_VALUATION_DATE, sample_swaption_market

cube, quotes, estr, euribor = sample_swaption_market(SAMPLE_VALUATION_DATE)

# ------------------------------------------------------------------ #
# 1. calibration report
# ------------------------------------------------------------------ #
print(f"{'expiry x tenor':>15} {'fwd':>8} {'alpha':>8} {'rho':>7} {'nu':>6} "
      f"{'ATM(bp)':>8} {'rmse(bp)':>9}")
for (e, t), q in quotes.items():
    p = q["fit"].params
    print(f"{e+' x '+t:>15} {q['forward']*100:7.3f}% {p.alpha:8.4f} {p.rho:7.3f} "
          f"{p.nu:6.3f} {p.vol(p.forward)*1e4:8.1f} {q['fit'].rmse_bp:9.5f}")

# ------------------------------------------------------------------ #
# 2. smiles: market points vs calibrated SABR, incl. negative strikes
# ------------------------------------------------------------------ #
nodes = [("3M", "2Y"), ("1Y", "10Y"), ("5Y", "10Y"), ("10Y", "30Y")]
fig, axes = plt.subplots(2, 2, figsize=(12, 8), sharey=False)

for ax, node in zip(axes.ravel(), nodes):
    q = quotes[node]
    p = q["fit"].params
    lo = min(q["strikes"].min(), -0.005)          # extend into negative strikes
    ks = np.linspace(lo, q["strikes"].max() + 0.005, 250)
    ax.plot(ks * 100, [p.vol(k) * 1e4 for k in ks], lw=1.6,
            label="shifted SABR (calibrated)")
    ax.plot(q["strikes"] * 100, q["vols"] * 1e4, "ko", ms=5, label="market quotes")
    ax.axvline(q["forward"] * 100, color="grey", lw=0.8, ls="--")
    ax.axvline(0.0, color="red", lw=0.8, ls=":", alpha=0.6)
    ax.set_title(f"{node[0]} x {node[1]}   (F = {q['forward']*100:.2f}%, "
                 f"rho = {p.rho:.2f}, nu = {p.nu:.2f})", fontsize=10)
    ax.set_xlabel("strike (%)")
    ax.set_ylabel("normal vol (bp/yr)")
    ax.grid(alpha=0.3)
axes[0, 0].legend(frameon=False, fontsize=9)
fig.suptitle("EUR swaption smiles: shifted SABR fit "
             "(dotted red line = 0% strike, reachable thanks to the shift)")
fig.tight_layout()
fig.savefig("examples/sabr_smiles.png", dpi=150)
print("\nChart written to examples/sabr_smiles.png")
