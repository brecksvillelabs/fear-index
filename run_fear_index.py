"""Fear Ripeness Index - equity + crypto.

    python run_fear_index.py            # live data, writes output/
    python run_fear_index.py --demo     # synthetic data, to check the pipeline offline
    python run_fear_index.py --no-breadth   # skip the 500-ticker download

Outputs (in output/):
    fear_index_YYYY-MM-DD.xlsx   Today / history / backtest / episodes sheets
    fear_index_chart.png         price with signal zones + fear vs stress
    fear_index_summary.txt       short text, ready to paste into your Gmail bot
"""
import argparse

import pandas as pd
from datetime import datetime

from fear_index import build, config as C, report, scoring, site, sources as S


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--no-breadth", action="store_true")
    ap.add_argument("--offline", action="store_true",
                    help="re-score the inputs saved by the last live run (no downloads)")
    args = ap.parse_args()
    if args.no_breadth:
        C.BREADTH_FROM_CONSTITUENTS = False

    saved_eq, saved_cr = C.CACHE_DIR / "inputs_equity.csv", C.CACHE_DIR / "inputs_crypto.csv"
    if args.demo:
        spx, EX, btc, KX = build.demo_inputs()
    elif args.offline:
        EX = pd.read_csv(saved_eq, index_col=0, parse_dates=True)
        KX = pd.read_csv(saved_cr, index_col=0, parse_dates=True)
        spx, btc = EX.pop("_price"), KX.pop("_price")
        S.STATUS["mode"] = "offline re-score of saved inputs"
    else:
        spx, EX = build.equity_inputs()

    eq = scoring.run_market("equity", spx, EX, build.EQUITY_SPEC, build.EQUITY_VOL_SPEC)

    if not (args.demo or args.offline):
        btc, KX = build.crypto_inputs(eq["stress"])
        EX.assign(_price=spx).to_csv(saved_eq)
    KX["macro_stress"] = eq["stress"].reindex(KX.index, method="ffill")
    if not (args.demo or args.offline):
        KX.assign(_price=btc).to_csv(saved_cr)
    cr = scoring.run_market("crypto", btc, KX, build.CRYPTO_SPEC, build.CRYPTO_VOL_SPEC)

    results = [eq, cr]
    bts = {"equity": scoring.backtest(eq, C.EQUITY_HORIZONS),
           "crypto": scoring.backtest(cr, C.CRYPTO_HORIZONS)}

    tag = "demo" if args.demo else datetime.now().strftime("%Y-%m-%d")
    xlsx = C.OUTPUT_DIR / f"fear_index_{tag}.xlsx"
    png = C.OUTPUT_DIR / ("fear_index_chart_demo.png" if args.demo else "fear_index_chart.png")
    txt = C.OUTPUT_DIR / ("fear_index_summary_demo.txt" if args.demo else "fear_index_summary.txt")

    report.workbook(results, bts, xlsx)
    report.chart(results, png)
    summary = report.text_summary(results)
    txt.write_text(summary, encoding="utf-8")
    if not args.demo:
        print("Dashboard data:", site.export(results, bts))

    print(summary)
    failed = {k: v for k, v in S.STATUS.items() if v.startswith("FAILED") or v == "no data"}
    if failed:
        print("Inputs skipped this run:")
        for k, v in failed.items():
            print(f"  - {k}: {v}")
    print(f"\nWrote {xlsx}\n      {png}\n      {txt}")


if __name__ == "__main__":
    main()
