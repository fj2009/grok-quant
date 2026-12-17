from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .indicators import enrich, volume_ratio
from .util import stable_id

FAMILY_LABELS = {
    "momentum_breakout": "Momentum / ruptura",
    "trend_following": "Seguimiento de tendencia",
    "mean_reversion": "Reversión a la media",
    "pullback_continuation": "Pullback y continuación",
    "volatility_expansion": "Expansión de volatilidad",
    "adaptive_mix": "Estrategia adaptativa",
}

BASE_PARAMS = {
    "family": "momentum_breakout",
    "timeframe": "15m",
    "lookback": 4,
    "vol_mult": 2.0,
    "vol_window": 2,
    "btc_confirm": True,
    "btc_tolerance": 0.0008,
    "use_ema": True,
    "ema_fast": 9,
    "ema_slow": 20,
    "ema_trend": 50,
    "use_rsi": True,
    "rsi_len": 14,
    "rsi_long_min": 50.0,
    "rsi_long_max": 82.0,
    "rsi_short_min": 18.0,
    "rsi_short_max": 50.0,
    "rsi_oversold": 30.0,
    "rsi_overbought": 70.0,
    "use_macd": False,
    "atr_len": 14,
    "atr_mult": 1.0,
    "adx_len": 14,
    "adx_min": 0.0,
    "adx_max": 100.0,
    "stop_mode": "pct",
    "stop_pct": 0.015,
    "atr_stop_mult": 2.0,
    "tp_mode": "rr",
    "rr": 2.0,
    "tp_pct": 0.03,
    "breakeven_trigger": 0.0075,
    "trailing": "none",
    "trail_atr": 2.0,
    "trail_pct": 0.012,
    "max_bars": 96,
    "min_atr_pct": 0.0,
    "max_atr_pct": 1.0,
    "regime_filter": [],
}


def make_params(**overrides) -> dict:
    params = dict(BASE_PARAMS)
    params.update(overrides)
    return params


DEFAULT_REFERENCE = make_params(
    name="Referencia · ruptura 15m",
    family="momentum_breakout",
    lookback=1,
    vol_mult=2.5,
    vol_window=2,
    btc_confirm=True,
    use_ema=True,
    use_rsi=True,
    rsi_long_min=50.0,
    rsi_long_max=82.0,
    rsi_short_min=18.0,
    rsi_short_max=50.0,
    use_macd=True,
    atr_mult=1.0,
    adx_min=12.0,
    stop_mode="pct",
    stop_pct=0.015,
    tp_mode="rr",
    rr=2.0,
    breakeven_trigger=0.0075,
    trailing="atr",
    trail_atr=2.0,
    max_bars=96,
)


