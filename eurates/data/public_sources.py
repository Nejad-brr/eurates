"""Download end-of-day EUR rates data from free public sources (no API key).

- ECB Data Portal: the ESTR fixing.
- Deutsche Bundesbank: the Euribor 6M fixing. Euribor is an EMMI benchmark:
  commercial use requires a licence from EMMI, whatever the channel.
- DTCC public price dissemination: every EUR swap and swaption reported under
  US (CFTC) rules, one zip per day. Published for transparency; DTCC states no
  explicit reuse terms, so keep the files local and never commit them.

Files are cached in `cache_dir` (default `data/private/`, gitignored), so a
valuation date is downloaded once and can be repriced offline.
"""
from __future__ import annotations

import csv
import io
import os
import ssl
import time
import urllib.error
import urllib.request
import zipfile
from datetime import date, timedelta
from pathlib import Path

DEFAULT_CACHE = Path("data/private")
_MAX_BYTES = 200_000_000
_ECB = ("https://data-api.ecb.europa.eu/service/data/EST/B.EU000A2X2A25.WT"
        "?startPeriod={day}&endPeriod={day}&format=csvdata&detail=dataonly")
_BUNDESBANK = ("https://api.statistiken.bundesbank.de/rest/data/BBIG1/"
               "D.D0.EUR.MMKT.EURIBOR.M06.BID._Z"
               "?startPeriod={day}&endPeriod={day}&format=sdmx_csv")
_DTCC = ("https://kgc0418-tdw-data-0.s3.amazonaws.com/cftc/eod/"
         "CFTC_CUMULATIVE_RATES_{day}.zip")


class MarketDataUnavailable(RuntimeError):
    """A public source has no usable data for the requested date."""


class SourceUnreachable(RuntimeError):
    """Network, TLS or server failure: says nothing about whether data exists."""


def _tls_context() -> ssl.SSLContext:
    """Verified TLS. Uses certifi when installed: python.org builds on macOS
    ship without root certificates."""
    try:
        import certifi
    except ImportError:
        return ssl.create_default_context()
    return ssl.create_default_context(cafile=certifi.where())


def _download(url: str, what: str, timeout: float = 15.0, attempts: int = 3) -> bytes:
    """GET with short read timeouts and retries: the ECB portal stalls at random
    and answers the very same request seconds later."""
    for attempt in range(1, attempts + 1):
        try:
            return _download_once(url, what, timeout)
        except SourceUnreachable:
            if attempt == attempts:
                raise
            time.sleep(attempt)
    raise AssertionError("unreachable")


def _download_once(url: str, what: str, timeout: float) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(request, timeout=timeout, context=_tls_context()) as response:
            body = response.read(_MAX_BYTES + 1)
    except urllib.error.HTTPError as exc:
        if exc.code in (403, 404):  # S3 answers 403 for a missing file
            raise MarketDataUnavailable(f"{what}: not published (HTTP {exc.code})") from exc
        raise SourceUnreachable(f"{what}: server error (HTTP {exc.code})") from exc
    except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
        hint = " -- try: pip install certifi" if "CERTIFICATE_VERIFY" in str(exc) else ""
        raise SourceUnreachable(f"{what}: download failed ({exc}){hint}") from exc
    if len(body) > _MAX_BYTES:
        raise MarketDataUnavailable(f"{what}: file larger than expected")
    return body


def _cached(path: Path, url: str, what: str, check) -> bytes:
    """Return the cached file, or download, `check` and store it atomically."""
    if path.exists():
        return path.read_bytes()
    body = _download(url, what)
    check(body)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_bytes(body)
    tmp.replace(path)
    return body


def _single_value(body: bytes, delimiter: str, day: date, what: str) -> float:
    rows = csv.DictReader(io.StringIO(body.decode("utf-8-sig")), delimiter=delimiter)
    for row in rows:
        if row.get("TIME_PERIOD") == day.isoformat():
            try:
                rate = float(row["OBS_VALUE"]) / 100.0
            except (KeyError, TypeError, ValueError):
                break
            if not -0.05 < rate < 0.25:
                raise MarketDataUnavailable(f"{what}: implausible value {rate:.4%} on {day}")
            return rate
    raise MarketDataUnavailable(f"{what}: nothing published for {day}")


def estr_fixing(day: date, cache_dir: Path = DEFAULT_CACHE) -> float:
    """ESTR for `day`, in decimal (published by the ECB the next morning)."""
    def parse(body):
        return _single_value(body, ",", day, "ECB ESTR fixing")
    return parse(_cached(Path(cache_dir) / f"estr_{day}.csv", _ECB.format(day=day),
                         "ECB ESTR fixing", parse))


def euribor6m_fixing(day: date, cache_dir: Path = DEFAULT_CACHE) -> float:
    """Euribor 6M for `day`, in decimal (available with about a day's delay)."""
    def parse(body):
        return _single_value(body, ";", day, "Bundesbank Euribor 6M fixing")
    return parse(_cached(Path(cache_dir) / f"euribor6m_{day}.csv",
                         _BUNDESBANK.format(day=day), "Bundesbank Euribor 6M fixing", parse))


def _read_trades(body: bytes, day: date) -> list[dict[str, str]]:
    what = f"DTCC trades for {day}"
    try:
        archive = zipfile.ZipFile(io.BytesIO(body))
        info = archive.infolist()[0]
        if info.file_size > 5 * _MAX_BYTES:
            raise MarketDataUnavailable(f"{what}: file larger than expected")
        with archive.open(info) as raw:
            rows = list(csv.DictReader(io.TextIOWrapper(raw, "utf-8-sig")))
    except (zipfile.BadZipFile, IndexError, UnicodeDecodeError) as exc:
        raise MarketDataUnavailable(f"{what}: unreadable archive ({exc})") from exc
    if not rows or "UPI FISN" not in rows[0]:
        raise MarketDataUnavailable(f"{what}: unexpected file layout")
    return rows


def dtcc_trades(day: date, cache_dir: Path = DEFAULT_CACHE) -> list[dict[str, str]]:
    """New EUR single-currency trades executed on `day`, raw DTCC fields.

    Drops amendments, terminations and compression, and any trade later
    reported as an error or corrected on the same day."""
    name = f"CFTC_CUMULATIVE_RATES_{day:%Y_%m_%d}.zip"
    body = _cached(Path(cache_dir) / name, _DTCC.format(day=f"{day:%Y_%m_%d}"),
                   f"DTCC trades for {day}", lambda b: _read_trades(b, day))
    rows = _read_trades(body, day)
    voided = {r["Original Dissemination Identifier"] for r in rows
              if r["Action type"] in ("EROR", "CORR")}
    return [
        r for r in rows
        if r["Action type"] == "NEWT" and r["Event type"] == "TRAD"
        and r["Notional currency-Leg 1"] == "EUR"
        and r["Notional currency-Leg 2"] in ("EUR", "")
        and r["Execution Timestamp"][:10] == day.isoformat()
        and r["Dissemination Identifier"] not in voided
    ]


def latest_complete_day(today: date, cache_dir: Path = DEFAULT_CACHE,
                        lookback: int = 10) -> date:
    """Most recent day before `today` with both a Euribor fixing and DTCC trades."""
    for back in range(1, lookback + 1):
        day = today - timedelta(days=back)
        if day.weekday() >= 5:
            continue
        try:
            euribor6m_fixing(day, cache_dir)
            dtcc_trades(day, cache_dir)
            return day
        except MarketDataUnavailable:
            continue
    raise MarketDataUnavailable(f"no complete day in the {lookback} days before {today}")
