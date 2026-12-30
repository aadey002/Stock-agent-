#!/usr/bin/env python3
"""
Unit Tests for Health Monitor
==============================

Tests monitoring/health_monitor.py after the move from Tiingo to yfinance
(check_api_connection -> check_yfinance_connection, check_data_feed ->
check_data_freshness, plus check_all_symbols).

yfinance is replaced with a fake, so these tests need no network and no
API key.

Usage:
    python -m pytest tests/test_health_monitor.py
"""

import json
import os
import sys
import tempfile
import types
import unittest
from datetime import datetime, timedelta
from unittest import mock

import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from monitoring.health_monitor import HealthMonitor, HealthStatus  # noqa: E402


def fake_yfinance(frame=None, error=None):
    """Build a stand-in yfinance module."""
    module = types.ModuleType('yfinance')

    class Ticker:
        def __init__(self, symbol):
            self.symbol = symbol

        def history(self, period='1d', **kwargs):
            if error:
                raise error
            return frame

    module.Ticker = Ticker
    return module


def write_csv(path, last_date):
    with open(path, 'w') as f:
        f.write('Date,Open,High,Low,Close,Volume\n')
        f.write(f'{last_date:%Y-%m-%d},1,1,1,1,1\n')


class InTempDir(unittest.TestCase):
    """Run each test in an empty folder with a data/ subfolder."""

    def setUp(self):
        self._old_cwd = os.getcwd()
        self._tmp = tempfile.TemporaryDirectory()
        os.chdir(self._tmp.name)
        os.makedirs('data')
        self.monitor = HealthMonitor()

    def tearDown(self):
        os.chdir(self._old_cwd)
        self._tmp.cleanup()


class TestHealthMonitor(InTempDir):

    def test_monitor_initialization(self):
        self.assertIsNotNone(self.monitor)
        self.assertEqual(self.monitor.start_time.date(), datetime.now().date())
        self.assertEqual(self.monitor.check_count, 0)
        self.assertEqual(self.monitor.get_overall_status(), HealthStatus.OFFLINE)

    def test_check_yfinance_connection_healthy(self):
        frame = pd.DataFrame({'Close': [600.25]})
        with mock.patch.dict(sys.modules, {'yfinance': fake_yfinance(frame)}):
            status = self.monitor.check_yfinance_connection()
        self.assertEqual(status, HealthStatus.HEALTHY)
        self.assertIn('600.25', self.monitor.checks['api_connection'].message)

    def test_check_yfinance_connection_empty_is_warning(self):
        with mock.patch.dict(sys.modules, {'yfinance': fake_yfinance(pd.DataFrame())}):
            status = self.monitor.check_yfinance_connection()
        self.assertEqual(status, HealthStatus.WARNING)

    def test_check_data_freshness_fresh(self):
        write_csv('data/SPY.csv', datetime.now() - timedelta(days=1))
        self.assertEqual(self.monitor.check_data_freshness(), HealthStatus.HEALTHY)

    def test_check_data_freshness_stale(self):
        write_csv('data/SPY.csv', datetime.now() - timedelta(days=10))
        self.assertEqual(self.monitor.check_data_freshness(), HealthStatus.CRITICAL)

    def test_check_all_symbols(self):
        for s in ['SPY', 'QQQ', 'IWM', 'DIA']:
            write_csv(f'data/{s}.csv', datetime.now())
        self.assertEqual(self.monitor.check_all_symbols(), HealthStatus.HEALTHY)

    def test_run_all_checks(self):
        """All three checks run and appear in the report."""
        for s in ['SPY', 'QQQ', 'IWM', 'DIA']:
            write_csv(f'data/{s}.csv', datetime.now())
        frame = pd.DataFrame({'Close': [600.0]})
        with mock.patch.dict(sys.modules, {'yfinance': fake_yfinance(frame)}):
            self.monitor.check_yfinance_connection()
        self.monitor.check_data_freshness()
        self.monitor.check_all_symbols()
        report = self.monitor.get_health_report()
        self.assertEqual(set(report['checks']), {'api_connection', 'data_freshness', 'symbol_files'})
        self.assertEqual(report['total_checks'], 3)
        self.assertEqual(report['overall_status'], 'healthy')

    def test_overall_status_logic(self):
        """Worst check wins: one critical makes the whole report critical."""
        for s in ['SPY', 'QQQ', 'IWM', 'DIA']:
            write_csv(f'data/{s}.csv', datetime.now())
        self.monitor.check_all_symbols()
        self.assertEqual(self.monitor.get_overall_status(), HealthStatus.HEALTHY)
        write_csv('data/SPY.csv', datetime.now() - timedelta(days=4))
        self.monitor.check_data_freshness()
        self.assertEqual(self.monitor.get_overall_status(), HealthStatus.WARNING)
        os.remove('data/SPY.csv')
        self.monitor.check_data_freshness()
        self.assertEqual(self.monitor.get_overall_status(), HealthStatus.CRITICAL)

    def test_save_report(self):
        self.monitor.check_all_symbols()
        path = os.path.join('monitoring', 'test_health_report.json')
        self.monitor.save_report(path)
        with open(path) as f:
            loaded = json.load(f)
        self.assertEqual(loaded['overall_status'], self.monitor.get_overall_status().value)
        self.assertIn('symbol_files', loaded['checks'])


class TestHealthMonitorEdgeCases(InTempDir):

    def test_missing_data_files(self):
        """No data files: no crash, and the checks report critical."""
        self.assertEqual(self.monitor.check_data_freshness(), HealthStatus.CRITICAL)
        self.assertEqual(self.monitor.check_all_symbols(), HealthStatus.CRITICAL)

    def test_some_symbol_files_missing(self):
        write_csv('data/SPY.csv', datetime.now())
        self.assertEqual(self.monitor.check_all_symbols(), HealthStatus.WARNING)
        self.assertIn('QQQ', self.monitor.checks['symbol_files'].message)

    def test_yfinance_error_is_critical_not_crash(self):
        """Replaces the old invalid-Tiingo-token test: a fetch error is caught."""
        broken = fake_yfinance(error=RuntimeError('network down'))
        with mock.patch.dict(sys.modules, {'yfinance': broken}):
            status = self.monitor.check_yfinance_connection()
        self.assertEqual(status, HealthStatus.CRITICAL)
        self.assertIn('network down', self.monitor.checks['api_connection'].message)

    def test_empty_csv_is_critical(self):
        with open('data/SPY.csv', 'w') as f:
            f.write('Date,Open,High,Low,Close,Volume\n')
        self.assertEqual(self.monitor.check_data_freshness(), HealthStatus.CRITICAL)


def run_tests():
    """Run both test classes; return 0 if all pass (used by run_all_tests.py)."""
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()
    suite.addTests(loader.loadTestsFromTestCase(TestHealthMonitor))
    suite.addTests(loader.loadTestsFromTestCase(TestHealthMonitorEdgeCases))
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == '__main__':
    sys.exit(run_tests())
