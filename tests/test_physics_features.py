"""Tests for physics_features.py, including no-look-ahead checks."""

import math
import os
import sys

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import physics_features as pf  # noqa: E402

SMALL = {"speed": (5, 20), "cycle": 128, "ou": 60, "entropy": 60, "hurst": 128, "tails": 120}


def _random_walk(n=600, seed=0, start=100.0, vol=0.01):
    rng = np.random.default_rng(seed)
    logp = math.log(start) + np.cumsum(rng.normal(0, vol, n))
    idx = pd.bdate_range("2020-01-01", periods=n)
    return pd.DataFrame({"Close": np.exp(logp)}, index=idx)


# ---------------------------------------------------------------- look-ahead


def test_truncation_gives_identical_past_rows():
    """Rows up to D must not change when data after D is removed."""
    df = _random_walk()
    full = pf.compute_physics_features(df, windows=SMALL)
    cut = 450
    part = pf.compute_physics_features(df.iloc[:cut], windows=SMALL)
    pd.testing.assert_frame_equal(full.iloc[:cut], part)


def test_changing_future_prices_does_not_change_past_rows():
    df = _random_walk(seed=1)
    base = pf.compute_physics_features(df, windows=SMALL)
    shocked = df.copy()
    shocked.iloc[400:, 0] *= 3.0                    # huge future jump
    after = pf.compute_physics_features(shocked, windows=SMALL)
    # With lag=1 the row for index 400 uses data only through 399.
    pd.testing.assert_frame_equal(base.iloc[:401], after.iloc[:401])
    # And the shock must show up once it is in the past.
    assert not np.allclose(base["speed_5"].iloc[402:410], after["speed_5"].iloc[402:410])


def test_lag_one_row_uses_previous_close_only():
    df = _random_walk(seed=2)
    feats = pf.compute_physics_features(df, windows=SMALL)
    i = 300
    assert feats["data_through"].iloc[i] == df.index[i - 1]
    expected_speed = (math.log(df["Close"].iloc[i - 1]) - math.log(df["Close"].iloc[i - 6])) / 5
    assert feats["speed_5"].iloc[i] == pytest.approx(expected_speed)


def test_latest_reading_excludes_as_of_day():
    df = _random_walk(seed=3)
    as_of = df.index[500]
    row = pf.latest_reading(df, as_of, windows=SMALL)
    expected = pf.compute_physics_features(df.iloc[:500], lag=0, windows=SMALL).iloc[-1]
    assert row["data_through"] == df.index[499]
    for col in ["speed_5", "ou_stretch", "hurst", "perm_entropy"]:
        assert row[col] == pytest.approx(expected[col], nan_ok=True)
    # Same answer with or without the as_of day present in the data.
    row2 = pf.latest_reading(df.iloc[:500], as_of, windows=SMALL)
    assert row2["speed_5"] == pytest.approx(row["speed_5"])


def test_negative_lag_rejected():
    with pytest.raises(ValueError):
        pf.compute_physics_features(_random_walk(), lag=-1, windows=SMALL)


def test_unsorted_index_rejected():
    df = _random_walk().iloc[::-1]
    with pytest.raises(ValueError):
        pf.compute_physics_features(df, windows=SMALL)


# ---------------------------------------------------------- feature sanity


def test_fourier_finds_known_cycle():
    t = np.arange(256)
    x = 0.05 * np.sin(2 * np.pi * t / 32) + 0.0005 * t
    period, strength = pf.fourier_cycle(x)
    assert period == pytest.approx(32, rel=0.05)
    assert strength > 0.5


def test_wavelet_finds_known_cycle():
    t = np.arange(256)
    x = 0.05 * np.sin(2 * np.pi * t / 20)
    period, strength = pf.wavelet_cycle(x)
    assert 16 <= period <= 25
    assert 0 < strength <= 1


def test_ou_recovers_half_life():
    rng = np.random.default_rng(4)
    theta_true = math.log(2) / 10                   # half-life 10 days
    b = math.exp(-theta_true)
    x = np.zeros(5000)
    for i in range(1, len(x)):
        x[i] = b * x[i - 1] + rng.normal(0, 0.01)
    theta, half_life, stretch = pf.ou_fit(x + 4.6)
    assert half_life == pytest.approx(10, rel=0.25)
    assert np.isfinite(stretch)


def test_ou_random_walk_has_slow_or_no_pullback():
    # A random walk has no true pull-back, so the fitted half-life should be
    # far longer than for the 10-day OU process above.
    x = 4.6 + np.cumsum(np.random.default_rng(9).normal(0, 0.01, 2000))
    theta, half_life, _ = pf.ou_fit(x)
    assert half_life == math.inf or half_life > 100


def test_entropy_low_for_trend_high_for_noise():
    trend = np.arange(100, dtype=float)
    noise = np.random.default_rng(5).normal(size=2000)
    assert pf.permutation_entropy(trend) == pytest.approx(0.0)
    assert pf.permutation_entropy(noise) > 0.95


def test_hurst_near_half_for_white_noise():
    r = np.random.default_rng(6).normal(size=4096)
    assert 0.4 < pf.hurst_rs(r) < 0.65


def test_hurst_higher_for_persistent_series():
    rng = np.random.default_rng(7)
    e = rng.normal(size=4096)
    persistent = np.zeros_like(e)
    for i in range(1, len(e)):
        persistent[i] = 0.6 * persistent[i - 1] + e[i]
    assert pf.hurst_rs(persistent) > pf.hurst_rs(e)


def test_tail_stats_normal_vs_fat():
    rng = np.random.default_rng(8)
    normal = rng.normal(size=20000)
    fat = rng.standard_t(df=3, size=20000)
    _, k_norm, _ = pf.tail_stats(normal)
    _, k_fat, hill_fat = pf.tail_stats(fat)
    assert abs(k_norm) < 0.2
    assert k_fat > 1.0
    assert 2.0 < hill_fat < 4.5                     # t(3) tail index is 3


def test_output_columns_and_version():
    feats = pf.compute_physics_features(_random_walk(), windows=SMALL)
    for col in ["speed_5", "accel_5", "speed_20", "accel_20", "fourier_period",
                "fourier_strength", "wavelet_period", "wavelet_strength", "ou_theta",
                "ou_half_life", "ou_stretch", "perm_entropy", "hurst", "ret_skew",
                "ret_excess_kurtosis", "hill_tail_index", "data_through"]:
        assert col in feats.columns
    assert (feats["features_version"] == pf.FEATURES_VERSION).all()
    assert feats.iloc[-1][["speed_5", "hurst", "perm_entropy"]].notna().all()
