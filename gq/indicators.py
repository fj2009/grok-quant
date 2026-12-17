from __future__ import annotations

import numpy as np
import pandas as pd

BARS_PER_YEAR_15M = 365 * 24 * 4


def ema(series: pd.Series, period: int) -> pd.Series:
    return series.ewm(span=max(1, int(period)), adjust=False, min_periods=max(1, int(period))).mean()


def rsi(close: pd.Series, period: int = 14) -> pd.Series:
    delta = close.diff()
    gain = delta.clip(lower=0.0)
    loss = (-delta).clip(lower=0.0)
    avg_gain = gain.ewm(alpha=1 / max(1, period), adjust=False, min_periods=period).mean()
    avg_loss = loss.ewm(alpha=1 / max(1, period), adjust=False, min_periods=period).mean()
    rs = avg_gain / avg_loss.replace(0.0, np.nan)
    out = 100.0 - 100.0 / (1.0 + rs)
    return out.fillna(50.0)


def macd(close: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9) -> pd.DataFrame:
    line = ema(close, fast) - ema(close, slow)
    sig = ema(line, signal)
    return pd.DataFrame({"macd": line, "macd_signal": sig, "macd_hist": line - sig})


def true_range(df: pd.DataFrame) -> pd.Series:
    prev_close = df["close"].shift(1)
    tr = pd.concat(
        [df["high"] - df["low"], (df["high"] - prev_close).abs(), (df["low"] - prev_close).abs()],
        axis=1,
    ).max(axis=1)
    return tr


def atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    tr = true_range(df)
    return tr.ewm(alpha=1 / max(1, period), adjust=False, min_periods=period).mean()


def adx(df: pd.DataFrame, period: int = 14) -> pd.DataFrame:
    up_move = df["high"].diff()
    down_move = -df["low"].diff()
    plus_dm = pd.Series(np.where((up_move > down_move) & (up_move > 0), up_move, 0.0), index=df.index)
    minus_dm = pd.Series(np.where((down_move > up_move) & (down_move > 0), down_move, 0.0), index=df.index)
    tr = true_range(df)
    alpha = 1 / max(1, period)
    atr_s = tr.ewm(alpha=alpha, adjust=False, min_periods=period).mean().replace(0.0, np.nan)
    plus_di = 100.0 * plus_dm.ewm(alpha=alpha, adjust=False, min_periods=period).mean() / atr_s
    minus_di = 100.0 * minus_dm.ewm(alpha=alpha, adjust=False, min_periods=period).mean() / atr_s
    dx = 100.0 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0.0, np.nan)
    adx_s = dx.ewm(alpha=alpha, adjust=False, min_periods=period).mean()
    return pd.DataFrame({"adx": adx_s.fillna(0.0), "plus_di": plus_di.fillna(0.0), "minus_di": minus_di.fillna(0.0)})


def bollinger(close: pd.Series, period: int = 20, mult: float = 2.0) -> pd.DataFrame:
    mid = close.rolling(period, min_periods=period).mean()
    sd = close.rolling(period, min_periods=period).std(ddof=0)
    return pd.DataFrame({"bb_mid": mid, "bb_up": mid + mult * sd, "bb_low": mid - mult * sd})


def volume_ratio(volume: pd.Series, window: int = 2) -> pd.Series:
    ref = volume.shift(1).rolling(max(1, int(window)), min_periods=max(1, int(window))).mean()
    return volume / ref.replace(0.0, np.nan)


def hurst_exponent(close: pd.Series, min_window: int = 8, max_window: int = 128) -> float:
    values = np.asarray(close, dtype=float)
    values = values[~np.isnan(values)]
    n = len(values)
    if n < 64:
        return 0.5
    lags = []
    rs_values = []
    lag = min_window
    max_window = min(max_window, n // 2)
    while lag <= max_window:
        chunks = n // lag
        if chunks < 2:
            break
        rs_chunk = []
        for i in range(chunks):
            chunk = values[i * lag:(i + 1) * lag]
            mean = chunk.mean()
            dev = chunk - mean
            cum = np.cumsum(dev)
            r = cum.max() - cum.min()
            s = chunk.std(ddof=0)
            if s > 0 and r > 0:
                rs_chunk.append(r / s)
        if len(rs_chunk) >= 2:
            lags.append(np.log(lag))
            rs_values.append(np.log(np.mean(rs_chunk)))
        lag *= 2
    if len(lags) < 3:
        return 0.5
    slope = np.polyfit(lags, rs_values, 1)[0]
    return float(np.clip(slope, 0.0, 1.0))


def realized_volatility(close: pd.Series, bars_per_year: int = BARS_PER_YEAR_15M, window: int = 96) -> pd.Series:
    log_ret = np.log(close / close.shift(1))
    return log_ret.rolling(window, min_periods=max(10, window // 4)).std(ddof=0) * np.sqrt(bars_per_year)


def drawdown_series(equity: pd.Series) -> pd.Series:
    peak = equity.cummax()
    return equity / peak.replace(0.0, np.nan) - 1.0


def max_drawdown(equity: pd.Series | np.ndarray) -> float:
    s = pd.Series(equity, dtype=float)
    if s.empty:
        return 0.0
    peak = s.cummax()
    dd = s / peak.replace(0.0, np.nan) - 1.0
    return float(dd.min() if dd.notna().any() else 0.0)


def enrich(df: pd.DataFrame, fast: int = 9, slow: int = 20, trend: int = 50, rsi_len: int = 14,
           atr_len: int = 14, adx_len: int = 14) -> pd.DataFrame:
    out = df.copy()
    close = out["close"]
    out["ret"] = close.pct_change()
    out["ema_fast"] = ema(close, fast)
    out["ema_slow"] = ema(close, slow)
    out["ema_trend"] = ema(close, trend)
    out["rsi"] = rsi(close, rsi_len)
    out = out.join(macd(close))
    out["atr"] = atr(out, atr_len)
    out["atr_pct"] = out["atr"] / close
    out = out.join(adx(out, adx_len))
    out = out.join(bollinger(close))
    out["vol_ratio"] = volume_ratio(out["volume"], 2)
    out["vol_ratio_20"] = volume_ratio(out["volume"], 20)
    out["vol_realized"] = realized_volatility(close)
    out["atr_ma"] = out["atr"].rolling(50, min_periods=20).mean()
    return out


def correlation_matrix(closes: dict[str, pd.Series], lookback: int = 500) -> dict[str, dict[str, float]]:
    frame = pd.DataFrame({k: v.pct_change() for k, v in closes.items()}).dropna(how="all").tail(lookback)
    corr = frame.corr(min_periods=20).fillna(0.0)
    return {a: {b: round(float(corr.loc[a, b]), 4) for b in corr.columns} for a in corr.index}
