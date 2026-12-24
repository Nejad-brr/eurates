"""Marché: choose the curves, correct quotes, enter vols."""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, timedelta
from pathlib import Path

import altair as alt
import numpy as np
import pandas as pd
import streamlit as st

from eurates.data.public_market import PublicMarket, load_public_market
from eurates.data.public_sources import (
    MarketDataUnavailable, SourceUnreachable, latest_complete_day,
)
from eurates.products import MarketQuotes, VolGrid, sample_quotes, sample_vol_grid, with_vols

from .common import BLUE, ORANGE, digest, remember
from .quality import DataOrigin

CACHE = Path(__file__).resolve().parents[2] / "data" / "private"
EXTRA_TENOR = "40Y"   # always offered for manual entry


@dataclass(frozen=True)
class Session:
    """What the other tabs need from this one."""

    quotes: MarketQuotes
    origin: DataOrigin
    key: str            # changes whenever a number of the market changes
    label: str


def quotes_from_public(m: PublicMarket) -> MarketQuotes:
    front = {} if m.estr_fixing is None else {"1W": m.estr_fixing}
    return MarketQuotes(m.valuation_date,
                        {**front, **{k: q.rate for k, q in m.ois.items()}},
                        {"6M": m.euribor6m_fixing}, {k: q.rate for k, q in m.irs.items()})


def quote_table(rates: dict[str, float], details: dict | None, extra: bool) -> pd.DataFrame:
    tenors = list(rates) + ([EXTRA_TENOR] if extra and EXTRA_TENOR not in rates else [])
    table = pd.DataFrame({"Taux (%)": [rates[t] * 100 if t in rates else None for t in tenors]},
                         index=pd.Index(tenors, name="Maturité"), dtype=float)
    if details is not None:
        # 0 trade: a level estimated from the other curve
        table["Échanges"] = [details[t].n_trades if t in details else None for t in tenors]
        table["Dispersion (bp)"] = [details[t].iqr_bp if t in details else None for t in tenors]
    return table


def read_quotes(edited: pd.DataFrame, base: dict[str, float]) -> tuple[dict[str, float], list[str]]:
    """Rates in decimal from the edited table, and the tenors changed by hand.
    A blank cell removes the quote."""
    rates = {t: float(v) / 100 for t, v in edited["Taux (%)"].items() if pd.notna(v)}
    bad = [t for t, r in rates.items() if not -0.05 < r < 0.25]
    if bad:
        raise ValueError(f"taux hors de [-5 %, 25 %] pour {', '.join(bad)}")
    changed = [t for t in {**base, **rates}
               if t not in base or t not in rates or abs(rates[t] - base[t]) > 1e-9]
    return rates, changed


def _load(day: date | None) -> None:
    """Fill the session with a public market, or keep the old one and say why."""
    try:
        with st.spinner("Téléchargement des données publiques…"):
            day = day or latest_complete_day(date.today(), CACHE)
            st.session_state["public"] = load_public_market(day, CACHE)
        st.session_state["load_error"] = None
    except MarketDataUnavailable as exc:
        st.session_state["load_error"] = f"Pas de données utilisables pour ce jour : {exc}"
    except SourceUnreachable as exc:
        st.session_state["load_error"] = f"La source ne répond pas, réessaie plus tard : {exc}"


def _choose_source() -> PublicMarket | None:
    source = st.radio("Courbes", ["Synthétiques (démonstration)", "Réelles (données publiques)"],
                      horizontal=True, key="source")
    if source.startswith("Synth"):
        return None
    left, middle, right = st.columns([2, 2, 2], vertical_alignment="bottom")
    day = left.date_input("Jour", date.today() - timedelta(days=1), max_value=date.today(),
                          format="DD/MM/YYYY")
    if middle.button("Charger ce jour", width="stretch"):
        _load(day)
    if right.button("Dernier jour disponible", width="stretch"):
        _load(None)
    if st.session_state.get("load_error"):
        st.error(st.session_state["load_error"])
    return st.session_state.get("public")


def _edit_quotes(base: MarketQuotes, public: PublicMarket | None, tag: str):
    columns = {
        "Taux (%)": st.column_config.NumberColumn(format="%.4f", step=0.0001),
        "Échanges": st.column_config.NumberColumn(format="%d"),
        "Dispersion (bp)": st.column_config.NumberColumn(format="%.1f"),
    }
    left, right = st.columns(2)
    out = []
    for box, title, name, details in (
            (left, "Swaps Euribor 6M", "irs", public and public.irs),
            (right, "Swaps €STR", "ois", public and public.ois)):
        rates = getattr(base, name)
        with box:
            st.markdown(f"**{title}**")
            edited = st.data_editor(
                quote_table(rates, details or None, extra=name == "irs"), key=f"{name}_{tag}",
                column_config=columns, disabled=["_index", "Échanges", "Dispersion (bp)"], height=320,
                width="stretch")
        out.append(read_quotes(edited, rates))
    return out