def default_variants() -> list[dict]:
    variants: list[dict] = []

    def add(name, **overrides):
        p = make_params(name=name, **overrides)
        variants.append(p)

    add("Referencia · ruptura 15m", **{k: v for k, v in DEFAULT_REFERENCE.items() if k not in ("family", "name")})
    add("Breakout · rango 4 velas", family="momentum_breakout", lookback=4, vol_mult=2.0, rsi_long_min=52,
        use_macd=False, atr_mult=1.0, adx_min=15, stop_pct=0.015, rr=2.0, breakeven_trigger=0.0075,
        trailing="atr", trail_atr=2.0)
    add("Breakout · rango 8 velas", family="momentum_breakout", lookback=8, vol_mult=1.8, rsi_long_min=52,
        rsi_short_max=48, use_macd=False, atr_mult=1.1, adx_min=15, stop_mode="atr", atr_stop_mult=2.0,
        rr=2.0, breakeven_trigger=0.0, trailing="atr", trail_atr=2.5)
    add("Breakout · rango 20 velas", family="momentum_breakout", lookback=20, vol_mult=1.6, rsi_long_min=55,
        rsi_short_max=45, use_macd=False, atr_mult=1.0, adx_min=18, stop_mode="atr", atr_stop_mult=2.5,
        rr=2.5, breakeven_trigger=0.0, trailing="atr", trail_atr=3.0, max_bars=120)
    add("Breakout · volumen extremo", family="momentum_breakout", lookback=6, vol_mult=3.0, rsi_long_min=50,
        rsi_short_max=50, use_macd=False, atr_mult=1.0, adx_min=15, stop_pct=0.018, rr=2.0,
        breakeven_trigger=0.0075, trailing="none")

    add("Tendencia · EMA con ADX", family="trend_following", vol_mult=1.2, adx_min=22, rsi_long_min=45,
        rsi_long_max=85, rsi_short_min=15, rsi_short_max=55, stop_mode="atr", atr_stop_mult=2.5, rr=2.5,
        breakeven_trigger=0.0, trailing="atr", trail_atr=2.5, max_bars=120)
    add("Tendencia · EMA flexible", family="trend_following", vol_mult=1.0, adx_min=18, adx_max=60,
        rsi_long_min=45, rsi_short_max=55, stop_pct=0.018, rr=2.0, breakeven_trigger=0.0075,
        trailing="atr", trail_atr=2.5, max_bars=96)
    add("Tendencia · Donchian 20", family="trend_following", lookback=20, vol_mult=1.5, adx_min=20,
        rsi_long_min=50, rsi_short_max=50, stop_mode="atr", atr_stop_mult=2.5, rr=2.5,
        breakeven_trigger=0.0, trailing="atr", trail_atr=3.0, max_bars=120)
    add("Tendencia · EMA rápida", family="trend_following", vol_mult=1.3, adx_min=25, rsi_long_min=55,
        rsi_long_max=85, rsi_short_min=15, rsi_short_max=45, stop_pct=0.015, rr=3.0,
        breakeven_trigger=0.0, trailing="pct", trail_pct=0.015, max_bars=120)

    add("Reversión · RSI clásica", family="mean_reversion", use_ema=False, use_rsi=True, vol_mult=0.0,
        rsi_oversold=30, rsi_overbought=70, adx_min=0, adx_max=25, stop_pct=0.02, tp_mode="rr", rr=1.2,
        breakeven_trigger=0.0, trailing="none", max_bars=32, atr_mult=0.0, btc_confirm=False)
    add("Reversión · RSI extrema", family="mean_reversion", use_ema=False, use_rsi=True, vol_mult=0.0,
        rsi_oversold=25, rsi_overbought=75, adx_max=22, stop_mode="atr", atr_stop_mult=2.5, rr=1.5,
        breakeven_trigger=0.0, trailing="none", max_bars=48, atr_mult=0.0, btc_confirm=False)
    add("Reversión · Bandas de Bollinger", family="mean_reversion", use_ema=False, use_rsi=True, vol_mult=0.0,
        rsi_oversold=32, rsi_overbought=68, adx_max=20, stop_mode="atr", atr_stop_mult=2.0, rr=1.3,
        breakeven_trigger=0.0, trailing="none", max_bars=32, atr_mult=0.0, btc_confirm=False)
    add("Reversión · Bandas estrechas", family="mean_reversion", use_ema=False, use_rsi=True, vol_mult=0.0,
        rsi_oversold=22, rsi_overbought=78, adx_max=28, stop_pct=0.018, rr=1.0, breakeven_trigger=0.0,
        trailing="none", max_bars=24, atr_mult=0.0, btc_confirm=False)

    add("Pullback · EMA 20 con volumen", family="pullback_continuation", vol_mult=1.2, rsi_long_min=45,
        rsi_long_max=80, rsi_short_min=20, rsi_short_max=55, stop_mode="atr", atr_stop_mult=2.0, rr=2.0,
        breakeven_trigger=0.0075, trailing="atr", trail_atr=2.5, max_bars=64)
    add("Pullback · volumen alto", family="pullback_continuation", vol_mult=1.8, rsi_long_min=45,
        rsi_long_max=80, rsi_short_min=20, rsi_short_max=55, stop_pct=0.015, rr=2.0,
        breakeven_trigger=0.0075, trailing="none", max_bars=64)
    add("Pullback · tendencia fuerte", family="pullback_continuation", vol_mult=1.0, adx_min=18,
        rsi_long_min=45, rsi_long_max=80, rsi_short_min=20, rsi_short_max=55, stop_mode="atr",
        atr_stop_mult=2.5, rr=2.5, breakeven_trigger=0.0, trailing="atr", trail_atr=3.0, max_bars=96)
    add("Pullback · rápida", family="pullback_continuation", vol_mult=1.5, rsi_long_min=48,
        rsi_long_max=78, rsi_short_min=22, rsi_short_max=52, stop_pct=0.012, rr=1.8,
        breakeven_trigger=0.006, trailing="atr", trail_atr=2.0, max_bars=48)

    add("Expansión · ATR y ruptura", family="volatility_expansion", lookback=4, vol_mult=2.0, atr_mult=1.4,
        adx_min=15, use_ema=True, rsi_long_min=48, rsi_long_max=85, rsi_short_min=15, rsi_short_max=52,
        stop_mode="atr", atr_stop_mult=2.0, rr=2.0, breakeven_trigger=0.0, trailing="atr", trail_atr=2.5,
        max_bars=64)
    add("Expansión · ATR suave", family="volatility_expansion", lookback=8, vol_mult=1.6, atr_mult=1.25,
        adx_min=12, rsi_long_min=48, rsi_long_max=85, rsi_short_min=15, rsi_short_max=52, stop_pct=0.018,
        rr=2.0, breakeven_trigger=0.0, trailing="atr", trail_atr=2.5, max_bars=96)
    add("Expansión · alta energía", family="volatility_expansion", lookback=3, vol_mult=2.5, atr_mult=1.6,
        adx_min=18, rsi_long_min=50, rsi_long_max=85, rsi_short_min=15, rsi_short_max=50, stop_pct=0.015,
        rr=2.0, breakeven_trigger=0.0075, trailing="atr", trail_atr=1.8, max_bars=64)
    add("Expansión · porcentual", family="volatility_expansion", lookback=6, vol_mult=2.2, atr_mult=1.3,
        adx_min=15, rsi_long_min=50, rsi_long_max=85, rsi_short_min=15, rsi_short_max=50, stop_pct=0.02,
        rr=1.8, breakeven_trigger=0.0, trailing="none", max_bars=72)

    add("Adaptativa · equilibrada", family="adaptive_mix", lookback=6, vol_mult=1.8, adx_min=20,
        rsi_long_min=50, rsi_long_max=85, rsi_short_min=15, rsi_short_max=50, rsi_oversold=32,
        rsi_overbought=68, stop_mode="atr", atr_stop_mult=2.0, rr=2.0, breakeven_trigger=0.0075,
        trailing="atr", trail_atr=2.5, max_bars=64)
    add("Adaptativa · definida", family="adaptive_mix", lookback=10, vol_mult=2.0, adx_min=22,
        rsi_long_min=50, rsi_long_max=85, rsi_short_min=15, rsi_short_max=50, rsi_oversold=30,
        rsi_overbought=70, stop_pct=0.018, rr=2.0, breakeven_trigger=0.0075, trailing="atr",
        trail_atr=2.5, max_bars=72)
    add("Adaptativa · rápida", family="adaptive_mix", lookback=4, vol_mult=2.2, adx_min=18,
        rsi_long_min=50, rsi_long_max=85, rsi_short_min=15, rsi_short_max=50, rsi_oversold=35,
        rsi_overbought=65, stop_pct=0.015, rr=2.0, breakeven_trigger=0.0075, trailing="pct",
        trail_pct=0.012, max_bars=48)
    add("Adaptativa · amplia", family="adaptive_mix", lookback=16, vol_mult=1.6, adx_min=24,
        rsi_long_min=50, rsi_long_max=85, rsi_short_min=15, rsi_short_max=50, rsi_oversold=28,
        rsi_overbought=72, stop_mode="atr", atr_stop_mult=2.5, rr=2.5, breakeven_trigger=0.0,
        trailing="atr", trail_atr=3.0, max_bars=96)

    return variants


