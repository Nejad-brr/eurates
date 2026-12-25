"""Formatting, small cache and error wording shared by the tabs."""
from __future__ import annotations

import hashlib
import sys

import streamlit as st

from eurates.curves.bootstrap import BootstrapError
from eurates.vol.cube import OutsideCalibratedDomain

# True in the online demo, where Python itself runs in the visitor's browser (web/build.py).
WEB = sys.platform == "emscripten"
BLUE, ORANGE = "#257de0", "#f47230"   # series colours, validated for colour blindness
ENGINE_ERRORS = (ValueError, BootstrapError)


def eur(x: float, signed: bool = False) -> str:
    """1234567.8 -> '1 234 568 €' (non-breaking spaces)."""
    text = f"{x:+,.0f}" if signed else f"{x:,.0f}"
    if text in ("-0", "+0"):
        text = "0"
    return text.replace(",", "\u202f") + "\u00a0€"


def number(x: float, decimals: int) -> str:
    """French decimal comma."""
    return f"{x:.{decimals}f}".replace(".", ",")


def remember(slot: str, key: str, compute):
    """Keep the last result of `compute` for this slot: tabs rerun on every click."""
    store = st.session_state.setdefault("_results", {})
    if slot not in store or store[slot][0] != key:
        store[slot] = (key, compute())
    return store[slot][1]


def recall(slot: str, key: str):
    """The stored result if it is still about the same trade and market."""
    kept = st.session_state.get("_results", {}).get(slot)
    return kept[1] if kept and kept[0] == key else None


def digest(*parts) -> str:
    return hashlib.sha256(repr(parts).encode()).hexdigest()


def explain(exc: Exception) -> str:
    if isinstance(exc, OutsideCalibratedDomain):
        return ("Prix refusé : une date de fixing ou une maturité sort de la grille de "
                "volatilités (3 mois à 10 ans d'expiration, 1 à 30 ans de swap). "
                "Le moteur n'invente pas de volatilité.")
    if isinstance(exc, BootstrapError):
        return f"Les courbes ne se construisent pas avec ces cotations : {exc}"
    return f"Le moteur refuse ces valeurs : {exc}"
