"""Settings for the Fear Ripeness Index. Edit freely."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
CACHE_DIR = DATA_DIR / "cache"        # downloaded series (auto)
HISTORY_DIR = DATA_DIR / "history"    # short-history sources we accumulate ourselves (auto)
MANUAL_DIR = DATA_DIR / "manual"      # CSVs you drop in yourself (date,value)
OUTPUT_DIR = ROOT / "output"

START_DATE = "2007-01-01"

# Rolling windows (trading days) for percentile ranks. No look-ahead: each day is
# ranked only against its own trailing window.
FEAR_WINDOW = 1260        # ~5 years
STRESS_WINDOW = 2520      # ~10 years (stress regimes are rare, so look further back)
MIN_PERIODS = 252         # need 1 year of data before a percentile counts

# State thresholds (0-100 scale)
WATCH_LEVEL = 70
RIPE_LEVEL = 85
CRYPTO_RIPE_LEVEL = 80
CRYPTO_MVRV_GATE = 1.0    # crypto is only "Ripe" once BTC MVRV < this (average holder underwater).
                          # Backtest 2015-2026: fired at all 4 cycle lows, 12-month win rate 100%.    # crypto fear rarely ranks as extreme vs its own wild history
JUSTIFIED_LEVEL = 70      # stress score at/above this = fear is "justified"
TURN_LOOKBACK = 30        # a Turning signal needs a Ripe reading within this many days
TURN_MIN_SIGNALS = 2      # exhaustion signals needed (out of 3)

# Breadth: computed from current S&P 500 members via yfinance (slow first run,
# ~500 tickers; cached afterward). Turn off if you supply breadth CSVs yourself.
BREADTH_FROM_CONSTITUENTS = True

# Forward-return horizons for the backtest (rows = trading days for equity,
# calendar days for crypto since it trades every day).
EQUITY_HORIZONS = {"1m": 21, "3m": 63, "6m": 126, "12m": 252}
CRYPTO_HORIZONS = {"1m": 30, "3m": 90, "6m": 180, "12m": 365}

HTTP_HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
}

for d in (CACHE_DIR, HISTORY_DIR, MANUAL_DIR, OUTPUT_DIR):
    d.mkdir(parents=True, exist_ok=True)
