"""Free data fetchers. Every fetcher returns a pd.Series indexed by date.

Each one fails soft: if a site is down or changes format, that input is skipped
and the report says so. Nothing here needs an API key or a subscription.
"""
from __future__ import annotations

import io
import os
import time
from datetime import datetime, timedelta

import numpy as np
import pandas as pd
import requests

from . import config as C

STATUS: dict[str, str] = {}   # input name -> "ok (N rows, last YYYY-MM-DD)" or error text


# ---------------------------------------------------------------- helpers
def _clean(s: pd.Series, name: str) -> pd.Series:
    s = pd.to_numeric(s, errors="coerce").dropna()
    idx = pd.to_datetime(s.index)
    if getattr(idx, "tz", None) is not None:
        idx = idx.tz_localize(None)
    s.index = idx.normalize()
    s = s[~s.index.duplicated(keep="last")].sort_index()
    s.name = name
    return s


def safe(name: str, fn, *args, **kwargs) -> pd.Series | None:
    try:
        s = fn(*args, **kwargs)
        if s is None or len(s) == 0:
            STATUS[name] = "no data"
            return None
        s = _clean(s, name)
        STATUS[name] = f"ok ({len(s)} rows, last {s.index[-1].date()})"
        return s
    except Exception as e:  # noqa: BLE001 - we really do want every failure to be soft
        STATUS[name] = f"FAILED: {type(e).__name__}: {str(e)[:120]}"
        return None


def _get(url, timeout=60, tries=3, **kw):
    """GET with retries. Uses curl_cffi's browser fingerprint when available
    (it comes with yfinance); some sites (FRED, CNN, AAII) stall plain requests."""
    try:
        from curl_cffi import requests as creq
        getter = lambda: creq.get(url, impersonate="chrome", timeout=timeout, **kw)
    except ImportError:
        getter = lambda: requests.get(url, headers=C.HTTP_HEADERS, timeout=timeout, **kw)
    last = None
    for attempt in range(tries):
        try:
            r = getter()
            r.raise_for_status()
            return r
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(3 * (attempt + 1))
    raise last


def _accumulate(name: str, fresh: pd.Series) -> pd.Series:
    """Merge a short-history source into our own growing history file."""
    path = C.HISTORY_DIR / f"{name}.csv"
    if path.exists():
        old = pd.read_csv(path, index_col=0, parse_dates=True).iloc[:, 0]
        fresh = pd.concat([old, fresh])
        fresh = fresh[~fresh.index.duplicated(keep="last")].sort_index()
    fresh.to_frame(name).to_csv(path)
    return fresh


def manual(name: str) -> pd.Series | None:
    """data/manual/<name>.csv with columns date,value (any header names)."""
    path = C.MANUAL_DIR / f"{name}.csv"
    if not path.exists():
        return None
    df = pd.read_csv(path)
    s = pd.Series(df.iloc[:, 1].values, index=pd.to_datetime(df.iloc[:, 0]))
    return s


# ---------------------------------------------------------------- Yahoo
_YF_CACHE: dict[str, pd.Series] = {}


def yahoo(ticker: str) -> pd.Series:
    if ticker in _YF_CACHE:
        return _YF_CACHE[ticker]
    import yfinance as yf
    df = yf.download(ticker, start=C.START_DATE, progress=False, auto_adjust=True)
    if df.empty:
        raise ValueError(f"yfinance returned nothing for {ticker}")
    close = df["Close"]
    if isinstance(close, pd.DataFrame):
        close = close.iloc[:, 0]
    _YF_CACHE[ticker] = close
    return close


# ---------------------------------------------------------------- FRED (no key)
def fred(series_id: str) -> pd.Series:
    """FRED series. With a free API key in the FRED_API_KEY environment variable it
    uses the official API (most reliable); otherwise the public CSV download."""
    key = os.environ.get("FRED_API_KEY")
    if key:
        js = _get("https://api.stlouisfed.org/fred/series/observations",
                  params={"series_id": series_id, "api_key": key, "file_type": "json"}).json()
        obs = js["observations"]
        s = pd.Series([o["value"] for o in obs], index=pd.to_datetime([o["date"] for o in obs]))
    else:
        url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}"
        df = pd.read_csv(io.StringIO(_get(url).text))
        s = pd.Series(df.iloc[:, 1].values, index=pd.to_datetime(df.iloc[:, 0]))
    s = pd.to_numeric(s, errors="coerce").dropna()
    s.to_frame(series_id).to_csv(C.CACHE_DIR / f"fred_{series_id}.csv")
    return s


