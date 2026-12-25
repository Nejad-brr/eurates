"""Desk app: trust levels, quote editing, and a headless run of every tab."""
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("streamlit")
APP = Path(__file__).resolve().parents[1] / "app"
sys.path.insert(0, str(APP))

from streamlit.testing.v1 import AppTest  # noqa: E402

from desk import market_tab as mt  # noqa: E402
from desk.common import eur  # noqa: E402
from desk.quality import DataOrigin, Level, assess  # noqa: E402
from eurates.data.public_market import ParQuote, PublicMarket  # noqa: E402
from eurates.data.public_sources import SourceUnreachable  # noqa: E402
from eurates.data.synthetic import SAMPLE_VALUATION_DATE as DAY  # noqa: E402
from eurates.products import (  # noqa: E402
    make_steepener, make_swap_trade, make_swaption_trade, sample_quotes,
)

YEARS = (1, 2, 3, 4, 5, 7, 10, 15, 20, 25, 30)
REAL = dict(synthetic_curves=False, euribor_years=YEARS)
N = 10e6


@pytest.fixture(scope="module")
def market():
    return sample_quotes().market()


# --------------------------------------------------------------------- #
# trust levels
# --------------------------------------------------------------------- #
def test_synthetic_curves_are_never_better_than_red(market):
    q = assess(make_swap_trade(DAY, "10Y", 0.02, N), market, DataOrigin(euribor_years=YEARS))
    assert q.level is Level.RED


def test_swap_depends_only_on_quotes_around_its_maturity(market):
    swap = make_swap_trade(DAY, "10Y", 0.02, N)
    assert assess(swap, market, DataOrigin(**REAL)).level is Level.GREEN
    assert assess(swap, market, DataOrigin(**REAL, weak_euribor=frozenset({3, 30}))
                  ).level is Level.GREEN
    weak = assess(swap, market, DataOrigin(**REAL, weak_euribor=frozenset({10})))
    assert weak.level is Level.ORANGE and "10 ans" in weak.reasons[0]


def test_maturity_far_from_any_trade_is_orange(market):
    q = assess(make_swap_trade(DAY, "12Y", 0.02, N), market, DataOrigin(**REAL))
    assert q.level is Level.ORANGE and "interpolé" in q.reasons[0]


def test_option_needs_confirmed_vols(market):
    trade = make_swaption_trade(DAY, "5Y", "10Y", 0.03, N)
    assert assess(trade, market, DataOrigin(**REAL)).level is Level.RED
    atm = DataOrigin(**REAL, vols_confirmed=True)
    assert assess(trade, market, atm).level is Level.ORANGE
    full = DataOrigin(**REAL, vols_confirmed=True, smile_confirmed=True)
    assert assess(trade, market, full).level is Level.GREEN


def test_steepener_is_never_green(market):
    trade = make_steepener(DAY, "5Y", N, leverage=4.0, floor=0.0, cap=0.06, rho=0.75)
    q = assess(trade, market, DataOrigin(**REAL, vols_confirmed=True, smile_confirmed=True))
    assert q.level is Level.ORANGE
    assert any("corrélation" in r for r in q.reasons)
    assert any("au-delà de la dernière cotation" in r for r in q.reasons)


# --------------------------------------------------------------------- #
# quotes and formatting
# --------------------------------------------------------------------- #
def test_edited_quotes():
    base = {"10Y": 0.03, "30Y": 0.032}
    table = mt.quote_table(base, None, extra=True)
    assert mt.read_quotes(table, base) == (pytest.approx(base), [])
    table.loc["40Y", "Taux (%)"] = 3.0
    table.loc["10Y", "Taux (%)"] = None
    rates, changed = mt.read_quotes(table, base)
    assert rates == {"30Y": pytest.approx(0.032), "40Y": pytest.approx(0.03)}
    assert sorted(changed) == ["10Y", "40Y"]
    table.loc["30Y", "Taux (%)"] = 320.0
    with pytest.raises(ValueError, match="30Y"):
        mt.read_quotes(table, base)


