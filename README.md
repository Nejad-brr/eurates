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
pytest                        # 55 tests: curves reprice < 0.01 bp, smiles recover
                              # exactly, replication & risk validated vs closed forms
python examples/01_build_curves.py    # ... 02, 03, 04
streamlit run app/steepener_app.py    # interactive steepener repricer
python examples/01_build_curves.py
```

```python
from eurates.data.synthetic import sample_market

estr, euribor6m = sample_market()          # bootstraps both curves
estr.df(10.0)                              # 10Y discount factor
euribor6m.forward_rate(d1, d2)             # 6M Euribor forward
```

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
- `app/steepener_app.py` — live steepener repricer (curves re-bootstrapped
  and smiles recalibrated on each slider move).

## Roadmap

QuantLib benchmarking in CI, Jacobian-based key-rate risk validated
against the bump engine, ECB/Bundesbank data adapters for the RV layer.
