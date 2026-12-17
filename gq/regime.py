from __future__ import annotations

import numpy as np

from .indicators import hurst_exponent

REGIME_LABELS = {
    "alcista": "Alcista",
    "bajista": "Bajista",
    "lateral": "Lateral",
    "volatilidad_extrema": "Volatilidad extrema",
}

FAMILY_BY_REGIME = {
    "alcista": ["momentum_breakout", "pullback_continuation", "trend_following"],
    "bajista": ["trend_following", "momentum_breakout", "volatility_expansion"],
    "lateral": ["mean_reversion", "adaptive_mix"],
    "volatilidad_extrema": [],
}


def analyze_symbol(df, symbol: str, funding: float | None = None, open_interest: float | None = None,
                   spread_bps: float | None = None, prev_regime: str | None = None,
                   source: str = "") -> dict:
    if df is None or len(df) < 60:
        return {
            "symbol": symbol, "regime": "lateral", "trend": "side", "volatility_regime": "normal",
            "close": 0.0, "change_15m": 0.0, "change_24h": 0.0, "volatility": 0.0, "hurst": 0.5,
            "rsi": 50.0, "macd": 0.0, "macd_hist": 0.0, "atr": 0.0, "atr_pct": 0.0, "adx": 0.0,
            "vol_ratio": 0.0, "funding": funding or 0.0, "open_interest": open_interest,
            "spread_bps": spread_bps, "trend_strength": 0.0, "transition": False,
            "previous_regime": prev_regime, "source": source, "error": "histórico insuficiente",
        }
    last = df.iloc[-1]
    close = float(last["close"])
    ret_15m = float(last["ret"]) if not np.isnan(last["ret"]) else 0.0
    ret_24h = float(close / df["close"].iloc[-97] - 1.0) if len(df) > 96 else float("nan")
    vol_real = float(last.get("vol_realized", np.nan))
    vol_series = df["vol_realized"].dropna()
    vol_med = float(vol_series.tail(500).median()) if len(vol_series) >= 20 else vol_real
    vol_ratio_hist = vol_real / vol_med if vol_med and np.isfinite(vol_med) and vol_med > 0 else 1.0

    adx_v = float(last.get("adx", 0.0) or 0.0)
    ema_fast, ema_slow, ema_trend = float(last["ema_fast"]), float(last["ema_slow"]), float(last["ema_trend"])
    slope = 0.0
    if len(df) > 20:
        prev_trend = float(df["ema_trend"].iloc[-21])
        slope = (ema_trend / prev_trend - 1.0) if prev_trend else 0.0
    if ema_fast > ema_slow and close > ema_trend and adx_v >= 16 and slope >= -0.0005:
        trend = "up"
    elif ema_fast < ema_slow and close < ema_trend and adx_v >= 16 and slope <= 0.0005:
        trend = "down"
    else:
        trend = "side"

    if vol_ratio_hist >= 1.75:
        vol_regime = "extreme"
    elif vol_ratio_hist >= 1.25:
        vol_regime = "high"
    elif vol_ratio_hist <= 0.75:
        vol_regime = "low"
    else:
        vol_regime = "normal"

    if vol_regime == "extreme" and adx_v < 32:
        regime = "volatilidad_extrema"
    elif trend == "up":
        regime = "alcista"
    elif trend == "down":
        regime = "bajista"
    else:
        regime = "lateral"
    if vol_regime == "extreme":
        regime = "volatilidad_extrema"

    hurst = hurst_exponent(df["close"].tail(512))
    rsi_v = float(last.get("rsi", 50.0) or 50.0)
    macd_hist = float(last.get("macd_hist", 0.0) or 0.0)
    atr_v = float(last.get("atr", 0.0) or 0.0)
    atr_pct = atr_v / close if close else 0.0
    vol_ratio = float(last.get("vol_ratio", 0.0) or 0.0)
    if np.isnan(vol_ratio):
        vol_ratio = 0.0
    trend_strength = float(adx_v / 100.0)

    return {
        "symbol": symbol,
        "regime": regime,
        "trend": trend,
        "volatility_regime": vol_regime,
        "close": round(close, 8),
        "change_15m": round(ret_15m, 6),
        "change_24h": round(ret_24h, 6) if np.isfinite(ret_24h) else 0.0,
        "volatility": round(vol_real, 6) if np.isfinite(vol_real) else 0.0,
        "volatility_ratio": round(vol_ratio_hist, 4),
        "hurst": round(hurst, 4),
        "rsi": round(rsi_v, 2),
        "macd": round(float(last.get("macd", 0.0) or 0.0), 6),
        "macd_hist": round(macd_hist, 6),
        "atr": round(atr_v, 8),
        "atr_pct": round(atr_pct, 6),
        "adx": round(adx_v, 2),
        "vol_ratio": round(vol_ratio, 3),
        "funding": round(float(funding or 0.0), 8),
        "open_interest": open_interest,
        "spread_bps": spread_bps,
        "trend_strength": round(trend_strength, 4),
        "transition": bool(prev_regime and prev_regime != regime),
        "previous_regime": prev_regime,
        "source": source,
        "families": FAMILY_BY_REGIME.get(regime, []),
        "no_trade": regime == "volatilidad_extrema",
    }


def overall_regime(intel_by_symbol: dict[str, dict]) -> str:
    if not intel_by_symbol:
        return "lateral"
    counts: dict[str, float] = {}
    for sym, item in intel_by_symbol.items():
        weight = 2.0 if sym.startswith("BTC") else 1.0
        counts[item.get("regime", "lateral")] = counts.get(item.get("regime", "lateral"), 0.0) + weight
    if intel_by_symbol and sum(1 for x in intel_by_symbol.values() if x.get("regime") == "volatilidad_extrema") >= max(2, len(intel_by_symbol) // 2):
        return "volatilidad_extrema"
    return max(counts.items(), key=lambda kv: kv[1])[0]
