"""Tests for yahoo_data.py (the Tiingo replacement). Yahoo is faked: no network."""

import os
import sys
import types
from unittest import mock

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import yahoo_data  # noqa: E402


def _fake_yf(daily=None, minute=None, error=None):
    mod = types.ModuleType("yfinance")

    class Ticker:
        def __init__(self, symbol):
            self.symbol = symbol

        def history(self, interval="1d", **kw):
            if error:
                raise error
            return minute if interval == "1m" else daily

    mod.Ticker = Ticker
    return mod


DAILY = pd.DataFrame(
    {"Open": [1.0, 2.0], "High": [1.5, 2.5], "Low": [0.5, 1.5], "Close": [1.2, 2.2],
     "Adj Close": [1.1, 2.1], "Volume": [100, 200]},
    index=pd.to_datetime(["2026-12-28", "2026-12-29"]).tz_localize("America/New_York"))


def test_daily_bars_has_tiingo_shape():
    with mock.patch.dict(sys.modules, {"yfinance": _fake_yf(daily=DAILY)}):
        bars = yahoo_data.daily_bars("SPY", "2026-12-01")
    assert [b["date"] for b in bars] == ["2026-12-28", "2026-12-29"]
    assert bars[-1]["close"] == 2.2 and bars[-1]["adjClose"] == 2.1
    assert set(bars[0]) >= {"date", "open", "high", "low", "close", "volume"}


def test_daily_bars_empty_or_error_gives_empty_list():
    with mock.patch.dict(sys.modules, {"yfinance": _fake_yf(daily=pd.DataFrame())}):
        assert yahoo_data.daily_bars("SPY", "2026-12-01") == []
    with mock.patch.dict(sys.modules, {"yfinance": _fake_yf(error=RuntimeError("down"))}):
        assert yahoo_data.daily_bars("SPY", "2026-12-01") == []


def test_latest_quote_falls_back_to_daily():
    with mock.patch.dict(sys.modules, {"yfinance": _fake_yf(daily=DAILY, minute=pd.DataFrame())}):
        assert yahoo_data.latest_quote("UVXY") == [{"ticker": "UVXY", "last": 2.2}]


def test_callers_no_longer_reference_tiingo():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for name in ["confluence_agent.py", "market_conditions.py", "sector_rotation.py",
                 "etf_holdings.py", "server.py"]:
        with open(os.path.join(root, name), encoding="utf-8") as fh:
            assert "api.tiingo.com" not in fh.read(), name
