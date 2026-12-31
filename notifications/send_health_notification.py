#!/usr/bin/env python3
"""
Send the health report as an alert, and make the CI job say so when it can't.

Used by .github/workflows/health_check.yml after monitoring/health_monitor.py.

Exit codes and GitHub Actions annotations:
  - Health OK, no alert channel set up      -> warning, exit 0
  - Health bad, no alert channel set up     -> error,   exit 1 (nobody was told)
  - Alert channel set up but the send fails -> error,   exit 1
  - Health report missing or unreadable     -> treated as bad health
  - A half-set-up channel (enabled without a webhook, or the reverse) -> warning

Never prints webhook addresses or other secret values.
"""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from notifier import Notifier  # noqa: E402

REPORT = os.environ.get("HEALTH_REPORT", "monitoring/health_report.json")


def annotate(level: str, message: str) -> None:
    """GitHub Actions annotation (shows on the run page); plain text elsewhere."""
    print(f"::{level}::{message}")


def main() -> int:
    notifier = Notifier()

    for problem in notifier.config_problems():
        annotate("warning", f"Alert setup: {problem}.")

    try:
        with open(REPORT, encoding="utf-8") as fh:
            health = json.load(fh)
    except Exception as exc:
        health = {"overall_status": "CRITICAL",
                  "checks": {"health_report": {"status": "CRITICAL"}}}
        annotate("error", f"Could not read {REPORT}: {type(exc).__name__}")

    status = str(health.get("overall_status", "UNKNOWN")).upper()
    channels = notifier.configured_channels()
    print(f"Health status: {status}. Alert channels set up: {', '.join(channels) or 'none'}.")

    if not channels:
        if status == "HEALTHY":
            annotate("warning", "No alert channel is set up (DISCORD_ENABLED/DISCORD_WEBHOOK, "
                                "SLACK_ENABLED/SLACK_WEBHOOK or EMAIL_*). Health is OK now, but a "
                                "problem would not be reported to anyone.")
            return 0
        annotate("error", f"Health is {status} but no alert channel is set up, so nobody was told.")
        return 1

    if status == "HEALTHY":
        print("Health OK; no alert needed.")
        return 0

    if notifier.send_health_alert(health):
        print("Health alert sent.")
        return 0
    annotate("error", f"Health is {status} and the alert could not be sent on: {', '.join(channels)}.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
