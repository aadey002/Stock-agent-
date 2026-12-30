"""
One-time history import for the SPY study (accuracy plan, section 5c).

Saves under data/spy_study/:
  spy_daily.csv      SPY daily OHLCV, longest history Yahoo returns
  gspc_daily.csv     ^GSPC daily, longest history Yahoo returns
  vix_daily.csv      ^VIX daily, longest history Yahoo returns
  spy_hourly.csv     SPY 1-hour bars, longest window Yahoo accepts
  fred_rates.csv     FRED rates and yield-curve series (free CSV, no key)
  import_manifest.json  real first date, last date and row count of each set

No date limits are assumed. Daily sets ask Yahoo for period="max" and
report what came back. For hourly bars the script asks for the widest
window and steps it down until Yahoo accepts, then reports the real
first bar.

Usage (from the project folder):
    python scripts/import_spy_study.py

Needs: yfinance, pandas, requests. No API keys.
"""

from __future__ import annotations

import io
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import requests
import yfinance as yf

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "data" / "spy_study"

DAILY_SETS = {
    "spy_daily": "SPY",
    "gspc_daily": "^GSPC",
    "vix_daily": "^VIX",
}

# FRED series ids (daily unless noted). Check ids at fred.stlouisfed.org.
FRED_SERIES = {
    "DFF": "Effective federal funds rate",
    "DGS1MO": "1-month Treasury yield",
    "DGS3MO": "3-month Treasury yield",
    "DGS6MO": "6-month Treasury yield",
    "DGS1": "1-year Treasury yield",
    "DGS2": "2-year Treasury yield",
    "DGS5": "5-year Treasury yield",
    "DGS10": "10-year Treasury yield",
    "DGS30": "30-year Treasury yield",
    "T10Y2Y": "10-year minus 2-year spread",
    "T10Y3M": "10-year minus 3-month spread",
}
FRED_CSV_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={series}"

# Hourly windows to try, widest first (days back from today).
HOURLY_TRY_DAYS = [1000, 800, 730, 729, 725, 720, 700, 600, 365, 180, 60]


def summarize(df: pd.DataFrame, source: str, note: str = "") -> dict:
    if df is None or df.empty:
        return {"source": source, "rows": 0, "first": None, "last": None, "note": note or "no data"}
    return {
        "source": source,
        "rows": int(len(df)),
        "first": str(df.index.min()),
        "last": str(df.index.max()),
        "note": note,
    }


def fetch_daily(symbol: str) -> pd.DataFrame:
    df = yf.Ticker(symbol).history(period="max", interval="1d", auto_adjust=False, actions=True)
    df.index.name = "Date"
    return df


def fetch_hourly(symbol: str = "SPY") -> tuple[pd.DataFrame, str]:
    """Return the widest hourly window Yahoo accepts, and a note on how."""
    today = datetime.now(timezone.utc).date()
    tried = []
    for days in HOURLY_TRY_DAYS:
        start = today - timedelta(days=days)
        try:
            df = yf.Ticker(symbol).history(start=str(start), interval="1h",
                                           auto_adjust=False, raise_errors=True)
        except Exception as exc:  # Yahoo rejects windows that are too old
            tried.append(f"{days}d rejected ({type(exc).__name__})")
            continue
        if df is not None and not df.empty:
            df.index.name = "Datetime"
            tried.append(f"{days}d accepted")
            return df, "; ".join(tried)
        tried.append(f"{days}d empty")
    return pd.DataFrame(), "; ".join(tried)


def fetch_fred(series: str) -> pd.DataFrame:
    resp = requests.get(FRED_CSV_URL.format(series=series), timeout=30)
    resp.raise_for_status()
    df = pd.read_csv(io.StringIO(resp.text))
    date_col = df.columns[0]                 # "observation_date" or "DATE"
    df[date_col] = pd.to_datetime(df[date_col])
    df = df.set_index(date_col)
    df.index.name = "Date"
    df[series] = pd.to_numeric(df[series], errors="coerce")   # "." means missing
    return df[[series]]


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    manifest = {"run_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "yfinance_version": getattr(yf, "__version__", "unknown"),
                "sets": {}}
    failed = False

    for name, symbol in DAILY_SETS.items():
        try:
            df = fetch_daily(symbol)
            if df.empty:
                failed = True
            else:
                df.to_csv(OUT_DIR / f"{name}.csv")
            manifest["sets"][name] = summarize(df, f"Yahoo {symbol} 1d period=max")
        except Exception as exc:
            failed = True
            manifest["sets"][name] = summarize(None, f"Yahoo {symbol}", f"error: {exc}")

    try:
        hourly, note = fetch_hourly("SPY")
        if not hourly.empty:
            hourly.to_csv(OUT_DIR / "spy_hourly.csv")
        manifest["sets"]["spy_hourly"] = summarize(hourly, "Yahoo SPY 1h", note)
        failed |= hourly.empty
    except Exception as exc:
        failed = True
        manifest["sets"]["spy_hourly"] = summarize(None, "Yahoo SPY 1h", f"error: {exc}")

    fred_frames, fred_detail = [], {}
    for series, label in FRED_SERIES.items():
        try:
            s = fetch_fred(series)
            fred_frames.append(s)
            valid = s[series].dropna()
            fred_detail[series] = {"label": label, **summarize(valid.to_frame(), f"FRED {series}")}
        except Exception as exc:
            failed = True
            fred_detail[series] = {"label": label, **summarize(None, f"FRED {series}", f"error: {exc}")}
    if fred_frames:
        fred = pd.concat(fred_frames, axis=1).sort_index()
        fred.to_csv(OUT_DIR / "fred_rates.csv")
        manifest["sets"]["fred_rates"] = summarize(fred, "FRED combined (outer join)")
    manifest["fred_series"] = fred_detail

    (OUT_DIR / "import_manifest.json").write_text(json.dumps(manifest, indent=2))

    print(f"Saved to {OUT_DIR}")
    print(f"{'set':<14}{'rows':>8}  {'first':<27}{'last':<27}note")
    for name, info in manifest["sets"].items():
        print(f"{name:<14}{info['rows']:>8}  {str(info['first']):<27}{str(info['last']):<27}{info['note']}")
    for series, info in fred_detail.items():
        print(f"  FRED {series:<9}{info['rows']:>8}  {str(info['first']):<27}{str(info['last']):<27}{info['note']}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
