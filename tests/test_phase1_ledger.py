"""Tests for the Phase 1 ledger helpers (no network: Yahoo is faked)."""

import json
import os
import sys
from collections import namedtuple
from datetime import datetime

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from prediction_ledger import forward_ledger_guard as guard  # noqa: E402
from prediction_ledger import physics_log, rules_versions, snapshot_market  # noqa: E402


def _row(**kw):
    base = {"signal_date": "2027-01-04", "ticker": "SPY", "model": "gann_sq9",
            "direction": "up", "confidence": 62, "horizon_days": 5}
    base.update(kw)
    return base


# ---------------------------------------------------------------- versions

def test_stamp_adds_rules_version():
    assert rules_versions.stamp(_row())["rules_version"] == rules_versions.RULES_VERSIONS["gann_sq9"]


def test_unknown_model_has_no_version():
    with pytest.raises(KeyError):
        rules_versions.stamp(_row(model="mystery"))


# ------------------------------------------------------------ ledger guard

def test_forward_rows_appended_with_type_and_version(tmp_path):
    p = tmp_path / "forward.csv"
    guard.append_forward_rows(p, [_row(), _row(model="dqn")])
    df = pd.read_csv(p)
    assert list(df["row_type"]) == ["forward", "forward"]
    assert df["rules_version"].notna().all()


def test_non_spy_rejected(tmp_path):
    with pytest.raises(guard.LedgerError):
        guard.append_forward_rows(tmp_path / "f.csv", [_row(ticker="QQQ")])


def test_existing_rows_never_overwritten(tmp_path):
    p = tmp_path / "forward.csv"
    guard.append_forward_rows(p, [_row()])
    before = p.read_bytes()
    with pytest.raises(guard.LedgerError):
        guard.append_forward_rows(p, [_row(direction="down")])   # same key
    assert p.read_bytes() == before


def test_later_append_keeps_earlier_bytes(tmp_path):
    p = tmp_path / "forward.csv"
    guard.append_forward_rows(p, [_row()])
    before = p.read_bytes()
    guard.append_forward_rows(p, [_row(signal_date="2027-01-05")])
    assert p.read_bytes().startswith(before)


def test_missing_field_rejected(tmp_path):
    bad = _row()
    del bad["confidence"]
    with pytest.raises(guard.LedgerError):
        guard.append_forward_rows(tmp_path / "f.csv", [bad])


# ---------------------------------------------------------------- snapshot

Chain = namedtuple("Chain", "calls puts")


class FakeTicker:
    def __init__(self, symbol):
        self.symbol = symbol
        self.options = ("2027-01-08", "2027-01-15")

    def history(self, period=None, interval="1d", **kw):
        n = 7 if interval == "1h" else 5
        idx = pd.date_range("2027-01-01", periods=n, freq="h" if interval == "1h" else "D")
        return pd.DataFrame({"Close": np.arange(n, dtype=float) + 500}, index=idx)

    def option_chain(self, exp):
        df = pd.DataFrame({"contractSymbol": [f"SPY{exp}C1", f"SPY{exp}C2"],
                           "strike": [500.0, 505.0], "bid": [1.0, 0.5], "ask": [1.1, 0.6]})
        return Chain(calls=df, puts=df.assign(contractSymbol=df["contractSymbol"] + "P"))


def test_snapshot_saves_all_expiries(tmp_path):
    m = snapshot_market.save_daily_snapshot(datetime(2027, 1, 4), root=tmp_path,
                                            ticker_factory=FakeTicker)
    day = tmp_path / "2027-01-04"
    assert not m["errors"]
    for exp in ("2027-01-08", "2027-01-15"):
        for side in ("calls", "puts"):
            assert (day / "options" / f"SPY_{exp}_{side}.csv").exists()
    for f in ("spy_daily.csv", "spy_hourly.csv", "vix_daily.csv", "snapshot_manifest.json"):
        assert (day / f).exists()
    assert json.loads((day / "snapshot_manifest.json").read_text())["expiries"] == list(FakeTicker("SPY").options)


def test_snapshot_skips_weekend(tmp_path):
    m = snapshot_market.save_daily_snapshot(datetime(2027, 1, 2), root=tmp_path,
                                            ticker_factory=FakeTicker)
    assert m.get("skipped") == "weekend"
    assert not any(tmp_path.iterdir())


def test_snapshot_never_overwrites(tmp_path):
    snapshot_market.save_daily_snapshot(datetime(2027, 1, 4), root=tmp_path, ticker_factory=FakeTicker)
    f = tmp_path / "2027-01-04" / "spy_daily.csv"
    before = f.read_bytes()
    m = snapshot_market.save_daily_snapshot(datetime(2027, 1, 4), root=tmp_path, ticker_factory=FakeTicker)
    assert f.read_bytes() == before
    assert m["files"]["spy_daily.csv"]["status"] == "kept existing"


# ------------------------------------------------------------- physics log

def test_physics_log_one_row_per_date(tmp_path):
    rng = np.random.default_rng(0)
    idx = pd.bdate_range("2025-01-01", periods=400)
    df = pd.DataFrame({"Close": 100 * np.exp(np.cumsum(rng.normal(0, 0.01, 400)))}, index=idx)
    p = tmp_path / "physics.csv"
    as_of = idx[-1] + pd.offsets.BDay(1)
    rec = physics_log.log_physics_reading(df, as_of, path=p)
    assert rec["data_through"].startswith(str(idx[-1].date()))
    assert physics_log.log_physics_reading(df, as_of, path=p) is None   # not rewritten
    assert len(pd.read_csv(p)) == 1
