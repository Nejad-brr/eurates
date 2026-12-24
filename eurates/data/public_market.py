"""Build end-of-day EUR curves from publicly reported swap trades.

A par quote is the MEDIAN fixed rate of the plain spot-starting swaps traded
that day at a standard tenor. These are transactions spread over the day, not
a synchronous close: expect a few bp of noise. Each quote therefore carries
its trade count and dispersion, and unsupported outliers are removed and
listed. INDICATIVE levels only -- not a basis for dealing.

No smile or correlation is available from these sources. `swaption_vols`
returns the few usable ATM observations; it deliberately does not build a cube.
"""
from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import numpy as np
from scipy.optimize import brentq

from ..curves.curve import Curve
from ..curves.market import build_eur_market
from ..instruments.swaption import make_swaption
from ..vol import bachelier
from .public_sources import (DEFAULT_CACHE, MarketDataUnavailable, SourceUnreachable, dtcc_trades,
                             estr_fixing, euribor6m_fixing)

STANDARD_TENORS = (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 12, 15, 20, 25, 30)
REQUIRED_TENORS = (5, 10, 30)
LONG_TENOR = 40  # a CMS 30Y fixing in 9 years needs the curve out to 39 years; rarely traded
MIN_TRADES = 3
MAX_IQR_BP = 5.0
_VOL_RANGE = (0.0020, 0.0200)  # 20 to 200 bp: outside, the premium is not a plain swaption's


@dataclass(frozen=True)
class ParQuote:
    tenor: str
    rate: float
    n_trades: int
    iqr_bp: float

    @property
    def reliable(self) -> bool:
        """Several trades that agree with each other."""
        return self.n_trades >= MIN_TRADES and self.iqr_bp <= MAX_IQR_BP


@dataclass(frozen=True)
class PublicMarket:
    valuation_date: date
    estr: Curve
    euribor: Curve
    estr_fixing: float | None
    euribor6m_fixing: float
    ois: dict[str, ParQuote]
    irs: dict[str, ParQuote]
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class VolObservation:
    expiry_months: int
    tenor_years: int
    moneyness_bp: float    # strike - forward
    normal_vol_bp: float
    notional: float


def _number(text: str) -> float | None:
    """DTCC numbers: '1,000', '686,127,976+' (capped), '0.0;12.5' (several)."""
    parts = [p for p in text.replace(",", "").replace("+", "").split(";") if p.strip()]
    try:
        return max((float(p) for p in parts), key=abs, default=None)
    except ValueError:
        return None


def _date(text: str) -> date | None:
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def _is_estr_swap(t: dict[str, str]) -> bool:
    return t["UPI FISN"] == "NA/Swap OIS EUR" and "EUROSTR" in t["UPI Underlier Name"].upper()


def _is_euribor6m_swap(t: dict[str, str]) -> bool:
    period = "Floating rate reset frequency period-leg "
    legs = {(t[period + n], t[period.replace("period-", "period multiplier-") + n])
            for n in ("1", "2")}
    return (t["UPI FISN"] == "NA/Swap Fxd Flt EUR"
            and "EURIBOR" in t["UPI Underlier Name"].upper() and ("MNTH", "6") in legs)


def _spot_par(t: dict[str, str], day: date) -> tuple[int, float] | None:
    """(tenor, rate) of a plain spot-starting swap, None for anything else."""
    if _number(t["Other payment amount"]) or t["Package indicator"].upper() == "TRUE":
        return None  # an upfront or a package means the rate is not a par rate
    start, end = _date(t["Effective Date"]), _date(t["Expiration Date"])
    rate = _number(t["Fixed rate-Leg 1"]) or _number(t["Fixed rate-Leg 2"])
    if start is None or end is None or rate is None or not -0.05 < rate < 0.25:
        return None
    years = (end - start).days / 365.25
    if not 1 <= (start - day).days <= 6 or abs(years - round(years)) > 0.02:
        return None
    return round(years), rate


