"""Excel workbook, PNG chart and a plain-text summary (for your Gmail bot)."""
from __future__ import annotations

from datetime import datetime

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from openpyxl import Workbook
from openpyxl.formatting.rule import ColorScaleRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from . import sources as S
from .scoring import ripe_level as scoring_ripe

BLUE, ORANGE = "#257de0", "#f47230"
BAND = {"Ripe - overdone": "#cce3fd", "Ripe - justified": "#e3e3e3", "Turning": "#c9f0e4"}
STATE_FILL = {"Calm": "FFFFFF", "Watching": "FFF4D6", "Ripe - overdone": "CCE3FD",
              "Ripe - justified": "E3E3E3", "Turning": "C9F0E4", "n/a": "FFFFFF"}

MEANING = {
    "Calm": "Nothing unusual.",
    "Watching": "Fear is elevated. Build the shopping list.",
    "Ripe - overdone": "Fear is extreme but slow-moving stress (credit, NFCI, claims, liquidity) is contained. Start scaling in.",
    "Ripe - justified": "Fear is extreme AND slow-moving stress is high. Scale in smaller and slower; bigger dips likely (2008 / 2020 / FTX type).",
    "Turning": "Was ripe recently and the panic is exhausting. Confirmation zone; later but safer.",
    "n/a": "Not enough data.",
}


def latest(res: dict) -> dict:
    i = res["fear"].last_valid_index()
    P = res["pct"].loc[i]
    fear_cols = [c for c, v in res["spec"].items() if v[0] == "fear"]
    contrib = P[fear_cols].dropna().sort_values(ascending=False)
    return {
        "date": i, "fear": res["fear"].loc[i], "stress": res["stress"].loc[i],
        "exh": int(res["exh"]["count"].loc[i]), "state": res["state"].loc[i],
        "exh_detail": [c for c in res["exh"].columns if c != "count" and bool(res["exh"][c].loc[i])],
        "top": [(c, res["spec"][c][2], round(v)) for c, v in contrib.head(4).items()],
    }


def text_summary(results: list[dict]) -> str:
    lines = [f"Fear Ripeness Index - {datetime.now():%a %b %d, %Y}", ""]
    for res in results:
        L = latest(res)
        lines += [
            f"{res['name'].upper()}: {L['state']}  (as of {L['date'].date()})",
            f"  Fear {L['fear']:.0f}/100 | Stress {L['stress']:.0f}/100 | Exhaustion {L['exh']}/3"
            + (f" ({', '.join(L['exh_detail'])})" if L["exh_detail"] else ""),
            f"  {MEANING.get(L['state'], '')}",
            "  Most fearful inputs: " + "; ".join(f"{d} {v}" for _, d, v in L["top"]),
        ]
        op = res.get("opt")
        if op is not None and op["cost"].notna().any():
            j = op["cost"].last_valid_index()
            lines.append(f"  Options: {op['state'].loc[j]} | option price {op['cost'].loc[j]:.0f}/100"
                         f" | IV crush signals {int(op['crush'].loc[j])}/3")
        lines += [
            "",
        ]
    return "\n".join(lines)


def chart(results: list[dict], path, years: int = 8):
    fig, axes = plt.subplots(2 * len(results), 1, figsize=(12, 4.2 * len(results)),
                             sharex=False, gridspec_kw={"height_ratios": [1, 1] * len(results)})
    for k, res in enumerate(results):
        cut = res["price"].index[-1] - pd.DateOffset(years=years)
        px = res["price"][res["price"].index >= cut]
        fe, sr, st = (res["fear"][px.index], res["stress"].reindex(px.index),
                      res["state"].reindex(px.index))
        a1, a2 = axes[2 * k], axes[2 * k + 1]
        for ax in (a1, a2):
            for s, col in BAND.items():
                m = (st == s).values
                ax.fill_between(px.index, 0, 1, where=m, color=col, transform=ax.get_xaxis_transform(),
                                linewidth=0, label=s if ax is a1 else None)
            ax.spines[["top", "right"]].set_visible(False)
            ax.grid(axis="y", color="#eeeeee", linewidth=0.8)
        a1.plot(px.index, px.values, color="#333333", linewidth=1.4)
        a1.set_yscale("log")
        a1.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:,.0f}"))
        a1.yaxis.set_minor_formatter(matplotlib.ticker.NullFormatter())
        a1.set_title(f"{res['name'].capitalize()}: price (log) with signal zones", loc="left", fontsize=11)
        a1.legend(loc="upper left", fontsize=8, frameon=False, ncol=3)
        a2.plot(fe.index, fe.values, color=BLUE, linewidth=1.6, label="Fear (layer 1)")
        a2.plot(sr.index, sr.values, color=ORANGE, linewidth=1.6, label="Stress (layer 2)")
        a2.axhline(scoring_ripe(res["name"]), color="#999999", linewidth=0.8, linestyle="--")
        a2.set_ylim(0, 100)
        a2.set_title("Fear vs. stress (0-100 percentile; dashed = Ripe line)", loc="left", fontsize=11)
        a2.legend(loc="upper left", fontsize=8, frameon=False, ncol=2)
    fig.tight_layout()
    fig.savefig(path, dpi=130)
    plt.close(fig)