def test_eur_format():
    assert eur(-1234567.8) == "-1\u202f234\u202f568\u00a0€"
    assert eur(-0.2) == eur(0.2) == "0\u00a0€"


# --------------------------------------------------------------------- #
# the app itself
# --------------------------------------------------------------------- #
@pytest.fixture
def app():
    at = AppTest.from_file(str(APP / "desk_app.py"), default_timeout=120).run()
    assert not at.exception
    return at


def _metric(at, label):
    return next(m.value for m in at.metric if m.label == label)


def test_every_product_shows_the_engine_price(app, market):
    assert _metric(app, "Taux d'équilibre") == "2,4700 %"
    for product in ("Swaption", "Swap CMS", "Steepener CMS"):
        app.segmented_control(key="product").set_value(product).run()
        assert not app.exception
        assert _metric(app, "Valeur pour vous").endswith("€")
    trade = make_steepener(DAY, "10Y", N, leverage=4.0, floor=0.0, cap=0.06, rho=0.75)
    assert _metric(app, "Valeur pour vous") == eur(trade.pv_eur(market))


def test_risk_is_dropped_when_the_trade_changes(app):
    next(b for b in app.button if b.label == "Calculer les risques").click().run()
    assert any("DV01" in m.label for m in app.metric)
    next(n for n in app.number_input if n.label == "Taux fixe (%)").set_value(3.0).run()
    assert not any("DV01" in m.label for m in app.metric)


def test_scenario_button(app):
    next(n for n in app.number_input if n.label == "Taux (bp)").set_value(50.0)
    next(b for b in app.button if b.label == "Calculer le scénario").click().run()
    assert not app.exception
    assert _metric(app, "Gain ou perte").startswith("+")  # payer swap, rates up


def test_impossible_terms_are_explained_not_raised(app):
    app.segmented_control(key="product").set_value("Steepener CMS").run()
    next(n for n in app.number_input if n.label == "Plancher (%)").set_value(8.0).run()
    assert not app.exception
    assert any("refuse" in e.value for e in app.error)


def test_public_day(app, monkeypatch):
    quotes = sample_quotes()
    market = quotes.market()

    def table(rates):
        return {t: ParQuote(t, r, 5, 0.3) for t, r in rates.items() if t.endswith("Y")}

    public = PublicMarket(DAY, market.estr, market.euribor, 0.019, 0.0205, table(quotes.ois),
                          table(quotes.irs), ["exemple"])
    monkeypatch.setattr(mt, "load_public_market", lambda *a: public)
    monkeypatch.setattr(mt, "latest_complete_day", lambda *a: DAY)
    app.radio(key="source").set_value("Réelles (données publiques)").run()
    assert not app.metric  # nothing priced before data is loaded
    next(b for b in app.button if b.label == "Dernier jour disponible").click().run()
    assert not app.exception
    assert any(f"{DAY:%d/%m/%Y}" in m.value for m in app.markdown)
    assert any("Données cohérentes" in s.value for s in app.success)


def test_unreachable_source_is_reported(app, monkeypatch):
    def down(*a):
        raise SourceUnreachable("délai dépassé")

    monkeypatch.setattr(mt, "latest_complete_day", down)
    app.radio(key="source").set_value("Réelles (données publiques)").run()
    next(b for b in app.button if b.label == "Dernier jour disponible").click().run()
    assert not app.exception
    assert any("ne répond pas" in e.value for e in app.error)


def test_tables_are_not_built_with_the_allocator_that_crashes():
    """In a fresh process: here pyarrow is already loaded, and the choice made."""
    code = "import desk_app, pyarrow; print(pyarrow.default_memory_pool().backend_name)"
    out = subprocess.run([sys.executable, "-c", code], cwd=APP, capture_output=True, text=True)
    assert out.stdout.strip() == "system", out.stderr[-500:]