@dataclass
class StrategySpec:
    id: str
    name: str
    family: str
    params: dict = field(default_factory=dict)

    @classmethod
    def from_params(cls, params: dict) -> "StrategySpec":
        p = make_params(**{k: v for k, v in params.items() if k != "name"})
        name = str(params.get("name") or f"{FAMILY_LABELS.get(p['family'], p['family'])}")
        sid = stable_id("gq", p["family"], {k: p[k] for k in sorted(p) if k != "name"})
        return cls(id=f"gq-{sid}", name=name, family=p["family"], params=p)

    def to_dict(self) -> dict:
        return {"id": self.id, "name": self.name, "family": self.family, "params": self.params,
                "family_label": FAMILY_LABELS.get(self.family, self.family)}


def _ensure_enriched(df: pd.DataFrame, params: dict) -> pd.DataFrame:
    key = (int(params.get("ema_fast", 9)), int(params.get("ema_slow", 20)), int(params.get("ema_trend", 50)),
           int(params.get("rsi_len", 14)), int(params.get("atr_len", 14)), int(params.get("adx_len", 14)))
    attrs = df.attrs.get("gq_enriched")
    if attrs == key and "ema_fast" in df.columns:
        return df
    out = enrich(df, *key[:3], rsi_len=key[3], atr_len=key[4], adx_len=key[5])
    out.attrs["gq_enriched"] = key
    return out


