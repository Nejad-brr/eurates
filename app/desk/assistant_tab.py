"""Assistant: ask a question in plain words, answered on the market of the Marché tab.

Optional: needs the separate `deskagent` package and an ANTHROPIC_API_KEY. Every question is a
paid API call, so nothing is sent before the button is pressed."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pandas as pd
import streamlit as st

from . import common
from .common import eur, number
from .market_tab import CACHE, Session
from .quality import DataOrigin
from .recorded import load_recorded

TRACES = CACHE / "assistant"
EXAMPLES = (
    "Price un steepener CMS 30Y-2Y de 10 ans, levier 4, plancher 0 %, plafond 6 %, rho 0,75.",
    "Je suis long du point 7 ans ESTR pendant 6 mois : combien le taux peut-il monter avant que "
    "je perde de l'argent ?",
    "Que perd un swap receveur 10 ans de 10 millions si les taux montent de 25 bp ?",
)
UNITS = {"pct": " %", "bp": " bp", "ratio": "", "eur": " €"}


def data_limits(origin: DataOrigin) -> list[str]:
    """The weaknesses of the loaded market, in English: this is read by the model."""
    if origin.typed_curves:
        found = ["curve quotes typed in by the user"
                 + (", not confirmed as market levels" if origin.synthetic_curves else "")]
    elif origin.synthetic_curves:
        found = ["synthetic demo curves, not real levels"]
    else:
        found = ["curves are indicative: medians of publicly reported trades"]
    if origin.weak_euribor:
        years = ", ".join(f"{n}Y" for n in sorted(origin.weak_euribor))
        found.append(f"few trades that day on Euribor {years}")
    if not origin.vols_confirmed:
        found.append("vols are synthetic or not confirmed by the user: option and CMS values are "
                     "illustrative")
    elif not origin.smile_confirmed:
        found.append("the smile shape is not confirmed by the user, only the ATM vols are")
    return found


def plain(text: str) -> str:
    """Markdown as written, minus two traps: $...$ is maths and ~...~ strikes text out."""
    return re.sub(r"(?<!\\)([$~])", r"\\\1", text)


def explain_error(error: str) -> str:
    low = error.lower()
    if "credit balance" in low:
        return "Le compte Anthropic n'a plus de crédit. Rechargez-le dans la Console, puis réessayez."
    if "401" in low or "authentication" in low:
        return "La clé API est refusée. Vérifiez ANTHROPIC_API_KEY, puis relancez l'application."
    if "connection" in low or "timed out" in low:
        return "Impossible de joindre l'API. Vérifiez la connexion, puis réessayez."
    return f"L'assistant n'a pas pu répondre : {error}"


def value(claim) -> str:
    if claim.unit == "eur":
        return eur(claim.value)
    text = f"{claim.value:.4f}".rstrip("0").rstrip(".")
    return text.replace(".", ",") + UNITS[claim.unit]


def _show_note(note) -> None:
    st.markdown("**" + plain(note.thesis).replace("**", "").strip() + "**")
    if note.key_numbers:
        st.dataframe(pd.DataFrame([
            {"Chiffre": c.label, "Valeur": value(c),
             "Origine": "hypothèse" if c.source_tool_call == "assumption" else c.source_tool_call}
            for c in note.key_numbers]), hide_index=True, width="stretch")
    st.markdown(plain(note.analysis))
    for title, lines in (("Hypothèses", note.assumptions), ("Réserves", note.caveats)):
        if lines:
            st.markdown(f"**{title}**\n\n" + "\n".join(f"- {plain(x)}" for x in lines))


def _show_steps(steps) -> None:
    if not steps:
        return
    with st.expander(f"Calculs effectués ({len(steps)})"):
        for i, step in enumerate(steps, 1):
            st.markdown(f"**{i}. `{step.tool}`**" + (" : refusé" if step.error else ""))
            st.code(json.dumps({"demande": step.args, "résultat": step.result}, indent=1,
                               ensure_ascii=False), language="json", height=220)


def _show(entry: dict, current_key: str) -> None:
    answer = entry["answer"]
    result = answer.result
    with st.container(border=True):
        st.markdown(f"🗨️ {plain(entry['question'])}")
        if entry["key"] != current_key:
            st.warning(f"Réponse calculée sur un autre marché ({entry['label']}), modifié depuis.")
        if result.status == "ok":
            _show_note(result.note)
        elif result.status == "out_of_scope":
            st.markdown(plain(result.out_of_scope.text))
        else:
            st.error(explain_error(result.error))
        _show_steps(answer.steps)
        st.caption(f"Marché : {entry['label']} · {number(answer.duration_ms / 1000, 0)} s · "
                   f"coût estimé {number(result.cost_usd, 3)} \\$")


def _show_recorded() -> None:
    entries = load_recorded()
    st.markdown("**Réponses enregistrées**")
    st.caption("Réponses réelles de l'agent, en anglais et non retouchées, sur le marché "
               "synthétique : vos cotations n'y changent rien. L'agent ne calcule rien lui-même, "
               "chaque chiffre calculé vient du moteur : voir « Calculs effectués ».")
    question = st.selectbox("Question", [e["question"] for e in entries], key="recorded")
    entry = next(e for e in entries if e["question"] == question)
    _show(entry, entry["key"])


def assistant_tab(session: Session) -> None:
    if common.WEB:   # no key can be kept secret in a public page: nothing is sent from there
        _show_recorded()
        return
    try:
        from deskagent import assistant
    except ImportError:
        st.info("L'assistant n'est pas installé dans cet environnement. Lancez l'application avec "
                "l'environnement Python de deskagent (voir le README).")
        _show_recorded()
        return
    if not assistant.has_api_key():
        st.info("Il manque la clé API. Dans le terminal, définissez ANTHROPIC_API_KEY, puis relancez "
                "l'application. Ne la collez jamais ici.")
        _show_recorded()
        return

    st.caption(f"Marché utilisé : {session.label}, avec vos corrections de l'onglet Marché. "
               "Votre question et les résultats des calculs sont envoyés à l'API d'Anthropic.")
    with st.form("assistant", border=False):
        question = st.text_area("Votre question", key="assistant_question", max_chars=2000,
                                placeholder=EXAMPLES[0])
        sent = st.form_submit_button("Demander", type="primary")
    st.caption("Chaque question est payante et indépendante : l'assistant ne se souvient pas des "
               "précédentes. Il s'arrête de lui-même vers 0,25 \\$ par question.")
    with st.expander("Exemples de questions"):
        for example in EXAMPLES:
            st.markdown(f"- {example}")

    history = st.session_state.setdefault("assistant_history", [])
    if sent and question.strip():
        with st.spinner("L'assistant calcule, comptez entre 10 secondes et une minute…"):
            answer = assistant.ask(question.strip(), session.quotes, data_limits(session.origin),
                                   Path(TRACES))
        history.insert(0, {"question": question.strip(), "answer": answer, "key": session.key,
                           "label": session.label})
    elif sent:
        st.warning("Écrivez d'abord une question.")
    if history:
        total = sum(e["answer"].result.cost_usd for e in history)
        st.markdown(f"**Réponses** · coût estimé depuis l'ouverture : {number(total, 3)} \\$")
    for entry in history:
        _show(entry, session.key)
