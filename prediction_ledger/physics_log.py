"""
Daily physics readings log, kept next to the ledger (not used in the vote).

Appends one row per date to prediction_ledger/physics_readings.csv. A date
already in the log is never rewritten.

Called from daily_run.py before the open:
    from prediction_ledger.physics_log import log_physics_reading
    log_physics_reading(spy_daily_df)        # SPY daily closes, oldest first
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import pandas as pd

import physics_features as pf

LOG_PATH = Path(__file__).resolve().parent / "physics_readings.csv"


def log_physics_reading(spy_daily: pd.DataFrame, as_of: Optional[pd.Timestamp] = None,
                        path: Path = LOG_PATH) -> Optional[dict]:
    as_of = pd.Timestamp(as_of or datetime.now().date())
    path = Path(path)
    date_str = as_of.date().isoformat()
    if path.exists():
        done = pd.read_csv(path, usecols=["as_of"])["as_of"].astype(str)
        if date_str in set(done):
            return None
    row = pf.latest_reading(spy_daily, as_of)
    rec = {"as_of": date_str, "ticker": "SPY",
           "logged_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    rec.update({k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in row.items()})
    out = pd.DataFrame([rec])
    out.to_csv(path, mode="a", header=not path.exists(), index=False)
    return rec
