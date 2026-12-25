# eurates

A pedagogical EUR rates pricing library, built from scratch in pure
NumPy/SciPy. The end goal of the project is to price, from first
principles, a **capped CMS 30Y–2Y steepener**: multi-curve bootstrapping,
shifted-SABR swaption cube calibration, CMS convexity by static swaption
replication, and a spread-option pricer — plus a sovereign-curve
relative-value toolkit (NSS, PCA butterflies, carry & roll-down).

Every design choice is documented in the code and derived in the
accompanying technical note. Calibration instruments must reprice to
< 0.01 bp before a milestone is considered done.

## Status

| Milestone | Content | Status |
|---|---|---|
| 1 | Conventions, TARGET calendar, schedules, multi-curve bootstrap (ESTR discounting, Euribor 6M projection), log-linear vs monotone-cubic interpolation | ✅ done |
| 2 | Bachelier pricer, shifted SABR (Hagan, normal vols), ATM-exact calibration, swaption cube with parameter interpolation | ✅ done |
| 3 | CMS convexity by static replication (piecewise-linear swaption portfolio), Hagan quick formula, CMS 30Y–2Y spread options (bivariate normal + Gaussian copula on SABR marginals, implied correlation), capped/floored steepener coupon | ✅ done |
| 4 | Key-rate DV01 by quote bump-and-reprice, vega buckets on the cube, sovereign RV toolkit (NSS, PCA-neutral butterflies, carry & roll-down), LaTeX technical note, Streamlit steepener demo | ✅ done |

## Quickstart

```bash
pip install -e .
pytest                        # curves reprice < 0.01 bp, smiles recover exactly,
                              # curves, swaptions and CMS convexity match QuantLib
python examples/01_build_curves.py    # ... 02, 03, 04
streamlit run app/desk_app.py         # desk app: market, pricer, risk, scenarios
```

```python
from eurates.data.synthetic import sample_market

estr, euribor6m = sample_market()          # bootstraps both curves
estr.df(10.0)                              # 10Y discount factor
euribor6m.forward_rate(d1, d2)             # 6M Euribor forward
```

## Desk app (0.4.0)

```bash
pip install -e ".[app]"
streamlit run app/desk_app.py
```

Runs locally, in French. Four tabs need no API key: **Marché** (synthetic or
public curves, editable quotes and vols), **Pricer**, **Risque**, **Scénarios**.
A fifth, **Assistant**, answers questions in plain words on the market you loaded.
It is optional: it needs `ANTHROPIC_API_KEY` and an environment where `deskagent` is
installed (`../deskagent/.venv/bin/streamlit run app/desk_app.py`), and each question
is a paid API call.

**Mes cotations** (in **Marché**) prices on your own levels: paste tenor and rate from a
spreadsheet, set the date and the Euribor fixing. Prices stay red until you confirm them.

### Online demo

