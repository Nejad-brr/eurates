"""Public market data feed: offline, on hand-made trades in the DTCC layout."""
import io
import urllib.error
import zipfile
from datetime import date, timedelta

import pytest

from eurates.conventions.schedule import add_tenor
from eurates.data import public_market as pm
from eurates.data import public_sources as ps
from eurates.data.csv_loader import load_quotes
from eurates.data.synthetic import SAMPLE_ESTR_OIS, SAMPLE_EURIBOR6M_IRS, sample_market
from eurates.instruments.linear import make_irs
from eurates.instruments.swaption import make_swaption

DAY = date(2026, 7, 3)
START = date(2026, 7, 7)
PERIOD = "Floating rate reset frequency period"
FIELDS = [
    "Dissemination Identifier", "Original Dissemination Identifier", "Action type", "Event type",
    "Execution Timestamp", "Effective Date", "Expiration Date", "Maturity date of the underlier",
    "First exercise date", "Notional amount-Leg 1", "Notional currency-Leg 1",
    "Notional currency-Leg 2", "Fixed rate-Leg 1", "Fixed rate-Leg 2", "Strike Price",
    "Option Premium Amount", "Option Premium Currency", "Other payment amount",
    "Package indicator", "UPI FISN", "UPI Underlier Name", f"{PERIOD}-leg 1", f"{PERIOD}-leg 2",
    f"{PERIOD} multiplier-leg 1", f"{PERIOD} multiplier-leg 2",
]


def trade(**fields):
    base = dict.fromkeys(FIELDS, "") | {
        "Action type": "NEWT", "Event type": "TRAD", "Package indicator": "FALSE",
        "Execution Timestamp": f"{DAY}T10:00:00Z", "Notional currency-Leg 1": "EUR",
        "Notional currency-Leg 2": "EUR", "Notional amount-Leg 1": "10,000,000",
    }
    return base | fields


def irs(years, rate, **kw):
    return trade(**{"UPI FISN": "NA/Swap Fxd Flt EUR", "UPI Underlier Name": "EUR-EURIBOR",
                    "Effective Date": str(START), "Fixed rate-Leg 1": str(rate),
                    "Expiration Date": str(add_tenor(START, f"{years}Y")),
                    f"{PERIOD}-leg 2": "MNTH", f"{PERIOD} multiplier-leg 2": "6"} | kw)


def ois(years, rate, **kw):
    return irs(years, rate, **{"UPI FISN": "NA/Swap OIS EUR",
                               "UPI Underlier Name": "EUR-EuroSTR-COMPOUND"} | kw)


@pytest.fixture
def trades():
    def three(make, quotes):
        return [make(int(t[:-1]), r + e) for t, r in quotes.items()
                if t.endswith("Y") for e in (-1e-5, 0.0, 1e-5)]
    return three(irs, SAMPLE_EURIBOR6M_IRS) + three(ois, SAMPLE_ESTR_OIS)


@pytest.fixture
def fixings(monkeypatch):
    monkeypatch.setattr(pm, "euribor6m_fixing", lambda *a: 0.0205)
    monkeypatch.setattr(pm, "estr_fixing", lambda *a: 0.0190)


def test_curves_reprice_the_median_trades(trades, fixings):
    mkt = pm.load_public_market(DAY, trades=trades)
    for tenor, rate in SAMPLE_EURIBOR6M_IRS.items():
        assert mkt.irs[tenor].reliable
        assert make_irs(DAY, tenor, rate).par_rate(mkt.euribor, mkt.estr) == pytest.approx(
            rate, abs=1e-8)
    assert mkt.euribor.zero_rate(10.0) == pytest.approx(
        sample_market(DAY)[1].zero_rate(10.0), abs=1e-6)


def test_only_plain_spot_euribor6m_swaps_are_used():
    noise = [
        irs(10, 0.09, **{"Package indicator": "TRUE"}),
        irs(10, 0.09, **{"Other payment amount": "0.00;250000.00"}),
        irs(10, 0.09, **{"Effective Date": str(START + timedelta(days=200))}),
        irs(10, 0.09, **{f"{PERIOD} multiplier-leg 2": "3"}),
        irs(10, 0.09, **{"UPI Underlier Name": "EUR-EuroSTR-COMPOUND"}),
        irs(10, 3.2),  # percent typed as decimal
    ]
    quotes = pm.par_quotes([irs(10, 0.0247), *noise], DAY, pm._is_euribor6m_swap)
    assert quotes == {"10Y": pm.ParQuote("10Y", 0.0247, 1, 0.0)}