def regime_series(df: pd.DataFrame) -> pd.Series:
    up = (df["ema_fast"] > df["ema_slow"]) & (df["close"] > df["ema_trend"]) & (df["adx"] >= 16)
    down = (df["ema_fast"] < df["ema_slow"]) & (df["close"] < df["ema_trend"]) & (df["adx"] >= 16)
    med = df["atr_pct"].rolling(500, min_periods=100).median()
    extreme = df["atr_pct"] > 2.2 * med
    out = pd.Series("lateral", index=df.index, dtype=object)
    out[up] = "alcista"
    out[down] = "bajista"
    out[extreme] = "volatilidad_extrema"
    return out


def compute_signals(df: pd.DataFrame, params: dict, btc_df: pd.DataFrame | None = None) -> pd.DataFrame:
    p = make_params(**params)
    out = _ensure_enriched(df, p).copy()
    close = out["close"]
    n = len(out)
    lookback = max(1, int(p["lookback"]))
    hi_prev = out["high"].shift(1).rolling(lookback, min_periods=lookback).max()
    lo_prev = out["low"].shift(1).rolling(lookback, min_periods=lookback).min()
    vol_win = max(1, int(p["vol_window"]))
    v_ratio = volume_ratio(out["volume"], vol_win) if vol_win != 2 else out["vol_ratio"]
    v_ratio = v_ratio.fillna(0.0)
    out["signal_vol_ratio"] = v_ratio

    btc_ret = pd.Series(0.0, index=out.index)
    if btc_df is not None and len(btc_df) > 2:
        btc_ret = btc_df["close"].pct_change().reindex(out.index).ffill().fillna(0.0)
    out["btc_ret"] = btc_ret
    tol = abs(float(p["btc_tolerance"]))
    if p["btc_confirm"]:
        c_btc_long = btc_ret >= -tol
        c_btc_short = btc_ret <= tol
    else:
        c_btc_long = pd.Series(True, index=out.index)
        c_btc_short = pd.Series(True, index=out.index)

    trend_up = (out["ema_fast"] > out["ema_slow"]) & (close > out["ema_trend"])
    trend_down = (out["ema_fast"] < out["ema_slow"]) & (close < out["ema_trend"])
    c_trend_long = trend_up if p["use_ema"] else pd.Series(True, index=out.index)
    c_trend_short = trend_down if p["use_ema"] else pd.Series(True, index=out.index)

    rsi_v = out["rsi"]
    if p["use_rsi"]:
        c_rsi_long = (rsi_v >= float(p["rsi_long_min"])) & (rsi_v <= float(p["rsi_long_max"]))
        c_rsi_short = (rsi_v >= float(p["rsi_short_min"])) & (rsi_v <= float(p["rsi_short_max"]))
    else:
        c_rsi_long = pd.Series(True, index=out.index)
        c_rsi_short = pd.Series(True, index=out.index)

    if p["use_macd"]:
        c_macd_long = out["macd_hist"] > 0
        c_macd_short = out["macd_hist"] < 0
    else:
        c_macd_long = pd.Series(True, index=out.index)
        c_macd_short = pd.Series(True, index=out.index)

    atr_mult = float(p["atr_mult"])
    if atr_mult > 0:
        c_atr = out["atr"] >= atr_mult * out["atr_ma"]
    else:
        c_atr = pd.Series(True, index=out.index)
    c_atr = c_atr.fillna(False)

    adx_v = out["adx"].fillna(0.0)
    c_adx = (adx_v >= float(p["adx_min"])) & (adx_v <= float(p["adx_max"]))

    c_vol = v_ratio >= float(p["vol_mult"]) if float(p["vol_mult"]) > 0 else pd.Series(True, index=out.index)
    c_vol = c_vol.fillna(False)
    c_price = (out["atr_pct"] >= float(p["min_atr_pct"])) & (out["atr_pct"] <= float(p["max_atr_pct"]))
    c_price = c_price.fillna(False)

    regime_filter = p.get("regime_filter") or []
    if regime_filter:
        reg = regime_series(out)
        c_regime = reg.isin(list(regime_filter))
    else:
        c_regime = pd.Series(True, index=out.index)

    break_long = close > hi_prev
    break_short = close < lo_prev
    family = p["family"]
    bb_low, bb_up = out["bb_low"], out["bb_up"]
    long_ok = pd.Series(False, index=out.index)
    short_ok = pd.Series(False, index=out.index)

    if family == "momentum_breakout":
        long_ok = break_long & c_vol & c_btc_long & c_trend_long & c_rsi_long & c_macd_long & c_atr & c_adx & c_price & c_regime
        short_ok = break_short & c_vol & c_btc_short & c_trend_short & c_rsi_short & c_macd_short & c_atr & c_adx & c_price & c_regime
    elif family == "trend_following":
        cross_up = (out["ema_fast"].shift(1) <= out["ema_slow"].shift(1)) & (out["ema_fast"] > out["ema_slow"]) & (close > out["ema_trend"])
        cross_down = (out["ema_fast"].shift(1) >= out["ema_slow"].shift(1)) & (out["ema_fast"] < out["ema_slow"]) & (close < out["ema_trend"])
        long_ok = (cross_up | break_long) & c_vol & c_btc_long & c_rsi_long & c_macd_long & c_adx & c_price & c_regime
        short_ok = (cross_down | break_short) & c_vol & c_btc_short & c_rsi_short & c_macd_short & c_adx & c_price & c_regime
    elif family == "mean_reversion":
        long_ok = (close < bb_low) & (rsi_v <= float(p["rsi_oversold"])) & (adx_v <= float(p["adx_max"])) & c_btc_long & c_regime & c_price
        short_ok = (close > bb_up) & (rsi_v >= float(p["rsi_overbought"])) & (adx_v <= float(p["adx_max"])) & c_btc_short & c_regime & c_price
    elif family == "pullback_continuation":
        near_fast = (out["low"] <= out["ema_fast"] * 1.003) | (out["low"] <= out["ema_slow"] * 1.002)
        pb_long = (out["ema_fast"] > out["ema_slow"]) & (out["ema_slow"] > out["ema_trend"]) & (close > out["ema_fast"]) & (close > out["open"]) & (out["close"].shift(1) > out["ema_slow"]) & near_fast
        pb_short = (out["ema_fast"] < out["ema_slow"]) & (out["ema_slow"] < out["ema_trend"]) & (close < out["ema_fast"]) & (close < out["open"]) & (out["close"].shift(1) < out["ema_slow"]) & ((out["high"] >= out["ema_fast"] * 0.997) | (out["high"] >= out["ema_slow"] * 0.998))
        long_ok = pb_long & c_vol & c_btc_long & c_rsi_long & c_macd_long & c_adx & c_price & c_regime
        short_ok = pb_short & c_vol & c_btc_short & c_rsi_short & c_macd_short & c_adx & c_price & c_regime
    elif family == "volatility_expansion":
        c_vol = v_ratio >= float(p["vol_mult"]) if float(p["vol_mult"]) > 0 else pd.Series(True, index=out.index)
        c_vol = c_vol.fillna(False)
        long_ok = break_long & c_vol & c_btc_long & c_trend_long & c_rsi_long & c_macd_long & c_atr & c_adx & c_price & c_regime & (close > out["open"])
        short_ok = break_short & c_vol & c_btc_short & c_trend_short & c_rsi_short & c_macd_short & c_atr & c_adx & c_price & c_regime & (close < out["open"])
        # En esta familia el filtro de tendencia es opcional (por defecto se exige si use_ema=True).
        if not p["use_ema"]:
            long_ok = break_long & c_vol & c_btc_long & c_rsi_long & c_macd_long & c_atr & c_adx & c_price & c_regime & (close > out["open"])
            short_ok = break_short & c_vol & c_btc_short & c_rsi_short & c_macd_short & c_atr & c_adx & c_price & c_regime & (close < out["open"])
    elif family == "adaptive_mix":
        trend_strong_up = (out["ema_fast"] > out["ema_slow"]) & (close > out["ema_trend"]) & (adx_v >= float(p["adx_min"]))
        trend_strong_down = (out["ema_fast"] < out["ema_slow"]) & (close < out["ema_trend"]) & (adx_v >= float(p["adx_min"]))
        sideways = adx_v < float(p["adx_min"])
        long_ok = (
            (trend_strong_up & break_long & c_vol & c_btc_long & c_rsi_long & c_macd_long & c_atr & c_price)
            | (sideways & (close < bb_low) & (rsi_v <= float(p["rsi_oversold"])) & c_btc_long & c_price)
        ) & c_regime
        short_ok = (
            (trend_strong_down & break_short & c_vol & c_btc_short & c_rsi_short & c_macd_short & c_atr & c_price)
            | (sideways & (close > bb_up) & (rsi_v >= float(p["rsi_overbought"])) & c_btc_short & c_price)
        ) & c_regime
    else:
        raise ValueError(f"familia desconocida: {family}")

    warmup = max(60, int(p["ema_trend"]) + 10)
    valid = pd.Series(np.arange(n) >= warmup, index=out.index)
    long_ok = long_ok.fillna(False).astype(bool) & valid
    short_ok = short_ok.fillna(False).astype(bool) & valid
    both = long_ok & short_ok
    long_ok[both] = False
    short_ok[both] = False
    # Si la vela anterior ya estaba en señal, no se repite la misma dirección (evita señales redundantes).
    signal = pd.Series(0, index=out.index, dtype=int)
    signal[long_ok] = 1
    signal[short_ok] = -1
    signal[both] = 0

    out["hi_prev"] = hi_prev
    out["lo_prev"] = lo_prev
    out["signal"] = signal
    out["long_ok"] = long_ok
    out["short_ok"] = short_ok
    out["c_vol"] = c_vol
    out["c_trend_long"] = c_trend_long
    out["c_trend_short"] = c_trend_short
    out["c_rsi_long"] = c_rsi_long
    out["c_rsi_short"] = c_rsi_short
    out["c_macd_long"] = c_macd_long
    out["c_macd_short"] = c_macd_short
    out["c_atr"] = c_atr
    out["c_adx"] = c_adx
    out["c_btc_long"] = c_btc_long
    out["c_btc_short"] = c_btc_short
    out["c_regime"] = c_regime
    out["regime"] = regime_series(out)
    return out


