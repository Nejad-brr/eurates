"""Online demo: typed quotes, recorded answers, and what the published page contains."""
import importlib.util
import json
import sys
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from eurates.products import make_steepener, make_swap_trade, risk_summary, sample_quotes

pytest.importorskip("streamlit")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

from streamlit.testing.v1 import AppTest  # noqa: E402

from desk import common  # noqa: E402
from desk.assistant_tab import data_limits  # noqa: E402
from desk.common import eur  # noqa: E402
from desk.market_tab import PUBLIC, TYPED, parse_pasted  # noqa: E402
from desk.quality import DataOrigin  # noqa: E402
from desk.recorded import load_recorded  # noqa: E402


def open_app():
    at = AppTest.from_file(str(ROOT / "app" / "desk_app.py"), default_timeout=120).run()
    assert not at.exception
    return at


def test_typed_market_is_priced_on_its_own_date_and_fixing():
    at = open_app()
    at.radio(key="source").set_value(TYPED).run()
    at.date_input(key="typed_day").set_value(date(2026, 12, 25))   # closed: back to the 24th
    at.number_input(key="typed_fixing").set_value(2.5).run()
    assert not at.exception
    assert any("24/12/2026" in c.value for c in at.caption)
    assert any("Encore au niveau de démonstration" in i.value for i in at.info)
    quotes = replace(sample_quotes(), valuation_date=date(2026, 12, 24), depo={"6M": 0.025})
    trade = make_swap_trade(quotes.valuation_date, "10Y", 0.025, 10e6, True)
    shown = next(m.value for m in at.metric if m.label == "Valeur pour vous")
    assert shown == eur(trade.pv_eur(quotes.market()))
    assert any("ne sont pas confirmés" in e.value for e in at.error)
    at.checkbox(key="rates_confirmed").set_value(True).run()
    assert any("Données cohérentes" in s.value for s in at.success)


def test_pasted_columns():
    assert parse_pasted("Tenor\tRate\n2Y\t2,02\n10y;2.47 %\n\n06M  -0,5") == pytest.approx(
        {"2Y": 0.0202, "10Y": 0.0247, "6M": -0.005})
    assert parse_pasted("") == {}
    for bad in ("10Y", "10Y 2,470,1", "2,47", "10Y 247", "10Y 2,47 2,48", "2Y 2\n2Y 3"):
        with pytest.raises(ValueError):
            parse_pasted(bad)


def test_a_pasted_curve_replaces_the_synthetic_one():
    at = open_app()
    at.radio(key="source").set_value(TYPED).run()
    at.date_input(key="typed_day").set_value(date(2026, 12, 23))
    at.text_area(key="pasted_irs").set_value("2Y\t2,5\n10Y\t3,0\n30Y\t3,1").run()
    assert not at.exception
    assert next(m.value for m in at.metric if m.label == "Taux d'équilibre") == "3,0000 %"
    assert at.session_state["_results"]["quotes"][1].irs == pytest.approx(
        {"2Y": 0.025, "10Y": 0.03, "30Y": 0.031})
    left = next(i.value for i in at.info if "Encore au niveau" in i.value)
    assert "Euribor" not in left and "€STR 10Y" in left
    at.text_area(key="pasted_irs").set_value("10Y deux").run()
    assert not at.exception and any("illisible" in e.value for e in at.error)
    assert not at.metric      # nothing is priced on a market that was refused


def test_the_model_is_told_the_quotes_were_typed():
    assert "not confirmed" in data_limits(DataOrigin(typed_curves=True))[0]
    vouched = data_limits(DataOrigin(synthetic_curves=False, typed_curves=True))[0]
    assert "typed" in vouched and "not confirmed" not in vouched


def test_online_demo_has_no_download_and_no_question_box(monkeypatch):
    monkeypatch.setattr(common, "WEB", True)
    at = open_app()
    assert PUBLIC not in at.radio(key="source").options
    assert not at.text_area
    assert any("9,119" in m.value for m in at.markdown)      # first recorded answer
    assert any("navigateur" in c.value for c in at.caption)


def test_recorded_answers_are_what_the_engine_gives_today():
    quotes = sample_quotes()
    trade = make_steepener(quotes.valuation_date, "10Y", 10e6, leverage=4.0, floor=0.0, cap=0.06,
                           rho=0.75)
    risk = risk_summary(trade, quotes)
    first = load_recorded()[0]["answer"]
    shown = {c.label.split(" (")[0]: c.value for c in first.result.note.key_numbers}
    assert shown["PV, receiving the CMS coupon"] == pytest.approx(
        trade.pv_eur(quotes.market()), abs=1)
    assert shown["DV01"] == pytest.approx(risk.dv01_eur, abs=1)
    assert shown["Vega"] == pytest.approx(risk.vega_eur_per_bp, abs=1)
    assert shown["Correlation risk"] == pytest.approx(risk.correlation_eur_per_pt, abs=1)


def test_page_packs_the_app_and_nothing_private():
    spec = importlib.util.spec_from_file_location("web_build", ROOT / "web" / "build.py")
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    files = build.packed_files()
    assert {"app/desk_app.py", "app/desk/recorded_answers.json", "eurates/__init__.py"} <= set(files)
    assert not any(name.startswith(("data/", ".")) for name in files)
    html = build.page({"a.py": "x = '</script>'"})
    assert "@@" not in html and html.count("</script>") == 1
    assert json.loads(json.dumps(files)) == files
