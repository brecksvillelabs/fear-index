"""Write docs/data/latest.json for the dial dashboard (docs/index.html)."""
from __future__ import annotations

import json
import math
from datetime import datetime, timezone

import pandas as pd

from . import config as C
from . import sources as S
from .report import MEANING
from .scoring import CALL_MEANING, option_backtest, ripe_level

SITE_DATA = C.ROOT / "docs" / "data"

OPT_LABELS = {
    "iv_off_peak": "Implied vol 20%+ off its recent spike",
    "curve_contango": "VIX curve back in contango (VIX/VIX3M < 0.92)",
    "iv_below_90d_avg": "DVOL below its 90-day average",
    "iv_near_realized": "Implied vol within 10% of realized (not overpaying)",
}


def _options(res: dict, i, history_years: int = 3):
    op = res.get("opt")
    if op is None or op["cost"].loc[:i].notna().sum() == 0:
        return None
    j = op["cost"].loc[:i].last_valid_index()
    Sg = op["signals"]
    inputs = [{"label": desc, "raw": _num(res["raw_full"][c].loc[:j].dropna().iloc[-1]) if c in res["raw_full"] and res["raw_full"][c].loc[:j].notna().any() else None,
               "pct": _num(op["pct"][c].loc[:j].dropna().iloc[-1], 0) if c in op["pct"] and op["pct"][c].loc[:j].notna().any() else None}
              for c, (_, desc) in op["spec"].items()]
    cut = j - pd.DateOffset(years=history_years)
    h = pd.DataFrame({"c": op["cost"], "iv": op["iv"], "st": op["state"]}).loc[cut:j].dropna(subset=["c"])
    bt = option_backtest(res, C.CRYPTO_HORIZONS if res["name"] == "crypto" else C.EQUITY_HORIZONS)
    return {
        "as_of": j.strftime("%Y-%m-%d"), "cost": _num(op["cost"].loc[j], 1),
        "cost_1w": _num(op["cost"].iloc[max(op["cost"].index.get_loc(j) - (7 if res["name"] == "crypto" else 5), 0)], 1),
        "iv": _num(op["iv"].loc[:j].dropna().iloc[-1], 1) if op["iv"].loc[:j].notna().any() else None,
        "iv_name": "VIX6M" if res["name"] == "equity" else "DVOL",
        "state": op["state"].loc[j], "meaning": CALL_MEANING.get(op["state"].loc[j], ""),
        "crush": int(op["crush"].loc[j]),
        "signals": [{"label": OPT_LABELS.get(c, c), "on": bool(Sg[c].loc[j])} for c in Sg.columns],
        "inputs": inputs,
        "history": [[d.strftime("%Y-%m-%d"), _num(r.c, 1), _num(r.iv, 1), r.st] for d, r in h.iterrows()],
        "backtest": json.loads(bt.to_json(orient="records", double_precision=1)) if len(bt) else [],
    }


EXH_LABELS = {
    "fear_rolling_over": "Fear rolling off its peak",
    "price_fear_divergence": "Price near lows, fear lower than before",
    "vix_curve_normalized": "VIX curve back to normal",
    "funding_flipped_positive": "Funding flipped positive",
}


def _num(v, nd=2):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(v) or math.isinf(v) else round(v, nd)


def _market(res: dict, bt: tuple, history_years: int = 3) -> dict:
    fear, stress, st = res["fear"], res["stress"], res["state"]
    i = fear.last_valid_index()
    loc = fear.index.get_loc(i)

    def ago(n):
        j = max(loc - n, 0)
        return _num(fear.iloc[j], 1)

    inputs = []
    for col, (layer, bucket, desc) in res["spec"].items():
        raw = res["raw"][col].loc[:i].dropna()
        pct = res["pct"][col].loc[:i].dropna()
        inputs.append({
            "key": col, "label": desc, "layer": layer, "bucket": bucket,
            "raw": _num(raw.iloc[-1]) if len(raw) else None,
            "pct": _num(pct.iloc[-1], 0) if len(pct) else None,
        })

    buckets = [{"layer": k.split(":")[0], "name": k.split(":")[1],
                "score": _num(res["buckets"][k].loc[:i].dropna().iloc[-1], 0)
                if res["buckets"][k].loc[:i].notna().any() else None}
               for k in res["buckets"].columns]

    exh = res["exh"]
    signals = [{"label": EXH_LABELS.get(c, c), "on": bool(exh[c].loc[i])}
               for c in exh.columns if c != "count" and c != "third_signal_na"]

    cut = i - pd.DateOffset(years=history_years)
    h = pd.DataFrame({"p": res["price"], "f": fear, "s": stress, "st": st}).loc[cut:i].dropna(subset=["f"])
    history = [[d.strftime("%Y-%m-%d"), _num(r.p, 2), _num(r.f, 1), _num(r.s, 1), r.st]
               for d, r in h.iterrows()]

    summary, episodes = bt
    ep = episodes.iloc[::-1].head(12).reset_index()
    ep.rename(columns={ep.columns[0]: "Date"}, inplace=True)

    extra = {}
    if res["name"] == "crypto" and "mvrv" in res["raw"]:
        m = res["raw"]["mvrv"].loc[:i].dropna()
        if len(m):
            extra["mvrv"] = _num(-m.iloc[-1], 2)
            extra["mvrv_gate"] = C.CRYPTO_MVRV_GATE
            if st.loc[i] == "Watching" and fear.loc[i] >= ripe_level("crypto") and extra["mvrv"] >= C.CRYPTO_MVRV_GATE:
                extra["note"] = ("Fear is extreme, but BTC holders are still in profit on average "
                                 "(MVRV above 1), so it isn't counted as Ripe yet.")

    return {
        "name": res["name"], "as_of": i.strftime("%Y-%m-%d"),
        "state": st.loc[i], "meaning": MEANING.get(st.loc[i], ""),
        "fear": _num(fear.loc[i], 1), "stress": _num(stress.loc[i], 1),
        "fear_1d": ago(1), "fear_1w": ago(7 if res["name"] == "crypto" else 5),
        "fear_1m": ago(30 if res["name"] == "crypto" else 21),
        "exhaustion": int(exh["count"].loc[i]), "exhaustion_signals": signals,
        "price": _num(res["price"].loc[i], 2),
        "levels": {"watch": C.WATCH_LEVEL, "ripe": ripe_level(res["name"]),
                   "justified": C.JUSTIFIED_LEVEL},
        "buckets": buckets, "inputs": inputs, "history": history,
        "backtest": json.loads(summary.to_json(orient="records", double_precision=1)),
        "episodes": json.loads(ep.to_json(orient="records", date_format="iso", double_precision=1)),
        "options": _options(res, i),
        **extra,
    }


def export(results: list[dict], backtests: dict, path=None) -> str:
    path = path or SITE_DATA / "latest.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"),
        "markets": [_market(r, backtests[r["name"]]) for r in results],
        "sources": [{"name": k, "status": v} for k, v in S.STATUS.items()],
    }
    path.write_text(json.dumps(payload, separators=(",", ":"), allow_nan=False), encoding="utf-8")
    return str(path)
