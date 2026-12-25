"""Risque and Scénarios: computed on demand, for the trade of the pricer tab."""
from __future__ import annotations

import altair as alt
import pandas as pd
import streamlit as st

from eurates.products import (
    Scenario, Steepener, SwapTrade, key_rate_ladder, risk_summary, scenario_breakdown,
    scenario_pv, vega_ladder,
)

from .common import BLUE, WEB, digest, eur, recall, remember
from .market_tab import Session
from .pricer_tab import Trade

FAMILIES = {"IRS": "Euribor 6M", "OIS": "€STR", "DEPO": "Fixing Euribor"}
MOVES = {"parallel_bp": "Niveau des taux", "slope_bp": "Pente 2 ans / 30 ans",
         "vol_bp": "Volatilité", "correlation_pts": "Corrélation",
         "cross": "Effet combiné", "total": "Total"}


def _bars(data: pd.DataFrame, x: str, y: str, title: str) -> alt.Chart:
    return alt.Chart(data, title=title).mark_bar(color=BLUE, cornerRadius=3).encode(
        x=alt.X(f"{x}:N", sort=None, axis=alt.Axis(labelAngle=0), title=None),
        y=alt.Y(f"{y}:Q"), tooltip=[f"{x}:N", alt.Tooltip(f"{y}:Q", format=",.0f")],
    ).properties(height=240)


def _years(n: float) -> str:
    return f"{n:.2g}".replace(".", ",") + (" an" if n < 1.5 else " ans")


def _ladders(trade: Trade, session: Session) -> None:
    key = digest(trade.key, session.key)
    if isinstance(trade.product, SwapTrade):
        slow = "environ 30 secondes" if WEB else "15 secondes"
    else:
        slow = "1 à 2 minutes" if WEB else "environ 40 secondes"
    if st.button(f"Détail par maturité ({slow})"):
        with st.spinner("Une courbe reconstruite par cotation…"):
            market = session.quotes.market()
            remember("ladders", key, lambda: (
                key_rate_ladder(trade.product, session.quotes),
                None if isinstance(trade.product, SwapTrade)
                else vega_ladder(trade.product, market)))
    done = recall("ladders", key)
    if done is None:
        return
    rates, vegas = done
    table = pd.DataFrame([{"Courbe": FAMILIES[f], "Maturité": t, "DV01 (€)": v}
                          for (f, t), v in rates.items()])
    st.altair_chart(_bars(table[table["Courbe"] == "Euribor 6M"], "Maturité", "DV01 (€)",
                          "Effet de +1 bp sur chaque swap Euribor"), width="stretch")
    with st.expander("Toutes les cotations, €STR compris"):
        st.dataframe(table, hide_index=True, width="stretch",
                     column_config={"DV01 (€)": st.column_config.NumberColumn(format="localized",
                                                                              step=1)})
    if vegas is not None:
        grid = pd.Series(vegas).unstack()
        grid.index = [_years(e) for e in grid.index]
        grid.columns = [f"Swap {_years(t)}" for t in grid.columns]
        st.markdown("**Vega par expiration et durée de swap (€ pour +1 bp)**")
        st.dataframe(grid.round(0), width="stretch", column_config={
            c: st.column_config.NumberColumn(format="localized", step=1) for c in grid.columns})


def risk_tab(trade: Trade, session: Session) -> None:
    st.markdown(f"**{trade.label}**")
    key = digest(trade.key, session.key)
    if st.button("Calculer les risques", type="primary"):
        with st.spinner("Calcul…"):
            remember("risk", key, lambda: risk_summary(trade.product, session.quotes))
    risk = recall("risk", key)
    if risk is None:
        st.caption("Quelques secondes. À relancer quand l'opération ou le marché change.")
    else:
        a, b, c = st.columns(3)
        a.metric("Taux : +1 bp partout (DV01)", eur(risk.dv01_eur, True))
        if not isinstance(trade.product, SwapTrade):
            b.metric("Volatilité : +1 bp partout", eur(risk.vega_eur_per_bp, True))
        if risk.correlation_eur_per_pt is not None:
            c.metric("Corrélation : +1 point", eur(risk.correlation_eur_per_pt, True))
        st.caption("Quand les taux bougent, la volatilité à la monnaie est supposée fixe.")
    _ladders(trade, session)


def scenario_tab(trade: Trade, session: Session) -> None:
    st.markdown(f"**{trade.label}**")
    with st.form("scenario"):
        a, b, c, d = st.columns(4)
        scenario = Scenario(
            a.number_input("Taux (bp)", -300.0, 300.0, 0.0, 5.0),
            b.number_input("Pente 2-30 ans (bp)", -200.0, 200.0, 0.0, 5.0,
                           help="Positif : le 30 ans monte et le 2 ans baisse, moitié chacun."),
            c.number_input("Volatilité (bp)", -50.0, 100.0, 0.0, 1.0),
            d.number_input("Corrélation (points)", -100.0, 100.0, 0.0, 1.0,
                           help="1 point = 0,01. Sans effet hors steepener."))
        go = st.form_submit_button("Calculer le scénario", type="primary")
    key = digest(trade.key, session.key, scenario)
    if go:
        with st.spinner("Calcul…"):
            remember("scenario", key, lambda: scenario_breakdown(trade.product, session.quotes,
                                                                 scenario))
    result = recall("scenario", key)
    if result is not None:
        base = trade.product.pv_eur(session.quotes.market())
        a, b, c = st.columns(3)
        a.metric("Valeur aujourd'hui", eur(base))
        b.metric("Valeur dans le scénario", eur(base + result["total"]))
        c.metric("Gain ou perte", eur(result["total"], True))
        rows = [(MOVES[k], v) for k, v in result.items()
                if k != "correlation_pts" or isinstance(trade.product, Steepener)]
        st.dataframe(pd.DataFrame(rows, columns=["Origine", "Effet (€)"]), hide_index=True,
                     column_config={"Effet (€)": st.column_config.NumberColumn(
                         format="localized", step=1)})

    profile_key = digest(trade.key, session.key)
    if st.button("Tracer la valeur selon le niveau des taux"):
        with st.spinner("Calcul…"):
            remember("profile", profile_key, lambda: [
                (s, scenario_pv(trade.product, session.quotes, Scenario(parallel_bp=s)))
                for s in (-100, -75, -50, -25, 0, 25, 50, 75, 100)])
    profile = recall("profile", profile_key)
    if profile is not None:
        data = pd.DataFrame(profile, columns=["Mouvement des taux (bp)", "Valeur (€)"])
        st.altair_chart(alt.Chart(data).mark_line(color=BLUE, strokeWidth=2, point={
            "size": 70, "color": BLUE, "filled": True}).encode(
            x="Mouvement des taux (bp):Q",
            y=alt.Y("Valeur (€):Q", scale=alt.Scale(zero=False)),
            tooltip=["Mouvement des taux (bp):Q", alt.Tooltip("Valeur (€):Q", format=",.0f")],
        ).properties(height=280), width="stretch")
