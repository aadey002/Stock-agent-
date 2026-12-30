"""
Physics features for the SPY study (Stock Agent 4 accuracy plan, section 5c).

Every reading for a date D uses only data known BEFORE D. With the default
lag=1, the row for D is computed from closes up to and including the close
of the trading day before D. A call logged before the open on D can use it
safely.

These readings are logged next to the ledger. They are NOT wired into the
vote yet. They get weight only if the scoreboard later shows they help.

Features (each computed over a trailing window of past closes):
  speed_N, accel_N     - rate of change of log price and its change
  fourier_period, fourier_strength
                       - strongest cycle in the detrended window and its
                         share of total spectral power (0..1)
  wavelet_period, wavelet_strength
                       - strongest Morlet wavelet cycle at the newest point
                         of the window and its share of power (0..1)
  ou_theta, ou_half_life, ou_stretch
                       - Ornstein-Uhlenbeck fit on log price: pull-back
                         speed per day, half-life in days, and how many
                         standard deviations price sits from its OU mean
  perm_entropy         - normalized permutation entropy of returns (0..1);
                         low = orderly, high = choppy
  hurst                - rescaled-range Hurst exponent of returns;
                         >0.5 trend mode, <0.5 bounce-back mode
  ret_skew, ret_excess_kurtosis, hill_tail_index
                       - fat-tail statistics of daily log returns

Only numpy and pandas are needed. No wavelet library is used: a small
Morlet transform is written out below so there is no extra dependency.
"""

from __future__ import annotations

import math
from itertools import permutations
from typing import Callable, Dict, Iterable, Optional

import numpy as np
import pandas as pd

FEATURES_VERSION = "physics-1.0.0"

DEFAULT_WINDOWS = {
    "speed": (5, 20),       # speed/acceleration lookbacks in trading days
    "cycle": 256,           # Fourier and wavelet window
    "ou": 60,               # mean-reversion fit window
    "entropy": 60,          # permutation entropy window
    "hurst": 256,           # Hurst window
    "tails": 252,           # fat-tail stats window
}

# ---------------------------------------------------------------------------
# Single-window calculations. Each takes a 1-D numpy array of PAST values only.
# ---------------------------------------------------------------------------


def fourier_cycle(log_prices: np.ndarray, min_period: float = 5.0,
                  max_period: Optional[float] = None) -> tuple[float, float]:
    """Strongest cycle period (days) and its share of spectral power."""
    x = np.asarray(log_prices, dtype=float)
    n = len(x)
    if n < 16 or not np.all(np.isfinite(x)):
        return (np.nan, np.nan)
    t = np.arange(n)
    slope, intercept = np.polyfit(t, x, 1)        # remove linear trend
    resid = x - (slope * t + intercept)
    resid = resid * np.hanning(n)                  # reduce edge leakage
    power = np.abs(np.fft.rfft(resid)) ** 2
    freqs = np.fft.rfftfreq(n, d=1.0)
    max_period = max_period or n / 2.0
    with np.errstate(divide="ignore"):
        periods = np.where(freqs > 0, 1.0 / freqs, np.inf)
    band = (periods >= min_period) & (periods <= max_period)
    if not band.any():
        return (np.nan, np.nan)
    total = power[freqs > 0].sum()
    if total <= 0:
        return (np.nan, np.nan)
    idx = np.argmax(np.where(band, power, -1.0))
    return (float(periods[idx]), float(power[idx] / total))


def _morlet_power_at_end(x: np.ndarray, period: float, w0: float = 6.0) -> float:
    """Morlet wavelet power at the LAST sample of x for one period.

    Only samples at or before the last point are used (a one-sided window
    ending at the newest point), so nothing from the future enters.
    """
    # Scale for a Morlet wavelet with centre frequency w0 (Torrence & Compo).
    scale = period * (w0 + math.sqrt(2.0 + w0 ** 2)) / (4.0 * math.pi)
    half = int(min(len(x) - 1, math.ceil(3.0 * scale)))
    if half < 2:
        return np.nan
    tau = np.arange(-half, 1, dtype=float)          # past offsets only
    eta = tau / scale
    wavelet = (math.pi ** -0.25) * np.exp(1j * w0 * eta) * np.exp(-0.5 * eta ** 2)
    seg = x[-(half + 1):]
    coef = np.sum(seg * np.conj(wavelet)) / math.sqrt(scale)
    return float(np.abs(coef) ** 2)


