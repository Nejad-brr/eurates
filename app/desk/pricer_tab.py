"""Pricer: describe one trade, get its value and how far to trust it."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import pandas as pd
import streamlit as st

from eurates.products import (
    CmsSwap, Market, Steepener, SwaptionTrade, SwapTrade, make_cms_swap, make_steepener,
    make_swap_trade, make_swaption_trade,
)

from .common import eur, number
from .quality import LABELS, Quality

PRODUCTS = ["Swap", "Swaption", "Swap CMS", "Steepener CMS"]
STARTS = {"Tout de suite": None, "Dans 6 mois": "6M", "Dans 1 an": "1Y", "Dans 2 ans": "2Y",
          "Dans 5 ans": "5Y"}
FREQUENCIES = {"Annuelle": 12, "Semestrielle": 6, "Trimestrielle": 3}


@dataclass(frozen=True)
class Trade:
    product: object
    label: str
    key: str


def _notional(box) -> float:
    return box.number_input("Nominal (millions €)", 0.1, 10_000.0, 10.0, 1.0, format="%.1f") * 1e6


def _swap(day: date) -> tuple[object, str]:
    a, b, c = st.columns(3)
    payer = a.selectbox("Sens", ["Je paie le fixe", "Je reçois le fixe"]) == "Je paie le fixe"
    years = b.number_input("Durée (années)", 1, 30, 10)
    n = _notional(c)
    a, b, _ = st.columns(3)
    rate = a.number_input("Taux fixe (%)", -5.0, 25.0, 2.5, 0.01, format="%.4f")
    start = STARTS[b.selectbox("Départ", list(STARTS))]
    label = f"Swap {years} ans, {'payeur' if payer else 'receveur'} à {number(rate, 3)} %"
    return make_swap_trade(day, f"{years}Y", rate / 100, n, payer, start), label


def _swaption(day: date) -> tuple[object, str]:
    a, b, c = st.columns(3)
    side = a.selectbox("Sens", ["J'achète", "Je vends"])
    kind = b.selectbox("Type", ["Payeuse", "Receveuse"])
    n = _notional(c)
    a, b, c = st.columns(3)
    expiry = a.selectbox("Expiration", ["3M", "6M", "1Y", "2Y", "3Y", "4Y", "5Y", "7Y", "10Y"], 6)
    tenor = b.number_input("Durée du swap (années)", 1, 30, 10)
    strike = c.number_input("Strike (%)", -2.5, 25.0, 3.0, 0.01, format="%.4f")
    trade = make_swaption_trade(day, expiry, f"{tenor}Y", strike / 100, n, kind == "Payeuse",
                                side == "J'achète")
    label = (f"Swaption {kind.lower()} {expiry} sur {tenor} ans, strike {number(strike, 3)} %, "
             f"{'achetée' if side.startswith('J') and 'ach' in side else 'vendue'}")
    return trade, label


def _structured_terms():
    a, b, c = st.columns(3)
    receive = a.selectbox("Sens", ["Je reçois le coupon CMS", "Je paie le coupon CMS"])
    years = b.number_input("Durée (années)", 1, 10, 10,
                           help="10 ans au plus : au-delà, il n'y a pas de volatilité cotée.")
    n = _notional(c)
    a, b, _ = st.columns(3)
    margin = a.number_input("Marge sur Euribor 6M (bp)", -500.0, 1000.0, 0.0, 1.0)
    months = FREQUENCIES[b.selectbox("Fréquence des coupons", list(FREQUENCIES))]
    common = dict(funding_spread=margin / 1e4, frequency_months=months)
    return receive.startswith("Je reçois"), years, n, common


def _cms(day: date) -> tuple[object, str]:
    receive, years, n, common = _structured_terms()
    tenor = st.columns(3)[0].number_input("Taux CMS (années)", 1, 30, 10)
    trade = make_cms_swap(day, f"{years}Y", f"{tenor}Y", n, receive_cms=receive, **common)
    return trade, f"Swap CMS {tenor} ans, sur {years} ans, {'reçu' if receive else 'payé'}"


def _steepener(day: date) -> tuple[object, str]:
    receive, years, n, common = _structured_terms()
    a, b, c = st.columns(3)
    lever = a.number_input("Levier", 0.1, 50.0, 4.0, 0.5)
    floor = b.number_input("Plancher (%)", -10.0, 25.0, 0.0, 0.25)
    cap = c.number_input("Plafond (%)", -10.0, 25.0, 6.0, 0.25)
    a, b, c = st.columns(3)
    long = a.number_input("Taux long (années)", 2, 30, 30)
    short = b.number_input("Taux court (années)", 1, 29, 2)
    rho = c.number_input("Corrélation", -1.0, 1.0, 0.75, 0.01,
                         help="Corrélation entre les deux taux. Elle ne se trouve dans aucune "
                              "source gratuite : c'est votre hypothèse.")
    trade = make_steepener(day, f"{years}Y", n, leverage=lever, floor=floor / 100, cap=cap / 100,
                           rho=rho, receive_structured=receive, long_tenor=f"{long}Y",
                           short_tenor=f"{short}Y", **common)
    label = (f"Steepener {years} ans, {number(lever, 1)} × (CMS {long} − CMS {short}), "
             f"{number(floor, 2)} / {number(cap, 2)} %, corrélation {number(rho, 2)}, "
             f"{'reçu' if receive else 'payé'}")
    return trade, label


def trade_form(day: date) -> tuple[object, str]:
    kind = st.segmented_control("Produit", PRODUCTS, default=PRODUCTS[0], required=True,
                                key="product")
    return {"Swap": _swap, "Swaption": _swaption, "Swap CMS": _cms,
            "Steepener CMS": _steepener}[kind](day)


def show_quality(quality: Quality) -> None:
    icon, title = LABELS[quality.level]
    box = [st.success, st.warning, st.error][quality.level]
    text = f"**{title}**"
    if quality.reasons:
        text += "\n" + "\n".join(f"- {r}" for r in quality.reasons)
    else:
        text += " — aucune faiblesse connue. Le prix reste indicatif."
    box(text, icon=icon)


def coupon_table(trade, market: Market) -> pd.DataFrame:
    names = [f"CMS {n} ans (%)" for n in trade.tenors_years]
    rows = []
    for c in trade.coupons(market):
        rows.append({"Fixing": c.fixing, "Paiement": c.period.payment,
                     **{k: v * 100 for k, v in zip(names, c.cms_rates)},
                     "Coupon attendu (%)": c.expected_rate * 100, "Valeur (€)": c.pv_eur,
                     "Au-delà de la courbe (ans)": c.beyond_curve_years})
    return pd.DataFrame(rows)


def show_price(trade, market: Market) -> None:
    a, b, c = st.columns(3)
    a.metric("Valeur pour vous", eur(trade.pv_eur(market)))
    if isinstance(trade, SwapTrade):
        b.metric("Taux d'équilibre", f"{number(trade.fair_rate(market) * 100, 4)} %")
    elif isinstance(trade, SwaptionTrade):
        b.metric("Taux forward", f"{number(trade.fair_rate(market) * 100, 4)} %")
        c.metric("Volatilité au strike", f"{number(trade.normal_vol(market) * 1e4, 1)} bp")
    elif isinstance(trade, (CmsSwap, Steepener)):
        b.metric("Marge d'équilibre", f"{number(trade.fair_funding_spread(market) * 1e4, 1)} bp",
                 help="Marge sur Euribor 6M qui donne une valeur nulle.")
        if isinstance(trade, Steepener):
            note = trade.note_value_eur(market) / trade.notional_eur * 100
            c.metric("Au format obligation", f"{number(note, 2)} %",
                     help="Coupons plus remboursement au pair, sans risque de crédit de "
                          "l'émetteur.")
        st.markdown("**Détail des coupons**")
        st.dataframe(coupon_table(trade, market), hide_index=True, width="stretch",
                     column_config={
                         "Fixing": st.column_config.DateColumn(format="DD/MM/YYYY"),
                         "Paiement": st.column_config.DateColumn(format="DD/MM/YYYY"),
                         "Valeur (€)": st.column_config.NumberColumn(format="localized",
                                                                     step=1),
                         "Au-delà de la courbe (ans)": st.column_config.NumberColumn(
                             format="%.0f"),
                         **{k: st.column_config.NumberColumn(format="%.3f") for k in
                            ["Coupon attendu (%)"] + [f"CMS {n} ans (%)"
                                                      for n in trade.tenors_years]}})
    st.caption("Hors risque de crédit, coût de financement et marge bid/offer.")
