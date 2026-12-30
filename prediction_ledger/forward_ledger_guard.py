"""
Append-only writer for FORWARD ledger rows (accuracy plan, section 5, layer 2).

Rules enforced:
  - Forward rows are SPY only.
  - Each row is marked row_type="forward" and carries a rules_version.
  - Rows already in the file are never edited or deleted. New rows are
    appended; a row whose key (date, model, horizon) is already present is
    refused rather than overwritten.
"""

from __future__ import annotations

import csv
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, List, Mapping

from prediction_ledger.rules_versions import stamp

KEY_FIELDS = ("signal_date", "model", "horizon_days")
REQUIRED = ("signal_date", "ticker", "model", "direction", "confidence", "horizon_days")


class LedgerError(ValueError):
    pass


def append_forward_rows(path: Path, rows: Iterable[Mapping]) -> List[dict]:
    path = Path(path)
    new_rows = []
    for r in rows:
        missing = [f for f in REQUIRED if f not in r or r[f] in ("", None)]
        if missing:
            raise LedgerError(f"row missing {missing}: {dict(r)}")
        if str(r["ticker"]).upper() != "SPY":
            raise LedgerError(f"forward rows are SPY only, got {r['ticker']}")
        row = stamp(r)
        row["ticker"] = "SPY"
        row["row_type"] = "forward"
        row.setdefault("logged_at_utc", datetime.now(timezone.utc).isoformat(timespec="seconds"))
        new_rows.append({k: ("" if v is None else str(v)) for k, v in row.items()})

    existing_keys, header = set(), None
    if path.exists() and path.stat().st_size > 0:
        with path.open(newline="", encoding="utf-8") as fh:
            reader = csv.DictReader(fh)
            header = reader.fieldnames
            for old in reader:
                existing_keys.add(tuple(old.get(k, "") for k in KEY_FIELDS))

    batch_keys = set()
    for row in new_rows:
        key = tuple(row.get(k, "") for k in KEY_FIELDS)
        if key in existing_keys or key in batch_keys:
            raise LedgerError(f"forward row already logged, refusing to overwrite: {key}")
        batch_keys.add(key)

    if header is None:
        header = list(dict.fromkeys(k for row in new_rows for k in row))
    else:
        extra = {k for row in new_rows for k in row} - set(header)
        if extra:
            raise LedgerError(f"new columns {sorted(extra)} not in existing ledger header; "
                              f"start a new ledger file rather than rewrite this one")

    path.parent.mkdir(parents=True, exist_ok=True)
    write_header = not path.exists() or path.stat().st_size == 0
    with path.open("a", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=header)
        if write_header:
            writer.writeheader()
        for row in new_rows:
            writer.writerow(row)
    return new_rows