def _sheet_from_df(wb, title, df, index=True, pct_cols=(), state_col=None, widths=None):
    ws = wb.create_sheet(title)
    df = df.copy()
    if index:
        df = df.reset_index()
        df.rename(columns={df.columns[0]: "Date"}, inplace=True)
    ws.append(list(df.columns))
    for row in df.itertuples(index=False):
        ws.append([(v.date() if isinstance(v, pd.Timestamp) else
                    (None if (isinstance(v, float) and np.isnan(v)) else
                     (round(v, 2) if isinstance(v, float) else v))) for v in row])
    for c in ws[1]:
        c.font = Font(bold=True)
        c.alignment = Alignment(wrap_text=True, vertical="top")
    ws.freeze_panes = "B2"
    n = ws.max_row
    for j, col in enumerate(df.columns, 1):
        L = get_column_letter(j)
        ws.column_dimensions[L].width = (widths or {}).get(col, 12 if j > 1 else 12)
        if col in pct_cols and n > 1:
            ws.conditional_formatting.add(f"{L}2:{L}{n}", ColorScaleRule(
                start_type="num", start_value=0, start_color="FFFFFF",
                mid_type="num", mid_value=70, mid_color="FFE7A3",
                end_type="num", end_value=100, end_color="F28B82"))
    if state_col and state_col in df.columns:
        j = list(df.columns).index(state_col) + 1
        for r in range(2, n + 1):
            c = ws.cell(r, j)
            c.fill = PatternFill("solid", fgColor=STATE_FILL.get(c.value, "FFFFFF"))
        ws.column_dimensions[get_column_letter(j)].width = 18
    return ws


def workbook(results: list[dict], backtests: dict, path):
    wb = Workbook()
    ws = wb.active
    ws.title = "Today"
    ws.append(["Fear Ripeness Index", f"Run {datetime.now():%Y-%m-%d %H:%M}"])
    ws["A1"].font = Font(bold=True, size=14)
    ws.append([])
    ws.append(["Market", "As of", "State", "Fear", "Stress", "Exhaustion /3", "What it means"])
    for c in ws[3]:
        c.font = Font(bold=True)
    for res in results:
        L = latest(res)
        ws.append([res["name"].capitalize(), L["date"].date(), L["state"], round(L["fear"]),
                   round(L["stress"]), L["exh"], MEANING.get(L["state"], "")])
        ws.cell(ws.max_row, 3).fill = PatternFill("solid", fgColor=STATE_FILL.get(L["state"], "FFFFFF"))
    ws.append([])
    for res in results:
        ws.append([f"{res['name'].capitalize()} inputs", "Raw value", "Percentile (0-100)", "Layer", "Bucket"])
        for c in ws[ws.max_row]:
            c.font = Font(bold=True)
        start = ws.max_row + 1
        i = res["fear"].last_valid_index()
        for col, (layer, bucket, desc) in res["spec"].items():
            raw = res["raw"][col].loc[:i].dropna()
            pct = res["pct"][col].loc[:i].dropna()
            ws.append([desc, round(float(raw.iloc[-1]), 2) if len(raw) else "missing",
                       round(float(pct.iloc[-1])) if len(pct) else None,
                       "Fear" if layer == "fear" else "Stress", bucket])
        ws.conditional_formatting.add(f"C{start}:C{ws.max_row}", ColorScaleRule(
            start_type="num", start_value=0, start_color="FFFFFF", mid_type="num", mid_value=70,
            mid_color="FFE7A3", end_type="num", end_value=100, end_color="F28B82"))
        ws.append([])
    ws.append(["Data source status"])
    ws.cell(ws.max_row, 1).font = Font(bold=True)
    for k, v in S.STATUS.items():
        ws.append([k, v])
    for L, w in zip("ABCDEFG", (44, 14, 18, 8, 9, 13, 80)):
        ws.column_dimensions[L].width = w

    for res in results:
        nm = res["name"].capitalize()
        H = pd.DataFrame({"Price": res["price"], "Fear": res["fear"], "Stress": res["stress"],
                          "Exhaustion": res["exh"]["count"], "State": res["state"]})
        H = pd.concat([H, res["buckets"].round(1)], axis=1).dropna(subset=["Fear"])
        _sheet_from_df(wb, f"{nm} history", H.iloc[::-1],
                       pct_cols=["Fear", "Stress"] + list(res["buckets"].columns), state_col="State")
        op = res.get("opt")
        if op is not None:
            O = pd.DataFrame({"Option price": op["cost"], "Crush signals": op["crush"],
                              "Call timing": op["state"], "Implied vol": op["iv"]}).dropna(subset=["Option price"])
            _sheet_from_df(wb, f"{nm} options", O.iloc[::-1].round(2), pct_cols=["Option price"])
        summ, ep = backtests[res["name"]]
        _sheet_from_df(wb, f"{nm} backtest", summ, index=False, widths={"State": 22})
        _sheet_from_df(wb, f"{nm} episodes", ep.iloc[::-1], pct_cols=["Fear", "Stress"], state_col="State")
    wb.save(path)