def par_quotes(trades: list[dict[str, str]], day: date, is_index) -> dict[str, ParQuote]:
    """Median par rate per standard tenor, for the swaps selected by `is_index`."""
    by_tenor: dict[int, list[float]] = defaultdict(list)
    for t in trades:
        if is_index(t) and (par := _spot_par(t, day)) and par[0] in (*STANDARD_TENORS, LONG_TENOR):
            by_tenor[par[0]].append(par[1])
    return {
        f"{n}Y": ParQuote(f"{n}Y", float(np.median(r)), len(r),
                          float(np.subtract(*np.percentile(r, [75, 25]))) * 1e4)
        for n, r in sorted(by_tenor.items())
    }


def drop_outliers(quotes: dict[str, ParQuote], fixing: float | None = None,
                  reference: dict[str, ParQuote] | None = None,
                  ) -> tuple[dict[str, ParQuote], list[str]]:
    """Remove thin quotes that disagree with their reliable neighbours.

    A quote with fewer than MIN_TRADES trades is compared with the straight
    line between the nearest reliable points on each side. Swap curves are
    humped, so the tolerance widens with the distance between those points.
    `reference` removes most of the hump: the line is then drawn through the
    basis to that (better traded) curve. `fixing` (6M index) anchors the front.
    """
    def level(n: float) -> float:
        if not reference:
            return 0.0
        xs = sorted(int(k[:-1]) for k in reference)
        return float(np.interp(n, xs, [reference[f"{x}Y"].rate for x in xs]))

    anchors = {float(k[:-1]): q.rate - level(int(k[:-1]))
               for k, q in quotes.items() if q.reliable}
    if fixing is not None:
        anchors[0.5] = fixing - level(0.5)
    kept, notes = {}, []
    for key, q in quotes.items():
        n = int(key[:-1])
        below, above = [a for a in anchors if a < n], [a for a in anchors if a > n]
        if q.n_trades < MIN_TRADES and below and above:
            lo, hi = max(below), min(above)
            line = anchors[lo] + (anchors[hi] - anchors[lo]) * (n - lo) / (hi - lo)
            gap = (q.rate - level(n) - line) * 1e4
            limit = 15.0 if lo < 1 else 4.0 + (hi - lo)
            if abs(gap) > limit:
                notes.append(f"{key} dropped: {q.n_trades} trade(s), {gap:+.1f} bp off neighbours")
                continue
        kept[key] = q
    return kept, notes


def fill_from_basis(quotes: dict[str, ParQuote],
                    reference: dict[str, ParQuote]) -> tuple[dict[str, ParQuote], list[str]]:
    """Estimate untraded tenors as the reference rate minus an interpolated basis.

    ESTR swaps often do not trade between 10Y and 30Y. Joining the two points
    directly would miss the hump that the Euribor curve shows there, whereas
    the basis between the two curves is small and smooth. The basis is held
    flat outside the traded range. Estimates carry `n_trades` = 0."""
    common = sorted(int(t[:-1]) for t in quotes if t in reference)
    if len(common) < 2:
        return quotes, []
    basis = [reference[f"{n}Y"].rate - quotes[f"{n}Y"].rate for n in common]
    filled = {t: ParQuote(t, q.rate - float(np.interp(int(t[:-1]), common, basis)), 0, 0.0)
              for t, q in reference.items() if t not in quotes and int(t[:-1]) > common[0]}
    notes = [f"estimated from the Euribor basis (no trade): {', '.join(filled)}"] if filled else []
    return dict(sorted({**quotes, **filled}.items(), key=lambda kv: int(kv[0][:-1]))), notes


def _checked(name: str, quotes: dict[str, ParQuote], fixing: float | None = None,
             reference: dict[str, ParQuote] | None = None):
    quotes, notes = drop_outliers(quotes, fixing, reference)
    missing = [f"{n}Y" for n in REQUIRED_TENORS if f"{n}Y" not in quotes]
    if missing:
        raise MarketDataUnavailable(f"{name}: no usable trade at {', '.join(missing)}")
    if long_quote := quotes.get(f"{LONG_TENOR}Y"):
        # nothing beyond it to check it against: it must at least agree with itself
        if long_quote.n_trades < 2 or long_quote.iqr_bp > MAX_IQR_BP:
            quotes = {k: q for k, q in quotes.items() if q is not long_quote}
            notes.append(f"{LONG_TENOR}Y dropped: {long_quote.n_trades} trade(s), "
                         f"dispersion {long_quote.iqr_bp:.1f} bp")
    if reference is None and f"{LONG_TENOR}Y" not in quotes:
        notes.append(f"no usable {LONG_TENOR}Y: forwards are flat beyond 30Y, which CMS 30Y "
                     "coupons depend on")
    thin = [k for k, q in quotes.items() if not q.reliable]
    if reference:
        quotes, estimated = fill_from_basis(quotes, reference)
        notes += estimated
    absent = [f"{n}Y" for n in STANDARD_TENORS if f"{n}Y" not in quotes]
    if thin:
        notes.append("thinly traded or dispersed: " + ", ".join(thin))
    if absent:
        notes.append("interpolated (no trade): " + ", ".join(absent))
    return quotes, [f"{name}: {n}" for n in notes]


