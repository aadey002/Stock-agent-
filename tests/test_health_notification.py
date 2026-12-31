"""Tests for notifications/send_health_notification.py (no network: sending is faked)."""

import json
import os
import sys
from unittest import mock

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "notifications"))

import send_health_notification as shn  # noqa: E402
from notifier import Notifier  # noqa: E402

NO_CHANNELS = {"DISCORD_ENABLED": "false", "DISCORD_WEBHOOK": "", "SLACK_ENABLED": "false",
               "SLACK_WEBHOOK": "", "EMAIL_ENABLED": "false"}
DISCORD_ON = {**NO_CHANNELS, "DISCORD_ENABLED": "true", "DISCORD_WEBHOOK": "https://example.invalid/hook"}


def _run(tmp_path, env, status, capsys, sent=True):
    report = tmp_path / "health_report.json"
    report.write_text(json.dumps({"overall_status": status,
                                  "checks": {"data_freshness": {"status": status}}}))
    with mock.patch.dict(os.environ, {**env, "HEALTH_REPORT": str(report)}), \
         mock.patch.object(Notifier, "_send_discord_alert", return_value=sent) as send, \
         mock.patch.object(shn, "REPORT", str(report)):
        code = shn.main()
    return code, capsys.readouterr().out, send


def test_healthy_without_channels_warns_but_passes(tmp_path, capsys):
    code, out, _ = _run(tmp_path, NO_CHANNELS, "healthy", capsys)
    assert code == 0 and "::warning::No alert channel" in out


def test_unhealthy_without_channels_fails(tmp_path, capsys):
    code, out, _ = _run(tmp_path, NO_CHANNELS, "critical", capsys)
    assert code == 1 and "::error::" in out and "nobody was told" in out


def test_unhealthy_alert_sent_passes(tmp_path, capsys):
    code, out, send = _run(tmp_path, DISCORD_ON, "warning", capsys, sent=True)
    assert code == 0 and send.called


def test_unhealthy_alert_send_failure_fails(tmp_path, capsys):
    code, out, _ = _run(tmp_path, DISCORD_ON, "critical", capsys, sent=False)
    assert code == 1 and "could not be sent" in out


def test_healthy_lowercase_sends_nothing(tmp_path, capsys):
    code, _, send = _run(tmp_path, DISCORD_ON, "healthy", capsys)
    assert code == 0 and not send.called


def test_half_configured_channel_warns(tmp_path, capsys):
    env = {**NO_CHANNELS, "DISCORD_ENABLED": "true"}          # enabled, no webhook
    _, out, _ = _run(tmp_path, env, "healthy", capsys)
    assert "Discord is enabled but its address/webhook is not set" in out


def test_missing_report_counts_as_bad_health(tmp_path, capsys):
    with mock.patch.dict(os.environ, NO_CHANNELS), \
         mock.patch.object(shn, "REPORT", str(tmp_path / "missing.json")):
        code = shn.main()
    assert code == 1


def test_webhook_value_never_printed(tmp_path, capsys):
    _, out, _ = _run(tmp_path, DISCORD_ON, "critical", capsys, sent=False)
    assert "example.invalid" not in out
