# Fear Ripeness Index (equity + crypto)

Tells you when fear is extreme, whether the fear is **overdone or justified**, and when
it is **starting to exhaust**. It does not try to call the exact bottom. Everything uses
free data; no API keys.

## The three layers

| Layer | Question | Equity inputs | Crypto inputs |
|---|---|---|---|
| 1. Fear | How scared is the market? | VIX, VIX/VIX3M, VVIX, S&P drawdown, % stocks below 50/200-day, % at 52-wk lows, put/call, AAII, CNN Fear & Greed | Crypto Fear & Greed, BTC drawdown, BTC vs 200-day, perp funding, CME basis, MVRV |
| 2. Stress | Is the fear justified? | Persistent HYG/IEF damage, high-yield spread, Chicago Fed NFCI, 2-yr yield rise (Fed tightening), jobless claims | Stablecoin supply shrinking, BTC active addresses falling, equity stress spilling over |
| 3. Exhaustion | Is the panic wearing out? | Fear rolling off its peak, price near lows while fear is lower, VIX curve back to normal | Fear rolling off its peak, price/fear divergence, funding flipping positive |

Each input is ranked 0-100 against **its own trailing history** (5 years for fear, 10 for
stress; no look-ahead). Inputs average into buckets, and the buckets average into the Fear
and Stress scores. A source that fails just drops out for that run.

## States

| State | Rule (defaults in `config.py`) | Reading |
|---|---|---|
| Calm | Fear < 70 | Nothing unusual |
| Watching | Fear 70-85 | Build the shopping list |
| **Ripe - overdone** | Fear >= 85 (crypto: >= 80 and BTC MVRV < 1), Stress < 70 | Extreme fear without real stress. The zone you want. |
| Ripe - justified | Fear >= 85, Stress >= 70 | Real damage underneath (2008, 2020, FTX). Scale in smaller and slower; expect bigger dips |
| **Turning** | Ripe in the last 30 days, Fear back under 85, 2 of 3 exhaustion signals | Later than the low, but confirmed |

## Option price dial (timing call purchases)

At a panic low, implied volatility peaks. A call bought then can lose value as implied vol
deflates, even when the market turns (IV crush). The option-price dial (0-100) ranks
longer-dated implied vol (VIX6M), VIX vs. realized vol, the VIX curve and VVIX for
equities, and Deribit DVOL vs. realized vol for crypto. Under 30 = cheap, over 65 = expensive.

| Call timing | Rule |
|---|---|
| Wait for IV crush | Fear was ripe in the last 30 days, option price >= 65, fewer than 2 crush signals |
| Call window | Fear was ripe in the last 30 days, and 2+ crush signals or option price < 55 |
| Vol cheap / Vol expensive | No fear setup; option price <= 30 / >= 70 |

Crush signals: implied vol 20%+ off its recent spike; VIX curve back in contango (crypto:
DVOL below its 90-day average); implied vol within 10% of realized.

Equity backtest 2008-2026: after "Wait for IV crush" days, implied vol fell over the next
3 months 82% of the time (avg -14.6%). After "Call window" days it was roughly flat (+1.9%).

## Dashboard website (GitHub Pages)

`docs/index.html` is a phone-friendly page with Fear and Stress dials for each market,
exhaustion signals, the buckets behind each score, a 3-year chart, every input's number
and the backtest. It reads `docs/data/latest.json`, which every run writes.

The GitHub Actions job (`.github/workflows/daily.yml`) runs the index every evening at
22:40 UTC and commits the new numbers, and GitHub Pages republishes the page. Your PC
doesn't need to be on.

One-time setup in the GitHub repo:
1. Settings > Pages > Source: "Deploy from a branch", Branch: `main`, folder `/docs`.
2. Actions tab > "Daily Fear Index" > "Run workflow" for the first refresh.
3. Optional: Settings > Secrets and variables > Actions > New secret `FRED_API_KEY`.

If Yahoo ever blocks GitHub's servers, the job fails and the page keeps the last good
numbers. Fallback: run on your PC and `git push` the `docs/data` folder.

## Setup (Windows)

```
pip install yfinance pandas numpy requests openpyxl matplotlib lxml
python run_fear_index.py --demo        # offline check with fake data
python run_fear_index.py               # the real run
```