def fred_cached(series_id: str) -> pd.Series:
    """FRED, falling back to the last good download if the site is slow today."""
    try:
        return fred(series_id)
    except Exception:
        path = C.CACHE_DIR / f"fred_{series_id}.csv"
        if path.exists():
            return pd.read_csv(path, index_col=0, parse_dates=True).iloc[:, 0]
        raise


# ---------------------------------------------------------------- S&P 500 breadth
def sp500_breadth() -> pd.DataFrame:
    """% of current S&P 500 members above 50/200-day MA, and % at 52-week lows.

    Survivorship bias: uses today's members, so old crashes look slightly milder
    than they were. Good enough for ranking; swap in TOS breadth CSVs if you have them.
    """
    import yfinance as yf
    cache = C.CACHE_DIR / "sp500_closes.pkl"
    closes = pd.read_pickle(cache) if cache.exists() else None
    fresh_enough = closes is not None and (
        datetime.now() - datetime.fromtimestamp(cache.stat().st_mtime) < timedelta(hours=12))

    if not fresh_enough:
        html = _get("https://en.wikipedia.org/wiki/List_of_S%26P_500_companies").text
        tickers = pd.read_html(io.StringIO(html))[0]["Symbol"].str.replace(".", "-").tolist()
        if closes is None:
            dl = yf.download(tickers, start=C.START_DATE, progress=False,
                             auto_adjust=True, threads=True)["Close"]
        else:
            dl = yf.download(tickers, period="1y", progress=False,
                             auto_adjust=True, threads=True)["Close"]
            dl = pd.concat([closes, dl])
            dl = dl[~dl.index.duplicated(keep="last")]
        closes = dl.sort_index()
        closes.to_pickle(cache)

    valid = closes.notna()
    ma50 = closes.rolling(50, min_periods=50).mean()
    ma200 = closes.rolling(200, min_periods=200).mean()
    low252 = closes.rolling(252, min_periods=200).min()
    n50 = (ma50.notna()).sum(axis=1).replace(0, np.nan)
    n200 = (ma200.notna()).sum(axis=1).replace(0, np.nan)
    return pd.DataFrame({
        "pct_above_50": ((closes > ma50) & valid).sum(axis=1) / n50 * 100,
        "pct_above_200": ((closes > ma200) & valid).sum(axis=1) / n200 * 100,
        "pct_new_lows": ((closes <= low252 * 1.0001) & low252.notna()).sum(axis=1) / n200 * 100,
    }).dropna()


# ---------------------------------------------------------------- sentiment
def cnn_fear_greed() -> pd.Series:
    url = "https://production.dataviz.cnn.io/index/fearandgreed/graphdata/2020-09-01"
    data = _get(url).json()["fear_and_greed_historical"]["data"]
    s = pd.Series({pd.to_datetime(d["x"], unit="ms"): d["y"] for d in data})
    return _accumulate("cnn_fear_greed", _clean(s, "cnn_fear_greed"))


def aaii_spread() -> pd.Series:
    """Bull minus bear. AAII's full history is members-only now, so we scrape the
    recent weeks and build our own history. Drop a full CSV in data/manual/aaii.csv
    (date, bull-minus-bear) if you get one."""
    m = manual("aaii")
    html = _get("https://www.aaii.com/sentimentsurvey/sent_results").text
    tables = pd.read_html(io.StringIO(html))
    t = next(tb for tb in tables
             if any("bull" in str(c).lower() for c in tb.columns)
             or tb.astype(str).apply(lambda col: col.str.lower().str.contains("bull")).any().any())
    if not any("bull" in str(c).lower() for c in t.columns):   # header is in the first row
        t.columns = [str(v) for v in t.iloc[0]]
        t = t.iloc[1:]
    col = lambda word: next(c for c in t.columns if word in str(c).lower())
    year = datetime.now().year
    dates = pd.to_datetime(t.iloc[:, 0].astype(str).str.strip() + f" {year}",
                           format="%b %d %Y", errors="coerce")
    if dates.isna().all():
        dates = pd.to_datetime(t.iloc[:, 0].astype(str).str.strip() + f" {year}", errors="coerce")
    dates = dates.where(dates <= pd.Timestamp.now() + pd.Timedelta(days=2),
                        dates - pd.DateOffset(years=1))
    pct = lambda c: pd.to_numeric(t[c].astype(str).str.rstrip("%"), errors="coerce").values
    s = pd.Series(pct(col("bull")) - pct(col("bear")), index=dates).dropna()
    s = _accumulate("aaii_spread", _clean(s, "aaii_spread"))
    if m is not None:
        s = pd.concat([_clean(m, "aaii"), s])
        s = s[~s.index.duplicated(keep="last")].sort_index()
    return s


