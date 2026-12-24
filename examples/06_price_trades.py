"""Price whole trades: PV in EUR, DV01, vega, correlation risk.

Synthetic market. Replace `sample_quotes()` with your own `MarketQuotes`."""
from eurates.products import (
    make_cms_swap, make_steepener, make_swap_trade, make_swaption_trade, risk_summary,
    sample_quotes,
)

quotes = sample_quotes()
market = quotes.market()
day, notional = quotes.valuation_date, 10e6

steepener = make_steepener(day, "10Y", notional, leverage=4.0, floor=0.0, cap=0.06, rho=0.75)
trades = {
    "Payer swap 10Y at 2.50%": make_swap_trade(day, "10Y", 0.025, notional),
    "Payer swaption 5Y10Y at 3%": make_swaption_trade(day, "5Y", "10Y", 0.03, notional),
    "CMS 10Y swap, 10Y": make_cms_swap(day, "10Y", "10Y", notional),
    "Steepener 10Y, 4x(30Y-2Y), 0/6%": steepener,
}

print(f"EUR 10m, {day}\n{'':34}{'PV':>12}{'DV01':>10}{'Vega/bp':>10}{'Corr/pt':>10}")
for name, trade in trades.items():
    r = risk_summary(trade, quotes)
    corr = "-" if r.correlation_eur_per_pt is None else f"{r.correlation_eur_per_pt:,.0f}"
    print(f"{name:34}{r.pv_eur:12,.0f}{r.dv01_eur:10,.0f}{r.vega_eur_per_bp:10,.0f}{corr:>10}")

print(f"\nSteepener fair spread: Euribor {steepener.fair_funding_spread(market) * 1e4:+.1f} bp")
print(f"{'fixing':12}{'CMS30':>8}{'CMS2':>8}{'coupon':>8}{'years past curve':>18}")
for c in steepener.coupons(market):
    print(f"{c.fixing!s:12}{c.cms_rates[0]:8.3%}{c.cms_rates[1]:8.3%}{c.expected_rate:8.3%}"
          f"{c.beyond_curve_years:18.1f}")
