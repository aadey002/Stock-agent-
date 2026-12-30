"""
Daily SPY market snapshot for the forward record (accuracy plan, Phase 1).

Each weekday, saves dated files under data/spy_study/daily/YYYY-MM-DD/:
  spy_daily.csv        last ~10 trading days of SPY daily bars
  spy_hourly.csv       last ~10 days of SPY 1-hour bars
  vix_daily.csv        last ~10 trading days of ^VIX
  options/SPY_<expiry>_calls.csv and _puts.csv  for EVERY open expiry
  snapshot_manifest.json  what was saved, row counts, and any errors

Yahoo only serves option chains for expiries open today, so these saved
files are how option history gets built. Existing files are never
overwritten: running twice on the same day keeps the first copy.

Called from daily_run.py:
    from prediction_ledger.snapshot_market import save_daily_snapshot
    save_daily_snapshot()
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
SNAP_ROOT = ROOT / "data" / "spy_study" / "daily"
SYMBOL = "SPY"


def _write_once(df: pd.DataFrame, path: Path) -> str:
    if path.exists():
        return "kept existing"
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path)
    return "saved"


def save_daily_snapshot(run_date: Optional[datetime] = None, root: Path = SNAP_ROOT,
                        ticker_factory=None, force_weekend: bool = False) -> dict:
    """Save today's SPY bars, VIX and full option chain. Returns the manifest."""
    if ticker_factory is None:
        import yfinance as yf
        ticker_factory = yf.Ticker
    run_date = run_date or datetime.now()
    if run_date.weekday() >= 5 and not force_weekend:
        return {"date": run_date.date().isoformat(), "skipped": "weekend"}

    day_dir = root / run_date.date().isoformat()
    manifest = {"date": run_date.date().isoformat(),
                "fetched_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "files": {}, "errors": {}}

    spy = ticker_factory(SYMBOL)
    jobs = {
        "spy_daily.csv": lambda: spy.history(period="10d", interval="1d", auto_adjust=False),
        "spy_hourly.csv": lambda: spy.history(period="10d", interval="1h", auto_adjust=False),
        "vix_daily.csv": lambda: ticker_factory("^VIX").history(period="10d", interval="1d",
                                                                 auto_adjust=False),
    }
    for fname, job in jobs.items():
        try:
            df = job()
            manifest["files"][fname] = {"rows": int(len(df)), "status": _write_once(df, day_dir / fname)}
        except Exception as exc:
            manifest["errors"][fname] = f"{type(exc).__name__}: {exc}"

    try:
        expiries = list(spy.options)
    except Exception as exc:
        expiries = []
        manifest["errors"]["options_list"] = f"{type(exc).__name__}: {exc}"
    manifest["expiries"] = expiries

    for exp in expiries:
        try:
            chain = spy.option_chain(exp)
            for side in ("calls", "puts"):
                df = getattr(chain, side).copy()
                df.insert(0, "snapshot_date", manifest["date"])
                df.insert(1, "expiry", exp)
                fname = f"options/{SYMBOL}_{exp}_{side}.csv"
                manifest["files"][fname] = {"rows": int(len(df)),
                                            "status": _write_once(df.set_index("contractSymbol")
                                                                  if "contractSymbol" in df else df,
                                                                  day_dir / fname)}
        except Exception as exc:
            manifest["errors"][f"options_{exp}"] = f"{type(exc).__name__}: {exc}"

    day_dir.mkdir(parents=True, exist_ok=True)
    mpath = day_dir / "snapshot_manifest.json"
    if not mpath.exists():
        mpath.write_text(json.dumps(manifest, indent=2))
    return manifest
