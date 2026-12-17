from __future__ import annotations

import numpy as np
import pytest

from gq.indicators import adx, atr, bollinger, ema, enrich, hurst_exponent, macd, rsi, volume_ratio
from gq.strategy import compute_signals, default_variants, make_params, resolve_levels


def test_market_data_deterministic_synthetic(market_data):
    md, frames = market_data
    assert md.source == "synthetic" or md.source == "live"
    for sym, df in frames.items():
        assert len(df) == 900
        for col in ("open", "high", "low", "close", "volume"):
            assert col in df.columns
        assert (df["high"] >= df["low"]).all()
        assert (df["high"] >= df[["open", "close"]].max(axis=1) - 1e-9).all()
        assert (df["low"] <= df[["open", "close"]].min(axis=1) + 1e-9).all()
        assert (df["volume"] >= 0).all()
    again = md.get_ohlcv("BTC/USDT:USDT", "15m", limit=200, closed_only=True)
    assert len(again) == 200
    assert np.allclose(again["close"].to_numpy(), frames["BTC/USDT:USDT"]["close"].to_numpy()[-200:])


def test_indicators_ranges(market_data):
    _, frames = market_data
    df = frames["BTC/USDT:USDT"]
    r = rsi(df["close"], 14)
    assert r.dropna().between(0, 100).all()
    a = atr(df, 14)
    assert (a.dropna() > 0).all()
    adx_df = adx(df, 14)
    assert (adx_df["adx"].dropna() >= 0).all()
    m = macd(df["close"])
    assert {"macd", "macd_signal", "macd_hist"}.issubset(set(m.columns))
    b = bollinger(df["close"])
    valid = b.dropna()
    assert (valid["bb_up"] >= valid["bb_mid"]).all() and (valid["bb_mid"] >= valid["bb_low"]).all()
    vr = volume_ratio(df["volume"], 2)
    assert (vr.dropna() >= 0).all()
    e = ema(df["close"], 9)
    assert e.iloc[-1] == e.iloc[-1]
    en = enrich(df)
    for col in ("ema_fast", "ema_slow", "ema_trend", "rsi", "atr", "adx", "macd_hist", "vol_ratio"):
        assert col in en.columns
    h = hurst_exponent(df["close"].tail(300))
    assert 0.0 <= h <= 1.0


def test_default_variants_cover_six_families_and_params():
    variants = default_variants()
    assert len(variants) >= 20
    families = {v["family"] for v in variants}
    assert families == {
        "momentum_breakout", "trend_following", "mean_reversion",
        "pullback_continuation", "volatility_expansion", "adaptive_mix",
    }
    names = [v["name"] for v in variants]
    assert len(names) == len(set(names))
    for v in variants:
        params = make_params(**v)
        assert params["tp_mode"] in ("rr", "atr")
        assert params["stop_mode"] in ("pct", "atr")
        if params["stop_mode"] == "pct":
            assert 0 < params["stop_pct"] < 0.1
        if params["tp_mode"] == "rr":
            assert params["rr"] > 0.5


def test_signals_and_levels(market_data):
    _, frames = market_data
    df = frames["ETH/USDT:USDT"]
    btc = frames["BTC/USDT:USDT"]
    params = make_params(**default_variants()[0])
    sig = compute_signals(df, params, btc_df=btc)
    assert len(sig) == len(df)
    assert set(sig["signal"].unique()).issubset({-1, 0, 1})
    assert {"long_ok", "short_ok", "regime"}.issubset(set(sig.columns))
    assert not (sig["long_ok"] & sig["short_ok"]).any()

    long = resolve_levels(100.0, 1.0, make_params(stop_mode="pct", stop_pct=0.015, tp_mode="rr", rr=2.0))
    assert long["stop_dist"] == pytest.approx(1.5)
    assert long["tp_dist"] == pytest.approx(3.0)
    assert long["rr"] == pytest.approx(2.0)
    atr_levels = resolve_levels(100.0, 2.0, make_params(stop_mode="atr", atr_stop_mult=1.5, tp_mode="rr", rr=1.0))
    assert atr_levels["stop_dist"] == pytest.approx(3.0)
    assert atr_levels["tp_dist"] == pytest.approx(3.0)