def wavelet_cycle(log_prices: np.ndarray, periods: Optional[Iterable[float]] = None
                  ) -> tuple[float, float]:
    """Strongest wavelet cycle at the newest point and its share of power."""
    x = np.asarray(log_prices, dtype=float)
    n = len(x)
    if n < 32 or not np.all(np.isfinite(x)):
        return (np.nan, np.nan)
    t = np.arange(n)
    slope, intercept = np.polyfit(t, x, 1)
    resid = x - (slope * t + intercept)
    if periods is None:
        periods = np.unique(np.round(np.geomspace(5, max(6, n / 4), 24)))
    periods = [p for p in periods if 3.0 * p <= n]
    if not periods:
        return (np.nan, np.nan)
    powers = np.array([_morlet_power_at_end(resid, p) for p in periods])
    if not np.isfinite(powers).any() or np.nansum(powers) <= 0:
        return (np.nan, np.nan)
    idx = int(np.nanargmax(powers))
    return (float(periods[idx]), float(powers[idx] / np.nansum(powers)))


def ou_fit(log_prices: np.ndarray) -> tuple[float, float, float]:
    """Fit dx = theta*(mu - x)dt + noise by AR(1) regression.

    Returns (theta per day, half-life in days, stretch in std units).
    theta <= 0 means no pull-back: half-life is inf and stretch is nan.
    """
    x = np.asarray(log_prices, dtype=float)
    if len(x) < 10 or not np.all(np.isfinite(x)):
        return (np.nan, np.nan, np.nan)
    x_prev, x_next = x[:-1], x[1:]
    b, a = np.polyfit(x_prev, x_next, 1)          # x_next = a + b * x_prev
    if not (0.0 < b < 1.0):
        return (0.0 if b >= 1.0 else np.nan, np.inf, np.nan)
    theta = -math.log(b)
    mu = a / (1.0 - b)
    resid = x_next - (a + b * x_prev)
    sigma_eps = float(np.std(resid, ddof=2))
    # Stationary std of an AR(1): sigma_eps / sqrt(1 - b^2)
    stat_sd = sigma_eps / math.sqrt(1.0 - b * b)
    stretch = (x[-1] - mu) / stat_sd if stat_sd > 0 else np.nan
    return (float(theta), float(math.log(2.0) / theta), float(stretch))


def permutation_entropy(values: np.ndarray, order: int = 3, delay: int = 1) -> float:
    """Normalized permutation entropy (Bandt and Pompe), 0..1."""
    x = np.asarray(values, dtype=float)
    n = len(x) - (order - 1) * delay
    if n < order * 4 or not np.all(np.isfinite(x)):
        return np.nan
    patterns = {p: i for i, p in enumerate(permutations(range(order)))}
    counts = np.zeros(len(patterns))
    for i in range(n):
        window = x[i:i + order * delay:delay]
        counts[patterns[tuple(np.argsort(window, kind="stable"))]] += 1
    p = counts[counts > 0] / counts.sum()
    return float(-(p * np.log(p)).sum() / math.log(math.factorial(order)))


