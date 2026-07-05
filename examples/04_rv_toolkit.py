"""Milestone 4 demo: the sovereign RV toolkit.

Run:  PYTHONPATH=. python examples/04_rv_toolkit.py
"""
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from eurates.data.synthetic import (SAMPLE_SOVEREIGN_TENORS,
                                    SAMPLE_SOVEREIGN_YIELDS,
                                    generate_rate_history)
from eurates.rv.carry import carry_rolldown
from eurates.rv.nss import fit_nss
from eurates.rv.pca import butterfly_weights, pca

t = SAMPLE_SOVEREIGN_TENORS

# 1. NSS fit and rich/cheap residuals
fit = fit_nss(t, SAMPLE_SOVEREIGN_YIELDS)
print(f"NSS fit rmse: {fit.rmse_bp:.2f} bp")
print("rich/cheap residuals (market - model, bp):")
for m, r in zip(t, fit.residuals_bp):
    flag = "  <- cheap" if r > 1 else ("  <- rich" if r < -1 else "")
    print(f"  {m:>5.2f}Y: {r:+6.2f}{flag}")

# 2. PCA and a 2s5s10s factor-neutral fly
changes = generate_rate_history()
res = pca(changes, t)
print(f"\nExplained variance: PC1 {res.explained_variance_ratio[0]:.1%}, "
      f"PC2 {res.explained_variance_ratio[1]:.1%}, "
      f"PC3 {res.explained_variance_ratio[2]:.1%}")
w = butterfly_weights(res, 3, 5, 7)  # 2Y, 5Y, 10Y
print(f"2s5s10s fly weights (level & slope neutral): "
      f"{w[0]:+.3f} / {w[1]:+.3f} / {w[2]:+.3f}")

# 3. carry & roll-down table (3M horizon, ESTR funding)
print(f"\n{'mat':>5} {'carry pa':>9} {'roll pa':>9} {'total pa':>9}  (bp, 3M horizon)")
for m in [2, 5, 10, 30]:
    out = carry_rolldown(fit.params, m, 0.25, funding_rate=0.019)
    print(f"{m:>4}Y {out['carry_pa_bp']:9.1f} {out['rolldown_pa_bp']:9.1f} "
          f"{out['total_pa_bp']:9.1f}")

# 4. chart: fitted curve + PCA loadings
fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12, 4.6))
tt = np.linspace(0.25, 30, 300)
ax1.plot(tt, fit.params(tt) * 100, lw=1.6, label="NSS fit")
ax1.plot(t, SAMPLE_SOVEREIGN_YIELDS * 100, "ko", ms=5, label="market yields")
ax1.set_title("Sovereign curve: NSS fit"); ax1.set_xlabel("maturity (Y)")
ax1.set_ylabel("yield (%)"); ax1.grid(alpha=0.3); ax1.legend(frameon=False)
for k, name in enumerate(["PC1 level", "PC2 slope", "PC3 curvature"]):
    ax2.plot(t, res.loadings[:, k], marker="o", ms=4, lw=1.4, label=name)
ax2.axhline(0, color="grey", lw=0.8)
ax2.set_title("PCA loadings of daily curve moves"); ax2.set_xlabel("maturity (Y)")
ax2.grid(alpha=0.3); ax2.legend(frameon=False)
fig.tight_layout(); fig.savefig("examples/rv_toolkit.png", dpi=150)
print("\nChart written to examples/rv_toolkit.png")
