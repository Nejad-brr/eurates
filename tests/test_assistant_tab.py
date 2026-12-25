"""Assistant tab, with a stand-in for the optional `deskagent` package: no API call here."""
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace as NS

import pytest

pytest.importorskip("streamlit")
APP = Path(__file__).resolve().parents[1] / "app"
sys.path.insert(0, str(APP))

from streamlit.testing.v1 import AppTest  # noqa: E402

from desk.assistant_tab import data_limits, explain_error, plain, value  # noqa: E402
from desk.quality import DataOrigin  # noqa: E402

NOTE = NS(thesis="PV de $10 à ~5bp", analysis="Détail.", assumptions=["rho 0,75"],
          caveats=["marché de démonstration"],
          key_numbers=[NS(label="PV", value=-28635.0, unit="eur", source_tool_call="price_trade")])


def answer(status="ok", error=None):
    result = NS(status=status, note=NOTE, error=error, out_of_scope=NS(text="Bonjour"),
                cost_usd=0.05)
    steps = [NS(tool="price_trade", args={"maturity": "5Y"}, result={"pv_eur": -28635.0},
                error=None)]
    return NS(result=result, steps=steps, duration_ms=12000.0)


@pytest.fixture
def agent(monkeypatch):
    """Installs a fake `deskagent.assistant` that records its calls."""
    fake = ModuleType("deskagent.assistant")
    fake.calls, fake.reply, fake.key = [], answer(), True
    fake.has_api_key = lambda: fake.key

    def ask(*args):
        fake.calls.append(args)
        return fake.reply

    fake.ask = ask
    package = ModuleType("deskagent")
    package.assistant = fake
    monkeypatch.setitem(sys.modules, "deskagent", package)
    monkeypatch.setitem(sys.modules, "deskagent.assistant", fake)
    return fake


def open_app():
    at = AppTest.from_file(str(APP / "desk_app.py"), default_timeout=120).run()
    assert not at.exception
    return at


def send(at, question):
    at.text_area(key="assistant_question").set_value(question)
    next(b for b in at.button if b.label == "Demander").click().run()
    assert not at.exception
    return at


def texts(at):
    return " ".join(x.value for x in (*at.markdown, *at.caption, *at.info, *at.error, *at.warning))


def test_nothing_is_sent_without_a_click_or_a_question(agent):
    at = open_app()
    assert not agent.calls
    send(at, "   ")
    assert not agent.calls and "Écrivez d'abord" in texts(at)


def test_question_goes_out_once_with_the_market_of_the_app(agent):
    at = send(open_app(), "Price le steepener")
    question, quotes, limits, _ = agent.calls[0]
    assert question == "Price le steepener"
    assert quotes is at.session_state["_results"]["quotes"][1]
    assert any("synthetic" in x for x in limits)
    shown = texts(at)
    assert "PV de \\$10 à \\~5bp" in shown and "marché de démonstration" in shown
    assert "0,050 \\$" in shown
    # touching another tab must neither pay again nor lose the answer
    next(n for n in at.number_input if n.label == "Taux fixe (%)").set_value(3.0).run()
    assert len(agent.calls) == 1 and "PV de" in texts(at)
    assert "autre marché" not in texts(at)


def test_an_answer_is_flagged_once_the_market_changes(agent):
    at = send(open_app(), "Price le steepener")
    at.checkbox(key="vols_confirmed").set_value(True)
    at.session_state["assistant_history"][0]["key"] = "before the edit"
    at.run()
    assert "autre marché" in texts(at)


def test_failures_are_explained(agent):
    agent.reply = answer("error", "Messages API call failed: Error code: 401 - authentication_error")
    assert "clé API est refusée" in texts(send(open_app(), "Bonjour"))
    assert "crédit" in explain_error("Your credit balance is too low")


def test_missing_key_or_package(agent, monkeypatch):
    agent.key = False
    assert "ANTHROPIC_API_KEY" in texts(open_app())
    monkeypatch.setitem(sys.modules, "deskagent", None)
    assert "pas installé" in texts(open_app())


def test_limits_follow_the_origin_of_the_data():
    real = dict(synthetic_curves=False)
    assert any("Euribor 3Y, 30Y" in x for x in
               data_limits(DataOrigin(**real, weak_euribor=frozenset({30, 3}))))
    full = data_limits(DataOrigin(**real, vols_confirmed=True, smile_confirmed=True))
    assert len(full) == 1 and "indicative" in full[0]
    assert any("smile" in x for x in data_limits(DataOrigin(**real, vols_confirmed=True)))


def test_values_and_markdown():
    claim = lambda v, u: value(NS(value=v, unit=u))  # noqa: E731
    assert claim(2.47, "pct") == "2,47 %" and claim(-6.0, "bp") == "-6 bp"
    assert claim(100.0, "bp") == "100 bp" and claim(0.75, "ratio") == "0,75"
    assert claim(-28635.0, "eur") == "-28\u202f635\u00a0€"
    assert plain("$5 et ~2bp") == "\\$5 et \\~2bp"