def _q(years, rate, n=5):
    return f"{years}Y", pm.ParQuote(f"{years}Y", rate, n, 0.5)


def test_lonely_outlier_is_dropped_but_a_traded_level_is_kept():
    quotes = dict([_q(5, 0.0300), _q(6, 0.0320, n=1), _q(7, 0.0302)])
    kept, notes = pm.drop_outliers(quotes)
    assert set(kept) == {"5Y", "7Y"} and "6Y dropped" in notes[0]
    assert set(pm.drop_outliers(quotes | dict([_q(6, 0.0320, n=9)]))[0]) == {"5Y", "6Y", "7Y"}


def test_curve_hump_is_not_mistaken_for_an_outlier():
    # 16 Dec 2026 shape: 15Y and 20Y ESTR thin but right, 10Y and 30Y reliable
    euribor = dict([_q(10, 0.03194), _q(15, 0.03276), _q(20, 0.03285), _q(30, 0.03178)])
    estr = dict([_q(10, 0.02946), _q(15, 0.03090, n=2), _q(20, 0.03142, n=2), _q(30, 0.03077)])
    kept, notes = pm.drop_outliers(estr, reference=euribor)
    assert kept == estr and notes == []


def test_missing_benchmark_tenor_is_an_error_not_a_guess(trades, fixings):
    no_30y = [t for t in trades if t["Expiration Date"] != str(add_tenor(START, "30Y"))]
    with pytest.raises(ps.MarketDataUnavailable, match="30Y"):
        pm.load_public_market(DAY, trades=no_30y)


def test_curve_survives_an_unreachable_ecb(trades, fixings, monkeypatch):
    def down(*a):
        raise ps.SourceUnreachable("timeout")
    monkeypatch.setattr(pm, "estr_fixing", down)
    mkt = pm.load_public_market(DAY, trades=trades)
    assert mkt.estr_fixing is None
    assert "ESTR fixing missing" in mkt.warnings[0]


@pytest.mark.parametrize("payer", [True, False])
def test_swaption_vol_round_trip(trades, fixings, payer):
    mkt = pm.load_public_market(DAY, trades=trades)
    swpt = make_swaption(DAY, "12M", "10Y", 0.028, payer)
    premium = 5e7 * swpt.price(mkt.euribor, mkt.estr, 0.0080)
    fisn = "NA/O Call Epn Fxd Flt EUR" if payer else "NA/O P Epn Fxd Flt EUR"
    fields = {"UPI FISN": fisn, "Strike Price": "0.028", "Option Premium Amount": f"{premium:,.2f}",
              "Option Premium Currency": "EUR", "Notional amount-Leg 1": "50,000,000",
              "First exercise date": str(swpt.expiry),
              "Maturity date of the underlier": str(add_tenor(swpt.expiry, "10Y"))}
    capped = trade(**fields | {"Notional amount-Leg 1": "50,000,000+"})
    absurd = trade(**fields | {"Option Premium Amount": f"{premium * 50:,.2f}"})
    (obs,) = pm.swaption_vols([trade(**fields), capped, absurd], mkt)
    assert (obs.expiry_months, obs.tenor_years) == (12, 10)
    assert obs.normal_vol_bp == pytest.approx(80.0, abs=0.01)


# --------------------------------------------------------------------- #
# downloads
# --------------------------------------------------------------------- #
def _zip(rows):
    text = io.StringIO()
    import csv
    writer = csv.DictWriter(text, FIELDS)
    writer.writeheader()
    writer.writerows(rows)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("trades.csv", text.getvalue())
    return out.getvalue()