`web/build.py` packs the app into one static page that runs in the visitor's browser
(Streamlit on Pyodide, through [stlite](https://github.com/whitphx/stlite)): no install, no
server, no API key, and typed quotes never leave the browser.

```bash
python web/build.py
python -m http.server --directory web/dist 8765 --bind 127.0.0.1
```

Same engine, same prices. Differences: no public-data download, the Assistant tab replays four
recorded answers on the synthetic market instead of calling the API, and the per-maturity ladders
take one to two minutes. The Python runtime comes from `cdn.jsdelivr.net`, which a corporate
network may block.

### Trust levels

Every price carries a trust level:

- red: synthetic curves, or vols the user has not confirmed;
- orange: real inputs with a known weakness (thin quote, maturity far from any
  trade, unconfirmed smile, rates beyond the last quote, assumed correlation);
- green: no known weakness. Still indicative, not a tradable quote.

A steepener is never green: its correlation is an assumption.

Also new: `with_vols` (a vol cube from a typed grid), `Scenario` and
`scenario_breakdown`. Untraded ESTR tenors are now estimated from the Euribor
curve minus the interpolated basis; joining the traded points directly was up
to 1.7% off on the 20Y discount factor.

## Pricing whole trades (0.3.0)

`eurates.products` prices a swap, a swaption, a CMS swap and a capped/floored
CMS steepener over their full schedule, in EUR (`examples/06_price_trades.py`):

```python
from eurates.products import make_steepener, risk_summary, sample_quotes

quotes = sample_quotes()
trade = make_steepener(quotes.valuation_date, "10Y", 10e6,
                       leverage=4.0, floor=0.0, cap=0.06, rho=0.75)
risk_summary(trade, quotes)       # PV, DV01, vega, correlation risk
trade.coupons(quotes.market())    # one line per coupon
```

Read before using a number:

- **Conventions**: structured leg 30E/360, annual by default, fixed two TARGET
  days before each period and paid at its end, against Euribor 6M + spread.
- **Not covered**: callable or autocallable features, trades with past fixings,
  coupons fixing beyond the vol cube (refused). No credit, funding or bid/offer.
- **The curve beyond 30Y matters.** A CMS 30Y fixing in 9 years needs forwards
  out to 39 years. Without a 40Y quote they are flat, and 50 bp there moves a
  10Y 4x steepener by about 0.8% of notional. `beyond_curve_years` shows it
  coupon by coupon; the public loader uses the 40Y Euribor swap when it traded.
- **Risk** holds ATM normal vols fixed when curves move.
- **Checked against QuantLib** with a flat normal vol: swaps and swaptions to
  rounding, CMS 10Y leg to 0.02%, steepener leg to 1%. The steepener gap is
  mostly QuantLib's normalisation of the CMS measure change (see
  `test_cms30_gap_to_quantlib_is_its_normalisation`). With a smile, the only
  outside check is Monte Carlo.

## Changes in 0.2.0

- **CMS spread options were mispriced.** 0.1.0 translated each marginal to the
  CMS mean instead of reweighting it to the payment measure, so the copula
  contradicted the library's own CMS caplets by up to 7 bp. The reference
  steepener (5Y, 4x, 0/6%, rho 0.75) moves from **2.45% to 2.27%**.
  `SmileMarginal(params, mean=...)` is now `SmileMarginal(params, mapping)`.
- **Off-node smiles use the curve forward.** `cube.params_at(expiry, tenor, forward)`;
  blending node forwards was up to 7 bp off.
- **No extrapolation**: outside the calibrated grid the cube raises
  `OutsideCalibratedDomain`. Meaningless steepener terms raise `ValueError`.
- **QuantLib benchmark** in `tests/test_quantlib.py`.
- **Real end-of-day curves** from free public data (below).

Known limits: the Hagan wing is arbitrageable at 10Y expiry (see
`SmileMarginal.arbitrage_error`; CMS caplets are then met to about 2 bp only),
and correlation remains a flat input.

## Real curves from public data

```bash
pip install -e ".[market]"
python examples/05_public_market.py            # latest complete day
```

ESTR and Euribor 6M curves are built from the swaps reported to DTCC under US
rules, plus the ECB and Bundesbank fixings. Levels are **indicative**: medians
of the day's trades, each with its trade count and dispersion. There is no
smile and no correlation in these sources. Commercial use of Euribor needs an
EMMI licence; downloaded files stay in `data/private/` (gitignored).

## Design choices (milestone 1)

- **Multi-curve from day one.** The ESTR curve discounts all cash flows;
  the Euribor 6M curve is a pure projection ("pseudo-DF") curve calibrated
  with ESTR discounting held fixed.
- **Global least-squares bootstrap**, not sequential: interpolation-agnostic
  (mandatory for non-local schemes like monotone cubic), and the Jacobian
  is reused for market-quote risk in milestone 4.
- **Interpolation on ln P(t).** Log-linear (piecewise-constant forwards,
  arbitrage-proof by construction) as default; monotone cubic (PCHIP) to
  show the smoothness-vs-locality trade-off (Hagan & West 2006). See
  `examples/forwards_interpolation.png`.
- **Time conventions separated**: accrual time is leg-specific (ACT/360,
  30E/360), curve/expiry time is always ACT/365F.

## Course notes

Each milestone ships with a full course (in French) deriving the concepts
behind the code: see `docs/`.

## Data policy

All quotes shipped with the repo are **synthetic** (realistic shapes,
documented in `eurates/data/synthetic.py`). Real market data can be loaded
from local CSVs in `data/private/` (gitignored). No licensed data
(e.g. terminal exports) is ever committed.

## Deliverables

- `notes/technical_note.pdf` — 7-page research-style note: derivations,
  numerical results, validation summary, limitations.
- `docs/cours_0*.md` — full course notes (FR) for each milestone.
- `app/desk_app.py` — desk app (above).
- `app/steepener_app.py` — earlier single-coupon demo: live steepener repricer (curves re-bootstrapped
  and smiles recalibrated on each slider move).

## Roadmap

Jacobian-based key-rate risk validated
against the bump engine, ECB/Bundesbank data adapters for the RV layer.
