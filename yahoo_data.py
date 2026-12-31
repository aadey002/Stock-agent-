"""
Free Yahoo Finance price helpers (yfinance). Replaces the old Tiingo calls.

No API key is needed. Results use the same shape the old Tiingo code
expected, so callers change only their fetch lines:

    daily_bars("SPY", "2024-01-01")
        -> [{"date": "2024-01-02", "open": ..., "high": ..., "low": ...,
             "close": ..., "volume": ..., "adjClose": ...}, ...]  oldest first
    latest_quote("UVXY")
        -> [{"ticker": "UVXY", "last": 12.34}]

Both return an empty list on any error, which callers already treat as
"no data".

Note: "close" here is Yahoo's close with auto_adjust=False (adjusted for
splits, not dividends). Tiingo's "close" was not split-adjusted. Over the
short windows these callers use, the two match unless a split happened.
"""

from __future__ import annotations

import logging
from typing import Dict, List

logger = logging.getLogger(__name__)


def daily_bars(ticker: str, start_date: str) -> List[Dict]:
    """Daily OHLCV bars for `ticker` from `start_date` (YYYY-MM-DD) to today."""
    try:
        import yfinance as yf
        df = yf.Ticker(ticker).history(start=start_date, interval="1d", auto_adjust=False)
    except Exception as exc:
        logger.error(f"Yahoo fetch error for {ticker}: {exc}")
        return []
    if df is None or df.empty:
        logger.warning(f"Yahoo returned no data for {ticker}")
        return []
    bars = []
    for ts, row in df.iterrows():
        bars.append({
            "date": ts.strftime("%Y-%m-%d"),
            "open": float(row["Open"]),
            "high": float(row["High"]),
            "low": float(row["Low"]),
            "close": float(row["Close"]),
            "volume": float(row["Volume"]),
            "adjClose": float(row.get("Adj Close", row["Close"])),
        })
    return bars


def latest_quote(ticker: str) -> List[Dict]:
    """Most recent price for `ticker` (last 1-minute bar, else last daily close)."""
    try:
        import yfinance as yf
        t = yf.Ticker(ticker)
        df = t.history(period="1d", interval="1m")
        if df is None or df.empty:
            df = t.history(period="5d", interval="1d")
    except Exception as exc:
        logger.error(f"Yahoo quote error for {ticker}: {exc}")
        return []
    if df is None or df.empty:
        return []
    return [{"ticker": ticker, "last": float(df["Close"].iloc[-1])}]