def _edit_vols() -> tuple[VolGrid, bool, bool]:
    base = remember("vol_grid", "sample", sample_vol_grid)

    def editor(values: np.ndarray, name: str, fmt: str) -> np.ndarray:
        table = pd.DataFrame(values, index=pd.Index(base.expiries, name="Expiration"),
                             columns=list(base.tenors))
        config = {t: st.column_config.NumberColumn(f"Swap {t}", format=fmt) for t in base.tenors}
        return st.data_editor(table, key=name, column_config=config, disabled=["_index"],
                              width="stretch").to_numpy(dtype=float)

    st.markdown("**Volatilités normales à la monnaie (bp par an)**")
    atm = editor(base.atm_bp, "vol_atm", "%.1f")
    confirmed = st.checkbox("Ces volatilités viennent du marché, je les confirme",
                            key="vols_confirmed")
    with st.expander("Forme du smile (SABR)"):
        st.caption("ρ règle la pente du smile, ν son ouverture. À laisser tel quel si tu ne "
                   "les connais pas : le prix restera orange.")
        rho = editor(base.rho, "vol_rho", "%.3f")
        nu = editor(base.nu, "vol_nu", "%.3f")
        smile = st.checkbox("Ces paramètres viennent du marché, je les confirme",
                            key="smile_confirmed")
    return VolGrid(base.expiries, base.tenors, atm, rho, nu), confirmed, smile


def curve_chart(market) -> alt.Chart:
    years = np.arange(1.0, 40.5, 0.5)
    data = pd.concat([
        pd.DataFrame({"Maturité (années)": years, "Courbe": name,
                      "Taux zéro (%)": [curve.zero_rate(t) * 100 for t in years]})
        for name, curve in (("Euribor 6M", market.euribor), ("€STR", market.estr))])
    hover = alt.selection_point(fields=["Maturité (années)"], nearest=True, on="pointermove",
                                empty=False)
    base = alt.Chart(data).encode(
        x=alt.X("Maturité (années):Q", scale=alt.Scale(domain=[0, 40])),
        y=alt.Y("Taux zéro (%):Q", scale=alt.Scale(zero=False)),
        color=alt.Color("Courbe:N", sort=None, legend=alt.Legend(orient="top", title=None),
                        scale=alt.Scale(domain=["Euribor 6M", "€STR"], range=[BLUE, ORANGE])))
    points = base.mark_point(size=70, filled=True).encode(
        opacity=alt.condition(hover, alt.value(1), alt.value(0)),
        tooltip=["Courbe:N", "Maturité (années):Q",
                 alt.Tooltip("Taux zéro (%):Q", format=".3f")]).add_params(hover)
    return (base.mark_line(strokeWidth=2) + points).properties(height=280)


def market_tab() -> Session | None:
    public = _choose_source()
    synthetic = st.session_state["source"].startswith("Synth")
    if not synthetic and public is None:
        st.info("Choisis un jour puis charge les données. Le premier chargement télécharge les "
                "échanges du jour ; ils restent ensuite sur ton ordinateur.")
        return None
    if synthetic:
        base, label, tag = remember("sample", "sample", sample_quotes), "marché synthétique", "demo"
    else:
        base = quotes_from_public(public)
        label, tag = f"données publiques du {public.valuation_date:%d/%m/%Y}", str(
            public.valuation_date)
        st.markdown(f"**Données chargées : {public.valuation_date:%d/%m/%Y}**")
        st.caption("Niveaux indicatifs : médianes des échanges du jour déclarés à DTCC, fixing "
                   "Euribor de la Bundesbank, €STR de la BCE.")
        if public.warnings:
            with st.expander(f"Avertissements sur les données ({len(public.warnings)})"):
                for text in public.warnings:
                    st.write("•", text)

    (irs, irs_changed), (ois, ois_changed) = _edit_quotes(base, public if not synthetic else None,
                                                          tag)
    st.caption("Tu peux corriger un taux, ou vider une case pour l'écarter. La ligne 40Y compte "
               "pour les CMS 30 ans.")
    changed = [f"Euribor {t}" for t in irs_changed] + [f"€STR {t}" for t in ois_changed]
    if changed:
        st.info("Modifié à la main : " + ", ".join(changed))
    grid, vols_ok, smile_ok = _edit_vols()

    key = digest(base.valuation_date, irs, ois, base.depo, grid.atm_bp.tolist(),
                 grid.rho.tolist(), grid.nu.tolist())
    quotes = remember("quotes", key, lambda: with_vols(replace(base, irs=irs, ois=ois), grid))
    market = remember("market", key, quotes.market)
    st.markdown("**Courbes obtenues**")
    st.altair_chart(curve_chart(market), width="stretch")

    weak = frozenset() if synthetic else frozenset(
        int(t[:-1]) for t, q in public.irs.items() if not q.reliable and t not in irs_changed)
    origin = DataOrigin(synthetic, vols_ok, smile_ok, weak,
                        tuple(sorted(int(t[:-1]) for t in irs if t.endswith("Y"))))
    return Session(quotes, origin, key, label)