def hurst_rs(returns: np.ndarray, min_chunk: int = 8) -> float:
    """Hurst exponent by rescaled range (R/S) on a return series."""
    r = np.asarray(returns, dtype=float)
    n = len(r)
    if n < min_chunk * 4 or not np.all(np.isfinite(r)):
        return np.nan
    sizes = np.unique(np.floor(np.geomspace(min_chunk, n // 2, 8)).astype(int))
    log_n, log_rs = [], []
    for size in sizes:
        chunks = n // size
        rs_vals = []
        for c in range(chunks):
            seg = r[c * size:(c + 1) * size]
            dev = np.cumsum(seg - seg.mean())
            s = seg.std(ddof=0)
            if s > 0:
                rs_vals.append((dev.max() - dev.min()) / s)
        if rs_vals:
            log_n.append(math.log(size))
            log_rs.append(math.log(np.mean(rs_vals)))
    if len(log_n) < 3:
        return np.nan
    slope, _ = np.polyfit(log_n, log_rs, 1)
    return float(slope)


def tail_stats(returns: np.ndarray, tail_frac: float = 0.05) -> tuple[float, float, float]:
    """(skew, excess kurtosis, Hill tail index on absolute returns)."""
    r = np.asarray(returns, dtype=float)
    r = r[np.isfinite(r)]
    if len(r) < 30:
        return (np.nan, np.nan, np.nan)
    m, s = r.mean(), r.std(ddof=0)
    if s <= 0:
        return (np.nan, np.nan, np.nan)
    z = (r - m) / s
    skew = float(np.mean(z ** 3))
    exkurt = float(np.mean(z ** 4) - 3.0)
    a = np.sort(np.abs(r))[::-1]
    k = max(5, int(len(a) * tail_frac))
    if k >= len(a) or a[k] <= 0:
        return (skew, exkurt, np.nan)
    hill = 1.0 / np.mean(np.log(a[:k] / a[k]))
    return (skew, exkurt, float(hill))


# ---------------------------------------------------------------------------
# Building the full table with no look-ahead
# ---------------------------------------------------------------------------


def _trailing(values: np.ndarray, window: int, fn: Callable, n_out: int):
    """Apply fn to values[i-window+1 : i+1] for each i. Row i sees only <= i."""
    out = np.full((len(values), n_out), np.nan)
    for i in range(window - 1, len(values)):
        res = fn(values[i - window + 1:i + 1])
        out[i] = res if n_out > 1 else [res]
    return out


def compute_physics_features(prices: pd.DataFrame | pd.Series, lag: int = 1,
                             windows: Optional[Dict] = None,
                             price_col: str = "Close") -> pd.DataFrame:
    """Return one row of physics readings per date.

    prices: a Series of closes, or a DataFrame with `price_col`, indexed by
            date in ascending order.
    lag:    1 (default) means the row for date D uses closes through the
            trading day before D. lag=0 means through the close of D itself;
            only use 0 for analysis done after that close.
    """
    if lag < 0:
        raise ValueError("lag must be >= 0; negative lag would look ahead")
    w = dict(DEFAULT_WINDOWS)
    if windows:
        w.update(windows)

    close = prices[price_col] if isinstance(prices, pd.DataFrame) else prices
    close = close.astype(float)
    if not close.index.is_monotonic_increasing:
        raise ValueError("prices must be sorted by date, oldest first")
    if (close <= 0).any():
        raise ValueError("prices must be positive")

    logp = np.log(close.to_numpy())
    rets = np.diff(logp, prepend=np.nan)            # rets[i] = logp[i]-logp[i-1]

    cols: Dict[str, np.ndarray] = {}

    for n in w["speed"]:
        speed = np.full(len(logp), np.nan)
        speed[n:] = (logp[n:] - logp[:-n]) / n       # avg log change per day
        accel = np.full(len(logp), np.nan)
        accel[n:] = speed[n:] - speed[:-n]           # change in speed over n days
        cols[f"speed_{n}"] = speed
        cols[f"accel_{n}"] = accel

    f = _trailing(logp, w["cycle"], fourier_cycle, 2)
    cols["fourier_period"], cols["fourier_strength"] = f[:, 0], f[:, 1]

    wv = _trailing(logp, w["cycle"], wavelet_cycle, 2)
    cols["wavelet_period"], cols["wavelet_strength"] = wv[:, 0], wv[:, 1]

    ou = _trailing(logp, w["ou"], ou_fit, 3)
    cols["ou_theta"], cols["ou_half_life"], cols["ou_stretch"] = ou[:, 0], ou[:, 1], ou[:, 2]

    # Return windows skip the leading NaN by starting one step later.
    cols["perm_entropy"] = _trailing(rets, w["entropy"], permutation_entropy, 1)[:, 0]
    cols["hurst"] = _trailing(rets, w["hurst"], hurst_rs, 1)[:, 0]

    t = _trailing(rets, w["tails"], tail_stats, 3)
    cols["ret_skew"], cols["ret_excess_kurtosis"], cols["hill_tail_index"] = t[:, 0], t[:, 1], t[:, 2]

    out = pd.DataFrame(cols, index=close.index)
    # Values computed at close i are shifted so the row for date D only
    # holds what was known at the close `lag` trading days earlier.
    out = out.shift(lag)
    out.insert(0, "data_through", pd.Series(close.index, index=close.index).shift(lag))
    out["features_version"] = FEATURES_VERSION
    out["lag"] = lag
    return out


def latest_reading(prices: pd.DataFrame | pd.Series, as_of: pd.Timestamp,
                   **kwargs) -> pd.Series:
    """Reading for a call made before the open on `as_of`.

    Uses only rows strictly before `as_of`, whether or not `as_of` is in
    the price index (it usually is not yet, since the market has not opened).
    """
    as_of = pd.Timestamp(as_of)
    tz = getattr(prices.index, "tz", None)
    if tz is not None and as_of.tzinfo is None:
        as_of = as_of.tz_localize(tz)
    past = prices[prices.index < as_of]
    if len(past) == 0:
        raise ValueError("no price data before as_of")
    feats = compute_physics_features(past, lag=0, **kwargs)
    row = feats.iloc[-1].copy()
    row.name = as_of
    return row