def test_trades_are_cached_and_voided_ones_removed(tmp_path, monkeypatch):
    rows = [
        irs(10, 0.0247, **{"Dissemination Identifier": "1"}),
        irs(10, 0.2470, **{"Dissemination Identifier": "2"}),
        irs(10, 0.0247, **{"Dissemination Identifier": "3", "Action type": "EROR",
                           "Original Dissemination Identifier": "2"}),
        irs(10, 0.0247, **{"Dissemination Identifier": "4", "Event type": "COMP"}),
    ]
    calls = []
    monkeypatch.setattr(ps, "_download", lambda url, what: calls.append(url) or _zip(rows))
    for _ in range(2):
        assert [t["Dissemination Identifier"] for t in ps.dtcc_trades(DAY, tmp_path)] == ["1"]
    assert len(calls) == 1


def test_unpublished_fixing_is_reported_and_never_cached(tmp_path, monkeypatch):
    body = b"TIME_PERIOD;OBS_VALUE\n2026-07-03;.\n"
    monkeypatch.setattr(ps, "_download", lambda url, what: body)
    with pytest.raises(ps.MarketDataUnavailable):
        ps.euribor6m_fixing(DAY, tmp_path)
    assert list(tmp_path.iterdir()) == []
    monkeypatch.setattr(ps, "_download", lambda url, what: body.replace(b";.", b";2.05"))
    assert ps.euribor6m_fixing(DAY, tmp_path) == pytest.approx(0.0205)


@pytest.mark.parametrize("error, expected, tries", [
    (urllib.error.HTTPError("u", 404, "no", None, None), ps.MarketDataUnavailable, 1),
    (urllib.error.HTTPError("u", 504, "slow", None, None), ps.SourceUnreachable, 3),
    (TimeoutError("stalled"), ps.SourceUnreachable, 3),
])
def test_outage_is_not_reported_as_missing_data(monkeypatch, error, expected, tries):
    calls = []

    def fail(*a, **k):
        calls.append(1)
        raise error
    monkeypatch.setattr(ps.urllib.request, "urlopen", fail)
    monkeypatch.setattr(ps.time, "sleep", lambda s: None)
    with pytest.raises(expected):
        ps._download("https://example.invalid", "test")
    assert len(calls) == tries


def test_csv_in_percent_is_refused(tmp_path):
    path = tmp_path / "q.csv"
    path.write_text("tenor,rate\n10Y,2.47\n")
    with pytest.raises(ValueError, match="decimal"):
        load_quotes(path)


def test_40y_quote_extends_the_curve_when_it_is_trustworthy(trades, fixings):
    without = pm.load_public_market(DAY, trades=trades)
    assert any("no usable 40Y" in w and "Euribor" in w for w in without.warnings)

    extended = pm.load_public_market(DAY, trades=trades + [irs(40, 0.0240), irs(40, 0.02401)])
    assert "40Y" in extended.irs
    assert not any("40Y" in w and "Euribor" in w and "no usable" in w for w in extended.warnings)
    assert extended.euribor.zero_rate(20.0) == pytest.approx(without.euribor.zero_rate(20.0),
                                                             abs=1e-8)
    assert extended.euribor.zero_rate(39.0) < without.euribor.zero_rate(39.0)


@pytest.mark.parametrize("rates", [[0.0240], [0.0240, 0.0290]])
def test_40y_quote_nothing_can_confirm_is_dropped(trades, fixings, rates):
    mkt = pm.load_public_market(DAY, trades=trades + [irs(40, r) for r in rates])
    assert "40Y" not in mkt.irs
    assert any("40Y dropped" in w for w in mkt.warnings)


def test_untraded_estr_tenors_follow_the_basis_not_a_straight_line():
    reference = dict([_q(5, 0.0300), _q(10, 0.0330), _q(20, 0.0345), _q(30, 0.0325),
                      _q(40, 0.0305)])
    traded = dict([_q(5, 0.0270), _q(10, 0.0306), _q(30, 0.0315)])  # basis 30, 24, 10 bp
    filled, notes = pm.fill_from_basis(traded, reference)
    assert list(filled) == ["5Y", "10Y", "20Y", "30Y", "40Y"]
    assert filled["20Y"].rate == pytest.approx(0.0345 - 0.0017)   # basis halfway: 17 bp
    assert filled["40Y"].rate == pytest.approx(0.0305 - 0.0010)   # basis held flat
    assert filled["20Y"].n_trades == 0 and not filled["20Y"].reliable
    assert filled["10Y"] == traded["10Y"]
    assert "20Y" in notes[0]