def crypto_fear_greed() -> pd.Series:
    data = _get("https://api.alternative.me/fng/?limit=0&format=json").json()["data"]
    return pd.Series({pd.to_datetime(int(d["timestamp"]), unit="s"): float(d["value"])
                      for d in data})


# ---------------------------------------------------------------- crypto derivatives
def btc_funding_daily() -> pd.Series:
    """Deribit BTC-PERPETUAL funding, hourly -> daily sum (annualized %).
    Cached; only new days are fetched after the first run (~90 calls the first time)."""
    path = C.HISTORY_DIR / "btc_funding.csv"
    old = (pd.read_csv(path, index_col=0, parse_dates=True).iloc[:, 0]
           if path.exists() else None)
    start = (old.index[-1] - pd.Timedelta(days=2)) if old is not None else pd.Timestamp("2019-06-01")
    url = "https://www.deribit.com/api/v2/public/get_funding_rate_history"
    rows = []
    t0 = start
    now = pd.Timestamp.utcnow().tz_localize(None)
    while t0 < now:
        t1 = min(t0 + pd.Timedelta(days=30), now)
        params = {"instrument_name": "BTC-PERPETUAL",
                  "start_timestamp": int(t0.timestamp() * 1000),
                  "end_timestamp": int(t1.timestamp() * 1000)}
        res = _get(url, params=params).json().get("result", [])
        rows += [(pd.to_datetime(r["timestamp"], unit="ms"), r["interest_1h"]) for r in res]
        t0 = t1
        time.sleep(0.15)
    if not rows and old is None:
        raise ValueError("Deribit returned no funding data")
    hourly = pd.Series(dict(rows)).sort_index()
    daily = hourly.resample("D").sum() * 365 * 100   # annualized %
    if old is not None:
        daily = pd.concat([old, daily])
        daily = daily[~daily.index.duplicated(keep="last")].sort_index()
    daily.to_frame("btc_funding").to_csv(path)
    return daily


def cme_basis() -> pd.Series:
    """CME front-month BTC future premium over spot, % (rolls add some noise)."""
    fut, spot = yahoo("BTC=F"), yahoo("BTC-USD")
    df = pd.concat([fut, spot], axis=1, keys=["f", "s"]).dropna()
    return (df["f"] / df["s"] - 1) * 100


# ---------------------------------------------------------------- on-chain (Coin Metrics community, no key)
def coinmetrics(metric: str, asset: str = "btc") -> pd.Series:
    url = "https://community-api.coinmetrics.io/v4/timeseries/asset-metrics"
    params = {"assets": asset, "metrics": metric, "frequency": "1d",
              "start_time": "2012-01-01", "page_size": 10000}
    out = {}
    while url:
        js = _get(url, params=params).json()
        for row in js.get("data", []):
            if row.get(metric) is not None:
                out[pd.to_datetime(row["time"])] = float(row[metric])
        url, params = js.get("next_page_url"), None
    return pd.Series(out)


def stablecoin_supply() -> pd.Series:
    js = _get("https://stablecoins.llama.fi/stablecoincharts/all").json()
    return pd.Series({pd.to_datetime(int(r["date"]), unit="s"):
                      r["totalCirculatingUSD"]["peggedUSD"] for r in js})



def deribit_dvol(currency: str = "BTC") -> pd.Series:
    """Deribit DVOL (crypto VIX), daily close. Cached; history from 2021."""
    path = C.HISTORY_DIR / f"dvol_{currency.lower()}.csv"
    old = (pd.read_csv(path, index_col=0, parse_dates=True).iloc[:, 0]
           if path.exists() else None)
    start = (old.index[-1] - pd.Timedelta(days=3)) if old is not None else pd.Timestamp("2021-03-01")
    now = pd.Timestamp.utcnow().tz_localize(None)
    url = "https://www.deribit.com/api/v2/public/get_volatility_index_data"
    rows = {}
    t0 = start
    while t0 < now:
        t1 = min(t0 + pd.Timedelta(days=300), now)
        res = _get(url, params={"currency": currency, "resolution": "1D",
                                "start_timestamp": int(t0.timestamp() * 1000),
                                "end_timestamp": int(t1.timestamp() * 1000)}).json().get("result", {})
        for r in res.get("data", []):
            rows[pd.to_datetime(r[0], unit="ms").normalize()] = float(r[4])   # close
        t0 = t1
        time.sleep(0.15)
    if not rows and old is None:
        raise ValueError("Deribit returned no DVOL data")
    s = pd.Series(rows).sort_index()
    if old is not None:
        s = pd.concat([old, s])
        s = s[~s.index.duplicated(keep="last")].sort_index()
    s.to_frame(f"dvol_{currency.lower()}").to_csv(path)
    return s
