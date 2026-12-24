"""Real end-of-day EUR curves from free public data (no API key).

    python examples/05_public_market.py            # latest complete day
    python examples/05_public_market.py 2026-12-22

Needs network on first run; files are then cached in data/private/.
"""
import sys
from datetime import date

from eurates.data.public_market import load_public_market, swaption_vols
from eurates.data.public_sources import dtcc_trades, latest_complete_day
from eurates.instruments.swaption import make_swaption

day = date.fromisoformat(sys.argv[1]) if len(sys.argv) > 1 else latest_complete_day(date.today())
trades = dtcc_trades(day)
mkt = load_public_market(day, trades=trades)

fixing = "n/a" if mkt.estr_fixing is None else f"{mkt.estr_fixing:.3%}"
print(f"{day}  ESTR {fixing}  Euribor 6M {mkt.euribor6m_fixing:.3%}\n")
print("tenor   ESTR OIS  trades  IQR bp | Euribor 6M  trades  IQR bp")
for tenor in sorted(mkt.ois.keys() | mkt.irs.keys(), key=lambda t: int(t[:-1])):
    cells = [f"{q.rate:9.3%} {q.n_trades:7d} {q.iqr_bp:7.1f}" if q else " " * 25
             for q in (mkt.ois.get(tenor), mkt.irs.get(tenor))]
    print(f"{tenor:>4}  {cells[0]} | {cells[1]}")
print()
for expiry, tenor in (("5Y", "2Y"), ("5Y", "10Y"), ("5Y", "30Y")):
    fwd = make_swaption(day, expiry, tenor, 0.0).forward(mkt.euribor, mkt.estr)
    print(f"forward {expiry}x{tenor}: {fwd:.3%}")
print("\nSwaption vols implied by trades (indicative):")
for v in sorted(swaption_vols(trades, mkt), key=lambda v: (v.expiry_months, v.tenor_years)):
    print(f"  {v.expiry_months:3d}M x {v.tenor_years:2d}Y  K-F {v.moneyness_bp:+6.1f} bp"
          f"  vol {v.normal_vol_bp:5.1f} bp")
print("\nWarnings:", *(mkt.warnings or ["none"]), sep="\n  ")
