"""Layer 1 (fear), Layer 2 (is it justified), Layer 3 (is it exhausting) and states."""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import config as C

STATES = ["Calm", "Watching", "Ripe - overdone", "Ripe - justified", "Turning"]


def pct_rank(s: pd.Series, window: int) -> pd.Series:
    """0-100 rank of today's value vs its own trailing window (no look-ahead)."""
    return s.rolling(window, min_periods=C.MIN_PERIODS).rank(pct=True) * 100


def score(X: pd.DataFrame, spec: dict, calendar_days: bool = False) -> dict:
    k = 365 / 252 if calendar_days else 1.0
    fw, sw = int(C.FEAR_WINDOW * k), int(C.STRESS_WINDOW * k)

    P = pd.DataFrame(index=X.index)
    for col, (layer, _, _) in spec.items():
        if col in X and X[col].notna().sum() >= C.MIN_PERIODS:
            P[col] = pct_rank(X[col], fw if layer == "fear" else sw)
        elif col in X and X[col].notna().any():
            # short-history input (e.g. HY OAS since FRED cut it to 3 yrs): rank vs what we have
            P[col] = X[col].expanding(min_periods=60).rank(pct=True) * 100
        else:
            P[col] = np.nan

    buckets = {}
    for col, (layer, bucket, _) in spec.items():
        buckets.setdefault((layer, bucket), []).append(col)
    B = pd.DataFrame({f"{layer}:{bucket}": P[cols].mean(axis=1)
                      for (layer, bucket), cols in buckets.items()})

    fear_cols = [c for c in B if c.startswith("fear:")]
    stress_cols = [c for c in B if c.startswith("stress:")]
    fear = B[fear_cols].mean(axis=1).where(B[fear_cols].notna().sum(axis=1) >= 2)
    stress = B[stress_cols].mean(axis=1).where(B[stress_cols].notna().sum(axis=1) >= 1)
    return {"pct": P, "buckets": B,
            "fear": fear.ewm(span=3, min_periods=1).mean(),
            "stress": stress.ewm(span=10, min_periods=1).mean()}


def apply_overrides(stress: pd.Series, market: str) -> pd.Series:
    """data/manual/overrides.csv -> date,market,stress[,note]. Floors stress for 30 days."""
    path = C.MANUAL_DIR / "overrides.csv"
    if not path.exists():
        return stress
    ov = pd.read_csv(path, parse_dates=["date"])
    ov = ov[ov["market"].str.lower().isin([market, "both"])]
    out = stress.copy()
    for _, r in ov.iterrows():
        win = (out.index >= r["date"]) & (out.index < r["date"] + pd.Timedelta(days=30))
        out[win] = np.maximum(out[win].fillna(0), float(r["stress"]))
    return out


def ripe_level(market: str) -> float:
    return C.CRYPTO_RIPE_LEVEL if market == "crypto" else C.RIPE_LEVEL


def exhaustion(price: pd.Series, fear: pd.Series, X: pd.DataFrame, market: str) -> pd.DataFrame:
    E = pd.DataFrame(index=fear.index)
    mx20 = fear.rolling(20, min_periods=1).max()
    E["fear_rolling_over"] = (mx20 >= ripe_level(market)) & (fear <= mx20 - 10)

    near_low = price <= price.rolling(60, min_periods=20).min() * 1.02
    E["price_fear_divergence"] = near_low & (fear <= fear.rolling(60, min_periods=20).max() - 15)

    if market == "equity" and X["vix_term"].notna().any():
        vt = X["vix_term"]
        E["vix_curve_normalized"] = (vt.rolling(20, min_periods=1).max() > 1.0) & (vt < 0.95)
    elif market == "crypto" and X["funding"].notna().any():
        f = -X["funding"]  # back to real funding sign
        E["funding_flipped_positive"] = (f.rolling(30, min_periods=1).min() < 0) & (f > 0)
    else:
        E["third_signal_na"] = False
    E["count"] = E.sum(axis=1).astype(int)
    return E


