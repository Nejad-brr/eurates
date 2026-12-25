"""How far a price can be trusted: green, orange or red, with the reasons.

Red: part of the inputs is synthetic, the figure illustrates and nothing more.
Orange: real inputs with a known weakness. Green: no known weakness -- which is
still an indicative price, not a tradable quote."""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum

from eurates.products import CmsSwap, Market, Steepener, SwapTrade, SwaptionTrade


class Level(IntEnum):
    GREEN = 0
    ORANGE = 1
    RED = 2


LABELS = {
    Level.GREEN: ("🟢", "Données cohérentes"),
    Level.ORANGE: ("🟠", "À prendre avec prudence"),
    Level.RED: ("🔴", "Illustration seulement"),
}


@dataclass(frozen=True)
class DataOrigin:
    """Where the numbers of the market tab come from."""

    synthetic_curves: bool = True     # or typed in, and not confirmed yet
    vols_confirmed: bool = False      # the user vouches for the ATM vols
    smile_confirmed: bool = False     # ... and for rho and nu
    weak_euribor: frozenset[int] = field(default_factory=frozenset)  # thin or absent, in years
    euribor_years: tuple[int, ...] = ()                              # tenors in the curve
    typed_curves: bool = False        # the user typed every quote


@dataclass(frozen=True)
class Quality:
    level: Level
    reasons: tuple[str, ...]


def _horizons(trade, market: Market) -> list[float]:
    """Dates, in years, whose Euribor level drives the price."""
    years = market.estr.time
    if isinstance(trade, SwapTrade):
        return [years(trade.swap.fixed_schedule[-1].end)]
    if isinstance(trade, SwaptionTrade):
        periods = trade.swaption.fixed_schedule
        return [years(periods[0].start), years(periods[-1].end)]
    last = trade.structured_schedule[-1]
    return [years(last.end)] + [years(last.start) + n for n in trade.tenors_years]


def _weak_neighbours(origin: DataOrigin, horizon: float) -> set[int]:
    """Unreliable quotes among the two that surround `horizon`."""
    below = [n for n in origin.euribor_years if n <= horizon + 0.05]
    above = [n for n in origin.euribor_years if n > horizon + 0.05]
    near = {max(below)} if below else set()
    if above and not (below and abs(max(below) - horizon) < 0.05):
        near.add(min(above))
    return near & origin.weak_euribor


def assess(trade, market: Market, origin: DataOrigin) -> Quality:
    found: list[tuple[Level, str]] = []
    if origin.synthetic_curves:
        found.append((Level.RED, "Les taux saisis ne sont pas confirmés (onglet Marché)."
                      if origin.typed_curves else "Les courbes sont synthétiques."))
    else:
        weak = sorted(set().union(*(_weak_neighbours(origin, h) for h in _horizons(trade, market))))
        if isinstance(trade, (SwapTrade, SwaptionTrade)):
            gaps = [h for h in _horizons(trade, market)
                    if h > 1.1 and min(abs(h - n) for n in origin.euribor_years) > 1.1]
            if gaps:
                names = ", ".join(f"{h:.0f} ans" for h in gaps)
                found.append((Level.ORANGE, f"Aucun échange proche de {names} ce jour-là : "
                                            "ce taux est interpolé."))
        if weak:
            names = ", ".join(f"{n} ans" for n in weak)
            found.append((Level.ORANGE, f"Peu d'échanges ce jour-là sur l'Euribor {names}, "
                                        "qui compte dans ce prix."))
    if not isinstance(trade, SwapTrade):
        if not origin.vols_confirmed:
            found.append((Level.RED, "Les volatilités ne sont pas confirmées "
                                     "(onglet Marché)."))
        elif not origin.smile_confirmed:
            found.append((Level.ORANGE, "La forme du smile n'est pas confirmée : "
                                        "seul le niveau à la monnaie l'est."))
    if isinstance(trade, (CmsSwap, Steepener)):
        rows = trade.coupons(market)
        beyond = max(c.beyond_curve_years for c in rows)
        if beyond:
            found.append((Level.ORANGE, f"Certains coupons dépendent de taux {beyond:.0f} an(s) "
                                        "au-delà de la dernière cotation Euribor."))
        if max(c.smile_error_bp for c in rows) > 1.0:
            found.append((Level.ORANGE, "Le smile long terme est corrigé de plus de 1 bp pour "
                                        "rester cohérent."))
    if isinstance(trade, Steepener):
        found.append((Level.ORANGE, "La corrélation est une hypothèse de votre part, la même pour "
                                    "tous les coupons."))
    level = max((lv for lv, _ in found), default=Level.GREEN)
    return Quality(level, tuple(text for _, text in sorted(found, key=lambda x: -x[0])))