def resolve_levels(entry: float, atr_value: float | None, params: dict) -> dict:
    p = make_params(**params)
    if p["stop_mode"] == "atr" and atr_value and atr_value > 0:
        stop_dist = float(atr_value) * float(p["atr_stop_mult"])
        stop_dist = float(np.clip(stop_dist, entry * 0.004, entry * 0.05))
    else:
        stop_dist = entry * float(p["stop_pct"])
    stop_dist = max(stop_dist, entry * 1e-4)
    if p["tp_mode"] == "rr":
        tp_dist = stop_dist * float(p["rr"])
        rr = float(p["rr"])
    elif p["tp_mode"] == "pct":
        tp_dist = entry * float(p["tp_pct"])
        rr = tp_dist / stop_dist if stop_dist else 0.0
    else:
        tp_dist = 0.0
        rr = 0.0
    return {"stop_dist": stop_dist, "tp_dist": tp_dist, "rr": rr, "stop_pct": stop_dist / entry,
            "tp_pct": tp_dist / entry if entry else 0.0}


def explain_signal(row: pd.Series, params: dict, side: str) -> str:
    p = make_params(**params)
    parts = [FAMILY_LABELS.get(p["family"], str(p["family"]))]
    if p["family"] in ("momentum_breakout", "trend_following", "volatility_expansion", "adaptive_mix") and side == "LONG":
        parts.append(f"cierre {row['close']:.6g} > máx. {int(p['lookback'])} velas {row.get('hi_prev', float('nan')):.6g}")
    elif p["family"] in ("momentum_breakout", "trend_following", "volatility_expansion", "adaptive_mix"):
        parts.append(f"cierre {row['close']:.6g} < mín. {int(p['lookback'])} velas {row.get('lo_prev', float('nan')):.6g}")
    elif p["family"] == "mean_reversion":
        parts.append(f"RSI {row['rsi']:.1f}")
    elif p["family"] == "pullback_continuation":
        parts.append("pullback a EMA y cierre de continuación")
    parts.append(f"volumen {row.get('signal_vol_ratio', 0):.2f}x")
    parts.append(f"BTC {row.get('btc_ret', 0) * 100:+.2f}%")
    if p["use_ema"]:
        parts.append(f"EMA {row['ema_fast']:.6g}/{row['ema_slow']:.6g}/{row['ema_trend']:.6g}")
    parts.append(f"RSI {row['rsi']:.1f}")
    if p["use_macd"]:
        parts.append("MACD a favor")
    parts.append(f"ADX {row['adx']:.1f}")
    parts.append(f"ATR {row['atr_pct'] * 100:.2f}%")
    return " · ".join(parts)
