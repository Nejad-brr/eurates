"""Whole trades: PV in EUR and risk, from the building blocks of the library."""
from .cms import CmsSwap, Steepener, make_cms_swap, make_steepener
from .market import Market, MarketQuotes, sample_quotes
from .risk import RiskSummary, key_rate_ladder, risk_summary, vega_ladder
from .vanilla import SwapTrade, SwaptionTrade, make_swap_trade, make_swaption_trade

__all__ = [
    "CmsSwap", "Steepener", "make_cms_swap", "make_steepener",
    "Market", "MarketQuotes", "sample_quotes",
    "RiskSummary", "key_rate_ladder", "risk_summary", "vega_ladder",
    "SwapTrade", "SwaptionTrade", "make_swap_trade", "make_swaption_trade",
]
