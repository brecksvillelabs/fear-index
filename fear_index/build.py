"""Turn raw series into model inputs.

Every input is oriented so that HIGHER = MORE FEAR (layer 1) or MORE REAL STRESS
(layer 2). The scoring step then ranks each one against its own history.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import config as C
from . import sources as S

# name -> (layer, bucket, description)
EQUITY_SPEC = {
    "vix":            ("fear",   "Volatility", "VIX level"),
    "vix_term":       ("fear",   "Volatility", "VIX / VIX3M (>1 = panic, inverted)"),
    "vvix":           ("fear",   "Volatility", "VVIX (vol of vol)"),
    "spx_drawdown":   ("fear",   "Price & breadth", "S&P 500 % below 1-yr high"),
    "breadth_50":     ("fear",   "Price & breadth", "% of S&P stocks BELOW 50-day MA"),
    "breadth_200":    ("fear",   "Price & breadth", "% of S&P stocks BELOW 200-day MA"),
    "new_lows":       ("fear",   "Price & breadth", "% of S&P stocks at 52-wk lows"),
    "put_call":       ("fear",   "Sentiment", "Equity put/call, 10-day avg ($PCALL CSV)"),
    "aaii":           ("fear",   "Sentiment", "AAII bear minus bull"),
    "cnn_fg":         ("fear",   "Sentiment", "CNN Fear & Greed, inverted"),
    "credit_mom":     ("fear",   "Credit panic", "HYG/IEF 20-day drop (fast credit selling)"),
    "credit_dd":      ("stress", "Credit", "HYG/IEF % below 1-yr high, 60-day avg (persistent)"),
    "hy_oas":         ("stress", "Credit", "High-yield spread 20-day avg (FRED, 3-yr history)"),
    "nfci":           ("stress", "Financial conditions", "Chicago Fed NFCI"),
    "rate_shock":     ("stress", "Fed tightening", "2-yr Treasury yield 6-month rise, bp"),
    "claims":         ("stress", "Economy", "Jobless claims 4-wk avg vs 1-yr low"),
}

# Option-price inputs (higher = options more expensive). Not part of fear/stress.
EQUITY_VOL_SPEC = {
    "iv_long":   (2.0, "Longer-dated implied vol (VIX6M; VIX3M if missing)"),
    "iv_vs_rv":  (1.0, "VIX vs S&P 20-day realized vol (ratio)"),
    "vix_term":  (1.0, "VIX / VIX3M (>1 = panic pricing)"),
    "vvix":      (1.0, "VVIX (vol of vol)"),
}
CRYPTO_VOL_SPEC = {
    "dvol":       (2.0, "BTC implied vol (Deribit DVOL)"),
    "dvol_vs_rv": (1.0, "DVOL vs BTC 30-day realized vol (ratio)"),
}

CRYPTO_SPEC = {
    "crypto_fg":      ("fear",   "Sentiment", "Crypto Fear & Greed, inverted"),
    "btc_drawdown":   ("fear",   "Price", "BTC % below 1-yr high"),
    "btc_vs_200d":    ("fear",   "Price", "BTC % below 200-day MA"),
    "funding":        ("fear",   "Derivatives", "BTC perp funding 7-day avg, inverted"),
    "cme_basis":      ("fear",   "Derivatives", "CME futures premium 7-day avg, inverted"),
    "mvrv":           ("fear",   "On-chain", "BTC MVRV, inverted (low = holders underwater)"),
    "stables_growth": ("stress", "Liquidity", "Stablecoin supply 90-day shrink"),
    "active_addr":    ("stress", "Network", "BTC active addresses 30d vs 1-yr avg, inverted"),
    "macro_stress":   ("stress", "Macro spillover", "Equity stress score (credit/NFCI/claims)"),
}


def _dd(px: pd.Series, n: int = 252) -> pd.Series:
    return -(px / px.rolling(n, min_periods=20).max() - 1) * 100


def _align(s: pd.Series | None, idx: pd.DatetimeIndex) -> pd.Series:
    if s is None:
        return pd.Series(np.nan, index=idx)
    return s.reindex(idx.union(s.index)).sort_index().ffill(limit=10).reindex(idx)


def equity_inputs() -> tuple[pd.Series, pd.DataFrame]:
    spx = S.safe("SPX (^GSPC)", S.yahoo, "^GSPC")
    if spx is None:
        raise RuntimeError("Can't get S&P 500 prices; check internet / yfinance.")
    idx = spx.index
    vix = S.safe("VIX", S.yahoo, "^VIX")
    vix3m = S.safe("VIX3M", S.yahoo, "^VIX3M")
    vvix = S.safe("VVIX", S.yahoo, "^VVIX")
    hyg = S.safe("HYG", S.yahoo, "HYG")
    ief = S.safe("IEF", S.yahoo, "IEF")

    X = pd.DataFrame(index=idx)
    X["vix"] = _align(vix, idx)
    X["vix_term"] = _align(vix, idx) / _align(vix3m, idx)
    X["vvix"] = _align(vvix, idx)
    vix6m = S.safe("VIX6M", S.yahoo, "^VIX6M")
    X["iv_long"] = _align(vix6m, idx).fillna(_align(vix3m, idx)) if vix6m is not None else _align(vix3m, idx)
    rv20 = np.log(spx / spx.shift(1)).rolling(20).std() * np.sqrt(252) * 100
    X["iv_vs_rv"] = X["vix"] / rv20.replace(0, np.nan)
    X["spx_drawdown"] = _dd(spx)

    # breadth: your CSVs win, else compute from constituents
    b50, b200, lows = (S.safe("breadth_50 (manual)", S.manual, "breadth_50"),
                       S.safe("breadth_200 (manual)", S.manual, "breadth_200"),
                       S.safe("new_lows (manual)", S.manual, "new_lows"))
    if (b50 is None or b200 is None) and C.BREADTH_FROM_CONSTITUENTS:
        try:
            full = S.sp500_breadth()
            S.STATUS["S&P breadth (constituents)"] = f"ok (last {full.index[-1].date()})"
        except Exception as e:  # noqa: BLE001
            full = None
            S.STATUS["S&P breadth (constituents)"] = f"FAILED: {type(e).__name__}: {str(e)[:120]}"
        if full is not None:
            b50 = b50 if b50 is not None else full["pct_above_50"]
            b200 = b200 if b200 is not None else full["pct_above_200"]
            lows = lows if lows is not None else full["pct_new_lows"]
    X["breadth_50"] = 100 - _align(b50, idx)
    X["breadth_200"] = 100 - _align(b200, idx)
    X["new_lows"] = _align(lows, idx)

    pc = S.safe("put_call (manual $PCALL)", S.manual, "put_call")
    X["put_call"] = _align(pc, idx).rolling(10, min_periods=5).mean()
    X["aaii"] = -_align(S.safe("AAII", S.aaii_spread), idx).rolling(4, min_periods=1).mean()
    X["cnn_fg"] = 100 - _align(S.safe("CNN Fear & Greed", S.cnn_fear_greed), idx)

    if hyg is not None and ief is not None:
        ratio = _align(hyg, idx) / _align(ief, idx)
        X["credit_dd"] = _dd(ratio).rolling(60, min_periods=20).mean()
        X["credit_mom"] = -(ratio / ratio.shift(20) - 1) * 100
    else:
        X["credit_dd"] = X["credit_mom"] = np.nan
    X["hy_oas"] = _align(S.safe("HY OAS (FRED)", S.fred_cached, "BAMLH0A0HYM2"), idx).rolling(20, min_periods=5).mean()
    X["nfci"] = _align(S.safe("NFCI (FRED)", S.fred_cached, "NFCI"), idx)
    y2 = S.safe("2-yr Treasury (FRED)", S.fred_cached, "DGS2")
    X["rate_shock"] = (_align(y2, idx) - _align(y2, idx).shift(126)) * 100 if y2 is not None else np.nan
    claims = S.safe("Initial claims (FRED)", S.fred_cached, "ICSA")
    if claims is not None:
        c4 = claims.rolling(4).mean()
        X["claims"] = _align((c4 / c4.rolling(52, min_periods=26).min() - 1) * 100, idx)
    else:
        X["claims"] = np.nan
    return spx, X[list(dict.fromkeys(list(EQUITY_SPEC) + list(EQUITY_VOL_SPEC)))]


def crypto_inputs(equity_stress: pd.Series | None) -> tuple[pd.Series, pd.DataFrame]:
    btc = S.safe("BTC-USD", S.yahoo, "BTC-USD")
    if btc is None:
        raise RuntimeError("Can't get BTC prices; check internet / yfinance.")
    idx = pd.date_range(btc.index[0], btc.index[-1], freq="D")
    btc = btc.reindex(idx).ffill()

    X = pd.DataFrame(index=idx)
    X["crypto_fg"] = 100 - _align(S.safe("Crypto Fear & Greed", S.crypto_fear_greed), idx)
    X["btc_drawdown"] = _dd(btc, 365)
    X["btc_vs_200d"] = -(btc / btc.rolling(200, min_periods=100).mean() - 1) * 100
    X["funding"] = -_align(S.safe("BTC funding (Deribit)", S.btc_funding_daily), idx).rolling(7, min_periods=3).mean()
    X["cme_basis"] = -_align(S.safe("CME basis", S.cme_basis), idx).rolling(7, min_periods=3).mean()
    X["mvrv"] = -_align(S.safe("BTC MVRV (Coin Metrics)", S.coinmetrics, "CapMVRVCur"), idx)

    st = S.safe("Stablecoin supply (DefiLlama)", S.stablecoin_supply)
    X["stables_growth"] = -(_align(st, idx).pct_change(90, fill_method=None) * 100) if st is not None else np.nan
    aa = S.safe("BTC active addresses (Coin Metrics)", S.coinmetrics, "AdrActCnt")
    if aa is not None:
        a = _align(aa, idx)
        X["active_addr"] = -(a.rolling(30).mean() / a.rolling(365, min_periods=180).mean() - 1) * 100
    else:
        X["active_addr"] = np.nan
    X["macro_stress"] = _align(equity_stress, idx) if equity_stress is not None else np.nan
    dv = S.safe("BTC DVOL (Deribit)", S.deribit_dvol)
    X["dvol"] = _align(dv, idx)
    rv30 = np.log(btc / btc.shift(1)).rolling(30).std() * np.sqrt(365) * 100
    X["dvol_vs_rv"] = X["dvol"] / rv30.replace(0, np.nan)
    return btc, X[list(CRYPTO_SPEC) + list(CRYPTO_VOL_SPEC)]


# ---------------------------------------------------------------- demo data
def demo_inputs(seed: int = 7):
    """Synthetic markets with scripted panics, for testing the pipeline offline."""
    rng = np.random.default_rng(seed)

    def market(n, freq, vol, panics):
        idx = pd.bdate_range("2010-01-01", periods=n) if freq == "B" else pd.date_range("2016-01-01", periods=n)
        shock = np.zeros(n)
        for start, depth, justified in panics:
            shock[start:start + 40] -= depth / 40
            shock[start + 40:start + 160] += depth / 160 * (0.6 if justified else 1.3)
        r = rng.normal(0.0003, vol, n) + shock
        px = pd.Series(100 * np.exp(np.cumsum(r)), index=idx)
        stress_flag = np.zeros(n)
        for start, depth, justified in panics:
            if justified:
                stress_flag[start - 20:start + 120] += 1
        return px, stress_flag

    def noisy(base, k=1.0):
        return base + rng.normal(0, k, len(base))

    eq_px, eq_flag = market(4200, "B", 0.009,
                            [(600, 0.35, True), (1500, 0.15, False), (2500, 0.25, False),
                             (3300, 0.30, True), (3900, 0.12, False)])
    dd = _dd(eq_px)
    E = pd.DataFrame(index=eq_px.index)
    E["vix"] = 12 + dd * 1.4 + noisy(np.zeros(len(dd)), 2)
    E["vix_term"] = 0.85 + dd / 60 + noisy(np.zeros(len(dd)), 0.03)
    E["vvix"] = 85 + dd * 2 + noisy(np.zeros(len(dd)), 5)
    E["spx_drawdown"] = dd
    E["breadth_50"] = (30 + dd * 2.5 + noisy(np.zeros(len(dd)), 8)).clip(0, 100)
    E["breadth_200"] = (25 + dd * 2 + noisy(np.zeros(len(dd)), 6)).clip(0, 100)
    E["new_lows"] = (dd * 0.6 + noisy(np.zeros(len(dd)), 1)).clip(0, None)
    E["put_call"] = 0.6 + dd / 80 + noisy(np.zeros(len(dd)), 0.05)
    E["aaii"] = -5 + dd * 1.2 + noisy(np.zeros(len(dd)), 8)
    E["cnn_fg"] = np.nan                      # simulate a source that failed
    E["credit_dd"] = eq_flag * 6 + noisy(np.zeros(len(dd)), 0.8) + dd * 0.05
    E["credit_mom"] = eq_flag * 2 + noisy(np.zeros(len(dd)), 0.7)
    E["hy_oas"] = np.where(np.arange(len(dd)) > len(dd) - 750, 3 + eq_flag * 3 + noisy(np.zeros(len(dd)), 0.2), np.nan)
    E["nfci"] = -0.5 + eq_flag * 0.8 + noisy(np.zeros(len(dd)), 0.1)
    E["claims"] = 5 + eq_flag * 25 + noisy(np.zeros(len(dd)), 3)

    bt_px, bt_flag = market(3600, "D", 0.03,
                            [(500, 0.8, False), (1300, 0.6, True), (2400, 0.7, True), (3100, 0.4, False)])
    bdd = _dd(bt_px, 365)
    K = pd.DataFrame(index=bt_px.index)
    K["crypto_fg"] = (60 + bdd * 0.8 + noisy(np.zeros(len(bdd)), 8)).clip(0, 100)
    K["btc_drawdown"] = bdd
    K["btc_vs_200d"] = -(bt_px / bt_px.rolling(200, min_periods=100).mean() - 1) * 100
    K["funding"] = -(10 - bdd * 0.25 + noisy(np.zeros(len(bdd)), 4))
    K["cme_basis"] = -(0.8 - bdd * 0.02 + noisy(np.zeros(len(bdd)), 0.3))
    K["mvrv"] = -(2.2 - bdd * 0.02 + noisy(np.zeros(len(bdd)), 0.1))
    K["stables_growth"] = bt_flag * 8 - 3 + noisy(np.zeros(len(bdd)), 2)
    K["active_addr"] = bt_flag * 10 + noisy(np.zeros(len(bdd)), 4)
    K["macro_stress"] = np.nan  # filled after equity scoring
    for n in list(E.columns) + list(K.columns):
        S.STATUS.setdefault(n, "demo")
    return eq_px, E, bt_px, K