def states(fear: pd.Series, stress: pd.Series, exh: pd.DataFrame, ripe_at: float,
           gate: pd.Series | None = None) -> pd.Series:
    st = pd.Series("Calm", index=fear.index, dtype=object)
    st[fear >= C.WATCH_LEVEL] = "Watching"
    ripe = fear >= ripe_at
    if gate is not None:          # crypto: extreme fear only counts once holders capitulate
        ripe = ripe & gate.reindex(fear.index).fillna(True)
    justified = stress >= C.JUSTIFIED_LEVEL
    st[ripe & ~justified] = "Ripe - overdone"
    st[ripe & justified] = "Ripe - justified"
    recent_ripe = ripe.astype(int).rolling(C.TURN_LOOKBACK, min_periods=1).max().astype(bool)
    st[recent_ripe & ~ripe & (exh["count"] >= C.TURN_MIN_SIGNALS)] = "Turning"
    st[fear.isna()] = "n/a"
    return st


def run_market(name: str, price: pd.Series, X: pd.DataFrame, spec: dict) -> dict:
    X = X.reindex(columns=list(spec))   # any input missing from this run becomes NaN
    res = score(X, spec, calendar_days=(name == "crypto"))
    res["stress"] = apply_overrides(res["stress"], name)
    res["exh"] = exhaustion(price, res["fear"], X, name)
    gate = None
    if name == "crypto" and "mvrv" in X and X["mvrv"].notna().any():
        gate = (-X["mvrv"]) < C.CRYPTO_MVRV_GATE      # mvrv column is stored inverted
    res["state"] = states(res["fear"], res["stress"], res["exh"], ripe_level(name), gate)
    res["price"] = price
    res["raw"] = X
    res["spec"] = spec
    res["name"] = name
    return res


# ---------------------------------------------------------------- backtest
def backtest(res: dict, horizons: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    px, st = res["price"], res["state"]
    fwd = pd.DataFrame({h: (px.shift(-n) / px - 1) * 100 for h, n in horizons.items()})
    first_h = list(horizons.values())[1]  # pain window = 3 months
    fut_min = px[::-1].rolling(first_h, min_periods=1).min()[::-1].shift(-1)
    fwd["worst_dd_3m"] = (fut_min / px - 1) * 100

    rows = []
    ripe_any = st.isin(["Ripe - overdone", "Ripe - justified"])
    groups = [("All days (baseline)", pd.Series(True, index=st.index))] + \
             [(s, st == s) for s in STATES] + [("Ripe (either kind)", ripe_any)]
    for label, mask in groups:
        d = fwd[mask]
        if d.empty:
            continue
        row = {"State": label, "Days": int(mask.sum()),
               "Episodes": int(_episode_starts(mask).sum()) if label != "All days (baseline)" else None}
        for h in horizons:
            v = d[h].dropna()
            row[f"Avg {h} %"] = v.mean() if len(v) else np.nan
            row[f"Win {h} %"] = (v > 0).mean() * 100 if len(v) else np.nan
        row["Avg worst dip next 3m %"] = d["worst_dd_3m"].mean()
        rows.append(row)
    summary = pd.DataFrame(rows)

    sig = st.isin(["Ripe - overdone", "Ripe - justified", "Turning"])
    starts = _episode_starts(ripe_any) | _episode_starts(st == "Turning")
    ep = pd.DataFrame({"State": st, "Fear": res["fear"].round(0), "Stress": res["stress"].round(0),
                       "Exhaustion": res["exh"]["count"], "Price": px.round(2)})
    ep = pd.concat([ep, fwd.round(1)], axis=1)[starts & sig]
    return summary, ep


def _episode_starts(mask: pd.Series, gap: int = 20) -> pd.Series:
    """First day of a run, ignoring re-entries within `gap` rows of the last one."""
    m = mask.fillna(False).astype(bool)
    prior = m.shift(1, fill_value=False).astype(int).rolling(gap, min_periods=1).max().astype(bool)
    return m & ~prior
