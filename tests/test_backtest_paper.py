from __future__ import annotations

import math

import numpy as np
import pytest

from gq.backtest import Costs, backtest_strategy, combine_results
from gq.metrics import compute_metrics, deflated_sharpe_ratio, monte_carlo
from gq.paper import PaperAccount, control_state, replay_portfolio, set_control
from gq.strategy import default_variants, make_params


def test_backtest_strategy_runs_and_respects_costs(market_data, cfg):
    _, frames = market_data
    variants = default_variants()[:2]
    costs = Costs.from_cfg(cfg, 1.0)
    results = []
    for i, v in enumerate(variants):
        res = backtest_strategy(
            frames, make_params(**v), costs, cfg.risk, initial=float(cfg.desk.capital),
            btc_symbol="BTC/USDT:USDT", strategy_id=f"test-{i}", strategy_name=v["name"],
        )
        m = res["metrics"]
        trades = res["trades"]
        assert m["trades"] == len(trades)
        assert m["total_fees"] >= 0
        for t in trades:
            assert t["entry_ts"] < t["exit_ts"]
            assert t["qty"] > 0
            assert t["notional"] > 0
            assert math.isfinite(t["pnl"])
            assert t["stop"] > 0
            if t["side"] == "LONG":
                assert t["take_profit"] > t["entry_price"]
            else:
                assert t["take_profit"] < t["entry_price"]
        results.append(res)
        if trades:
            worst = min(t["pnl"] for t in trades)
            assert m["max_drawdown"] >= 0
    first = results[0]
    assert first["per_symbol_results"]
    recombined = combine_results(list(first["per_symbol_results"].values()), initial=float(cfg.desk.capital))
    assert recombined["metrics"]["trades"] == len(first["trades"])
    assert math.isfinite(recombined["metrics"]["net_profit"])
    assert recombined["equity_curve"]


def test_backtest_oos_window_filters(market_data, cfg):
    _, frames = market_data
    v = default_variants()[0]
    costs = Costs.from_cfg(cfg, 1.0)
    from gq.util import parse_iso

    df = frames["BTC/USDT:USDT"]
    cutoff = df.index[int(len(df) * 0.7)]
    res = backtest_strategy({k: d for k, d in frames.items()}, make_params(**v), costs, cfg.risk,
                            initial=100.0, btc_symbol="BTC/USDT:USDT", start_ts=cutoff)
    assert res["per_symbol_results"]
    for t in res["trades"]:
        assert parse_iso(t["entry_ts"]) >= cutoff.to_pydatetime()
    if res["trades"]:
        assert res["metrics"]["trades"] == len(res["trades"])


def test_metrics_and_monte_carlo():
    trades = [
        {"pnl": 1.0, "pnl_pct": 0.01, "notional": 100.0, "exit_ts": f"2026-01-0{i + 1}T00:00:00+00:00", "symbol": "BTC/USDT:USDT"}
        for i in range(5)
    ] + [
        {"pnl": -0.5, "pnl_pct": -0.005, "notional": 100.0, "exit_ts": f"2026-01-1{i + 1}T00:00:00+00:00", "symbol": "ETH/USDT:USDT"}
        for i in range(5)
    ]
    curve = [("2026-01-01T00:00:00+00:00", 100.0), ("2026-01-10T00:00:00+00:00", 102.5)]
    m = compute_metrics(trades, curve, 100.0)
    assert m["trades"] == 10
    assert m["wins"] == 5 and m["losses"] == 5
    assert m["net_profit"] == pytest.approx(2.5)
    assert m["win_rate"] == pytest.approx(0.5)
    assert m["profit_factor"] > 1.0

    mc = monte_carlo([t["pnl"] for t in trades], initial=100.0, runs=100, seed="abc")
    assert 0.0 <= mc["prob_profit"] <= 1.0
    assert mc["p5"] <= mc["p50"] <= mc["p95"]
    dsr = deflated_sharpe_ratio([0.1, 0.2, -0.1, 0.05, 0.3], np.array([0.01, -0.005, 0.02, 0.0, 0.015]))
    assert 0.0 <= dsr["dsr"] <= 1.0


def test_paper_account_control_and_replay(desk, market_data, cfg):
    _, frames = market_data
    snap = desk.account.snapshot({sym: float(df["close"].iloc[-1]) for sym, df in frames.items()})
    assert snap["equity"] == pytest.approx(100.0)
    assert snap["positions"] == []

    set_control(desk.db, kill=True, reason="prueba")
    assert control_state(desk.db)["kill"] is True
    risk = desk.cro.risk_snapshot({})
    assert risk["can_open"] is False and any("KILL" in b for b in risk["blockers"])
    set_control(desk.db, kill=False, paused=True)
    risk = desk.cro.risk_snapshot({})
    assert risk["can_open"] is False and any("pausa" in b.lower() for b in risk["blockers"])
    set_control(desk.db, paused=False, reason="")
    risk = desk.cro.risk_snapshot({})
    assert set_control(desk.db, kill=True, paused=False)["paused"] is False

    v = default_variants()[0]
    spec_params = make_params(**v)
    strategy_map = {sym: {"id": "s1", "name": v["name"], "family": v["family"], "params": spec_params} for sym in frames}
    start_ts = frames["BTC/USDT:USDT"].index[-500]
    res = replay_portfolio(frames, strategy_map, cfg, start_ts=start_ts, initial=100.0, origin="warmup")
    assert res["final_equity"] == pytest.approx(100.0 + sum(t["pnl"] for t in res["trades"]), abs=0.05)
    for t in res["trades"]:
        assert t["origin"] == "warmup"
        assert t["fees"] > 0