`python run_fear_index.py --offline` re-scores the inputs saved by the last live run
(`data/cache/inputs_*.csv`) without downloading anything. Use it after changing thresholds.

FRED (NFCI, jobless claims, high-yield spread) can be slow to respond. The script retries
and falls back to the last good download. For the most reliable path, get a free API key
at fred.stlouisfed.org (My Account > API Keys) and set it once in a command prompt:
`setx FRED_API_KEY yourkey`, then open a new command prompt.

The first live run is slow (about 500 S&P tickers for breadth, plus the Deribit funding
history). After that it only fetches new days. To skip breadth: `--no-breadth`.

Schedule it with Task Scheduler once a day after the close (for example 5:30 PM ET), like
your other scanners. `output/fear_index_summary.txt` is short text your Gmail bot can send;
attach `fear_index_chart.png` and the `.xlsx` if you want them.

## Your own data (optional, `data/manual/`)

Two-column CSVs: `date,value`. Your files take priority over the built-in sources.

| File | What | Why |
|---|---|---|
| `put_call.csv` | Daily equity put/call (TOS `$PCALL`) from your stored TOS/Schwab data | There's no free put/call history after 2019, so this input stays empty until you supply it |
| `aaii.csv` | AAII bull minus bear, weekly | The full AAII history is members-only. Without this file the script scrapes recent weeks and builds its own history over time |
| `breadth_50.csv`, `breadth_200.csv`, `new_lows.csv` | % above 50/200-day MA, % at 52-wk lows | Replaces the computed breadth, which has survivorship bias because it uses today's S&P members |
| `overrides.csv` | `date,market,stress,note` (market = equity, crypto or both) | Lets you flag a systemic event the data can't see yet (an exchange collapse, a bank failure). Puts a floor under Stress for 30 days. The news/LLM layer will write here later. |

## Data caveats

- **High-yield spread on FRED** now only covers 3 years, so it is ranked against what's
  there. The HYG/IEF ratio carries the long credit history (from 2007).
- **CNN Fear & Greed** and the **AAII scrape** use public web pages, not APIs. If either site
  changes its format, that input drops out and shows FAILED under "Data source status".
- **CME basis** uses the continuous front-month contract, so contract rolls add a bit of noise.
- **Deribit funding** goes back to 2019. Crypto Fear & Greed goes back to 2018.

## Reading the backtest

The `Equity backtest` and `Crypto backtest` sheets show forward returns (1/3/6/12 months),
win rate, and the average worst dip in the following 3 months, for each state, compared
with all days. `Episodes` lists each signal's first day so you can check it against events
you remember (Dec 2018, Mar 2020, Jun/Oct 2022, Apr 2025, the 3AC and FTX collapses,
Aug 2024).

Tune the thresholds in `config.py` only after looking at those sheets. Crypto fear may
reach 85 less often than equity fear. If it does, try `RIPE_LEVEL = 80` for crypto.

## Thinkorswim studies (`thinkscript/`)

- `FearRipeness_Equity.ts`: daily chart of SPX, SPY or /ES. Uses VIX, VIX3M, VVIX,
  `$PCALL`, `$ADSPD`, HYG and IEF.
- `FearRipeness_Crypto.ts`: daily chart of /BTC, /MBT or IBIT. **Price-only proxy**,
  because TOS can't see funding, sentiment or on-chain data.

Studies > Edit Studies > Create, then paste the code. The percentile loops are heavy, so use a
daily chart with 2-5 years of data. If it's slow, lower `length`.

## Version 2 ideas

1. **News layer.** Daily headlines (GDELT, free; or RSS feeds) scored by an LLM for
   systemic vs. idiosyncratic, new vs. rehashed, and earnings-relevant vs. narrative only.
   Output goes to `overrides.csv` (stress) and a new "news fear" bucket.
2. **Google Trends** for "stock market crash", "recession" and "bitcoin crash" (pytrends is free but unreliable).
3. **ETF flows** for spot BTC/ETH ETFs.
4. Paid sources that would add real value, if you ever want one: Glassnode or CryptoQuant
   (better on-chain data, such as short-term-holder SOPR), Coinglass (liquidations and
   aggregated open interest), or AAII membership (full sentiment history).