def load_public_market(day: date, cache_dir: Path = DEFAULT_CACHE,
                       trades: list[dict[str, str]] | None = None) -> PublicMarket:
    """Bootstrap ESTR and Euribor 6M curves for `day` from public data.

    The ESTR fixing stands in for the 1W OIS: it anchors the very short end.
    Between 1W and 1Y the ESTR curve is interpolated (no central-bank steps).
    If the ECB portal does not answer, the curve is built without the fixing:
    only discounting below 1Y is affected, and a warning says so.
    """
    e6 = euribor6m_fixing(day, cache_dir)
    front, w0 = {}, []
    try:
        on = estr_fixing(day, cache_dir)
        front["1W"] = on
    except (MarketDataUnavailable, SourceUnreachable) as exc:
        on = None
        w0 = [f"ESTR fixing missing, curve is flat below 1Y ({exc})"]
    trades = dtcc_trades(day, cache_dir) if trades is None else trades
    irs, w2 = _checked("Euribor 6M", par_quotes(trades, day, _is_euribor6m_swap), e6)
    ois, w1 = _checked("ESTR", par_quotes(trades, day, _is_estr_swap), reference=irs)
    estr, euribor = build_eur_market(
        day, {**front, **{k: q.rate for k, q in ois.items()}}, {"6M": e6},
        {k: q.rate for k, q in irs.items()})
    return PublicMarket(day, estr, euribor, on, e6, ois, irs, w0 + w1 + w2)


def swaption_vols(trades: list[dict[str, str]], market: PublicMarket,
                  max_moneyness_bp: float = 100.0) -> list[VolObservation]:
    """Normal vols implied by the premiums of plain European swaptions.

    Keeps single trades with full terms and an uncapped notional, near the
    money. Expect a handful per day and wide dispersion: settlement type,
    premium date and intraday moves are unknown."""
    out = []
    day = market.valuation_date
    kinds = {"NA/O Call Epn Fxd Flt EUR": True, "NA/O P Epn Fxd Flt EUR": False}
    for t in trades:
        payer = kinds.get(t["UPI FISN"])
        if payer is None or t["Package indicator"].upper() == "TRUE":
            continue
        if "+" in t["Notional amount-Leg 1"] or t["Option Premium Currency"] != "EUR":
            continue
        premium, strike, notional = (_number(t[k]) for k in (
            "Option Premium Amount", "Strike Price", "Notional amount-Leg 1"))
        expiry, end = _date(t["First exercise date"]), _date(t["Maturity date of the underlier"])
        if not (premium and strike and notional and expiry and end):
            continue
        months = round((expiry - day).days / 30.4375)
        years = (end - expiry).days / 365.25
        if months < 1 or round(years) < 1 or abs(years - round(years)) > 0.04:
            continue
        swpt = make_swaption(day, f"{months}M", f"{round(years)}Y", strike, payer)
        fwd = swpt.forward(market.euribor, market.estr)
        time = (expiry - day).days / 365.0
        target = premium / (notional * swpt.annuity(market.estr))
        if abs(strike - fwd) * 1e4 > max_moneyness_bp:
            continue
        try:
            vol = brentq(lambda v: bachelier.price(fwd, strike, time, v, 1.0, payer) - target,
                         *_VOL_RANGE)
        except ValueError:
            continue  # premium outside the plausible vol range
        if math.isfinite(vol):
            out.append(VolObservation(months, round(years), (strike - fwd) * 1e4, vol * 1e4,
                                      notional))
    return out
