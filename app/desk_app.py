"""Rates desk app.   Run from the repo root:   streamlit run app/desk_app.py"""
from __future__ import annotations

import os
import sys
from pathlib import Path

# pyarrow 25's own allocator crashes the whole server (segfault) when a table is built in one
# of Streamlit's threads. Read once, when pyarrow is first loaded: keep this above the imports.
os.environ.setdefault("ARROW_DEFAULT_MEMORY_POOL", "system")

for folder in (Path(__file__).resolve().parent, Path(__file__).resolve().parents[1]):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import streamlit as st

from desk.assistant_tab import assistant_tab
from desk import common
from desk.common import ENGINE_ERRORS, digest, explain
from desk.market_tab import market_tab
from desk.pricer_tab import Trade, show_price, show_quality, trade_form
from desk.quality import assess
from desk.risk_tab import risk_tab, scenario_tab


def pricer(session) -> Trade | None:
    """Returns the trade only once it has priced: nothing else can use it before."""
    try:
        product, label = trade_form(session.quotes.valuation_date)
        market = st.session_state["_results"]["market"][1]
        quality = assess(product, market, session.origin)
        show_quality(quality)
        show_price(product, market)
    except ENGINE_ERRORS as exc:
        st.error(explain(exc))
        return None
    return Trade(product, label, digest(product))


def welcome() -> None:
    """Online demo only: the visitor has never seen the app and has no README at hand."""
    st.caption("Démonstration : swaps, swaptions, CMS et steepeners CMS, en multi-courbe et SABR. "
               "Tout se calcule dans votre navigateur : les cotations que vous saisissez ne "
               "quittent pas ce poste. Prix indicatifs, sur un marché synthétique par défaut.")
    with st.expander("Par où commencer"):
        st.markdown(
            "1. **Pricer** : choisissez *Steepener CMS*. Le prix, le détail des coupons et les "
            "raisons de s'en méfier s'affichent aussitôt.\n"
            "2. **Risque**, puis **Scénarios** : DV01, vega, corrélation, et un P&L expliqué.\n"
            "3. **Marché** : choisissez *Mes cotations* et collez vos niveaux pour comparer "
            "avec votre pricer.\n"
            "4. **Assistant** : des questions de desk, et les réponses enregistrées de l'agent.\n\n"
            "Code, tests et note technique : [eurates](https://github.com/Nejad-brr/eurates) "
            "(moteur) et [deskagent](https://github.com/Nejad-brr/deskagent) (agent).")


def main() -> None:
    st.set_page_config(page_title="eurates desk", page_icon="📈", layout="wide")
    st.title("Pricer de taux euro")
    if common.WEB:
        welcome()
    tabs = st.tabs(["Marché", "Pricer", "Risque", "Scénarios", "Assistant"])
    with tabs[0]:
        try:
            session = market_tab()
        except ENGINE_ERRORS as exc:
            st.error(explain(exc))
            session = None
    trade = None
    with tabs[1]:
        if session is None:
            st.info("Chargez d'abord un marché dans l'onglet Marché.")
        else:
            st.caption(f"Marché utilisé : {session.label}")
            trade = pricer(session)
    for tab, render in ((tabs[2], risk_tab), (tabs[3], scenario_tab)):
        with tab:
            if trade is None:
                st.info("Il faut d'abord un prix dans l'onglet Pricer.")
                continue
            try:
                render(trade, session)
            except ENGINE_ERRORS as exc:
                st.error(explain(exc))
    with tabs[4]:
        if session is None:
            st.info("Chargez d'abord un marché dans l'onglet Marché.")
        else:
            try:
                assistant_tab(session)
            except ENGINE_ERRORS as exc:
                st.error(explain(exc))


if __name__ == "__main__":
    main()
