from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .metrics import compute_metrics
from .strategy import compute_signals, explain_signal, make_params, resolve_levels
from .util import iso, parse_iso

FUNDING_HOURS = (0, 8, 16)


@dataclass
class Costs:
    fee_rate: float = 0.0005
    slip_rate: float = 0.0003
    spread_rate: float = 0.00015
    cost_multiplier: float = 1.0

    @classmethod
    def from_cfg(cls, cfg, multiplier: float = 1.0) -> "Costs":
        return cls(
            fee_rate=float(cfg.risk.fee_bps) / 10_000.0,
            slip_rate=float(cfg.risk.slippage_bps) / 10_000.0,
            spread_rate=float(cfg.risk.spread_bps) / 10_000.0,
            cost_multiplier=float(multiplier),
        )

    @property
    def fee(self) -> float:
        return self.fee_rate * self.cost_multiplier

    @property
    def slip(self) -> float:
        return self.slip_rate * self.cost_multiplier

    @property
    def half_spread(self) -> float:
        return self.spread_rate * self.cost_multiplier / 2.0


def backtest_symbol(sig_df: pd.DataFrame, params: dict, costs: Costs, risk_cfg, symbol: str,
                    initial: float = 100.0, funding_rate: float = 0.0001, strategy_id: str = "",
                    strategy_name: str = "") -> dict:
    p = make_params(**params)
    df = sig_df
    n = len(df)
    if n < 2:
        return {"symbol": symbol, "trades": [], "equity_curve": [], "metrics": compute_metrics([], [], initial),
                "score": -1.0}
    fee_rate = costs.fee
    slip = costs.slip
    half_spread = costs.half_spread
    risk_per_trade = float(risk_cfg.risk_per_trade)
    daily_loss_limit = float(risk_cfg.daily_loss_limit)
    max_trades_day = int(risk_cfg.max_trades_per_day)
    max_dd = float(risk_cfg.max_drawdown)
    min_notional = float(risk_cfg.min_notional)
    max_exposure = min(float(risk_cfg.max_total_exposure), float(risk_cfg.max_symbol_exposure))
    cost_buffer = float(risk_cfg.cost_buffer_bps) / 10_000.0

    opens = df["open"].to_numpy(dtype=float)
    highs = df["high"].to_numpy(dtype=float)
    lows = df["low"].to_numpy(dtype=float)
    closes = df["close"].to_numpy(dtype=float)
    atrs = df["atr"].to_numpy(dtype=float)
    signals = df["signal"].to_numpy(dtype=int)
    regimes = df["regime"].to_numpy() if "regime" in df.columns else np.array(["lateral"] * n, dtype=object)
    index = df.index

    realized = float(initial)
    peak = realized
    dd_halted = False
    pos: dict | None = None
    trades: list[dict] = []
    equity_curve: list[tuple[str, float]] = []
    day = None
    day_start = realized
    day_trades = 0
    day_blocked = False

    def close_position(pos: dict, raw_exit: float, ts, reason: str) -> None:
        nonlocal realized, peak
        side_mult = 1.0 if pos["side"] == "LONG" else -1.0
        exit_price = raw_exit * (1.0 - slip - half_spread) if side_mult > 0 else raw_exit * (1.0 + slip + half_spread)
        exit_price = max(exit_price, 1e-9)
        gross = side_mult * (exit_price - pos["entry"]) * pos["qty"]
        exit_fee = exit_price * pos["qty"] * fee_rate
        fees = pos["entry_fee"] + exit_fee
        funding = pos["funding"]
        pnl = gross - fees - funding
        slip_cost = pos["entry_slip"] + abs(exit_price - raw_exit) * pos["qty"]
        realized += pnl
        peak = max(peak, realized)
        notional = pos["notional"]
        trades.append({
            "trade_key": pos["trade_key"],
            "strategy_id": strategy_id,
            "strategy_name": strategy_name,
            "symbol": symbol,
            "side": pos["side"],
            "qty": round(pos["qty"], 8),
            "entry_price": round(pos["entry"], 8),
            "exit_price": round(exit_price, 8),
            "entry_ts": iso(pos["entry_ts"]),
            "exit_ts": iso(ts),
            "stop": round(pos["stop"], 8),
            "take_profit": round(pos["tp"], 8) if pos["tp"] else None,
            "pnl": round(pnl, 6),
            "pnl_pct": round(pnl / notional, 6) if notional else 0.0,
            "gross_pnl": round(gross, 6),
            "fees": round(fees, 6),
            "funding": round(funding, 6),
            "slippage": round(slip_cost, 6),
            "notional": round(notional, 6),
            "risk_amount": round(pos["risk_amount"], 6),
            "reason_in": pos["reason_in"],
            "reason_out": reason,
            "status": "CLOSED",
            "regime": pos["regime"],
            "origin": "backtest",
            "bars_held": pos["bars"],
            "meta": {"be_moved": pos["be"], "trailing": p["trailing"]},
        })

    def check_intrabar(pos: dict, i: int, ts) -> bool:
        nonlocal realized, peak
        high, low = highs[i], lows[i]
        side_mult = 1.0 if pos["side"] == "LONG" else -1.0
        stop_hit = low <= pos["stop"] if side_mult > 0 else high >= pos["stop"]
        tp_hit = bool(pos["tp"]) and (high >= pos["tp"] if side_mult > 0 else low <= pos["tp"])
        if stop_hit:
            reason = "stop_loss"
            if pos["be"]:
                reason = "breakeven" if (side_mult > 0 and pos["stop"] >= pos["entry"]) or (side_mult < 0 and pos["stop"] <= pos["entry"]) else "trailing_stop"
            close_position(pos, pos["stop"], ts, reason)
            return True
        if tp_hit:
            close_position(pos, pos["tp"], ts, "take_profit")
            return True
        # break-even dinámico
        be_trig = float(p["breakeven_trigger"])
        if be_trig > 0 and not pos["be"]:
            trigger = pos["entry"] * (1.0 + be_trig) if side_mult > 0 else pos["entry"] * (1.0 - be_trig)
            reached = high >= trigger if side_mult > 0 else low <= trigger
            if reached:
                new_stop = pos["entry"] * (1.0 + cost_buffer) if side_mult > 0 else pos["entry"] * (1.0 - cost_buffer)
                if side_mult > 0:
                    pos["stop"] = max(pos["stop"], new_stop)
                else:
                    pos["stop"] = min(pos["stop"], new_stop)
                pos["be"] = True
        # trailing stop
        if p["trailing"] == "atr" and atrs[i] > 0:
            if side_mult > 0:
                pos["stop"] = max(pos["stop"], high - float(p["trail_atr"]) * atrs[i])
            else:
                pos["stop"] = min(pos["stop"], low + float(p["trail_atr"]) * atrs[i])
        elif p["trailing"] == "pct" and float(p["trail_pct"]) > 0:
            if side_mult > 0:
                pos["stop"] = max(pos["stop"], high * (1.0 - float(p["trail_pct"])))
            else:
                pos["stop"] = min(pos["stop"], low * (1.0 + float(p["trail_pct"])))
        return False

    for i in range(n):
        ts = index[i]
        if day != ts.date():
            day = ts.date()
            day_start = realized
            day_trades = 0
            day_blocked = False

        if pos is not None:
            pos["bars"] = i - pos["entry_idx"]
            if check_intrabar(pos, i, ts):
                pos = None
            else:
                # funding en cierres 00:00 / 08:00 / 16:00 UTC
                if ts.hour in FUNDING_HOURS and ts.minute == 0:
                    side_mult = 1.0 if pos["side"] == "LONG" else -1.0
                    pos["funding"] += side_mult * pos["qty"] * closes[i] * funding_rate
                if pos["bars"] >= int(p["max_bars"]):
                    close_position(pos, closes[i], ts, "time_exit")
                    pos = None

        # equity mark-to-market para el límite diario
        if pos is not None:
            side_mult = 1.0 if pos["side"] == "LONG" else -1.0
            mark_equity = realized + side_mult * (closes[i] - pos["entry"]) * pos["qty"] - pos["entry_fee"] - pos["funding"]
        else:
            mark_equity = realized

        peak = max(peak, mark_equity)
        if realized <= 0:
            dd_halted = True

        prev_sig = int(signals[i - 1]) if i >= 1 else 0
        if pos is None and prev_sig != 0 and i >= 1 and not dd_halted:
            if mark_equity <= day_start * (1.0 - daily_loss_limit):
                day_blocked = True
            if day_trades >= max_trades_day:
                day_blocked = True
            dd_now = (peak - mark_equity) / peak if peak > 0 else 0.0
            if dd_now > max_dd:
                dd_halted = True
            if not day_blocked and not dd_halted:
                side = "LONG" if prev_sig == 1 else "SHORT"
                side_mult = 1.0 if side == "LONG" else -1.0
                raw_entry = opens[i]
                entry = raw_entry * (1.0 + slip + half_spread) if side_mult > 0 else raw_entry * (1.0 - slip - half_spread)
                if entry <= 0:
                    entry_ok = False
                levels = resolve_levels(entry, atrs[i - 1] if i >= 1 else 0.0, p)
                stop_dist = levels["stop_dist"]
                if stop_dist <= 0:
                    continue
                risk_amount = max(0.0, mark_equity * risk_per_trade)
                qty_risk = risk_amount / stop_dist
                qty_cap = (mark_equity * max_exposure) / entry
                qty = min(qty_risk, qty_cap)
                notional = qty * entry
                if notional < min_notional or qty <= 0:
                    pass
                else:
                    stop = entry - levels["stop_dist"] if side_mult > 0 else entry + levels["stop_dist"]
                    tp = (entry + levels["tp_dist"] if side_mult > 0 else entry - levels["tp_dist"]) if levels["tp_dist"] > 0 else None
                    entry_fee = notional * fee_rate
                    entry_slip = abs(entry - raw_entry) * qty
                    try:
                        reason_in = explain_signal(df.iloc[i - 1], p, side)
                    except Exception:
                        reason_in = f"{p['family']} {side}"
                    pos = {
                        "trade_key": f"bt:{strategy_id}:{symbol}:{int(index[i - 1].timestamp())}:{side}",
                        "side": side,
                        "qty": qty,
                        "entry": entry,
                        "stop": stop,
                        "tp": tp,
                        "entry_ts": ts,
                        "entry_idx": i,
                        "entry_fee": entry_fee,
                        "entry_slip": entry_slip,
                        "funding": 0.0,
                        "notional": notional,
                        "risk_amount": min(risk_amount, qty * stop_dist),
                        "reason_in": reason_in,
                        "regime": str(regimes[i - 1]) if i >= 1 else "lateral",
                        "be": False,
                        "bars": 0,
                    }
                    day_trades += 1
                    if check_intrabar(pos, i, ts):
                        pos = None

        if pos is not None:
            side_mult = 1.0 if pos["side"] == "LONG" else -1.0
            eq = realized + side_mult * (closes[i] - pos["entry"]) * pos["qty"] - pos["entry_fee"] - pos["funding"]
        else:
            eq = realized
        peak = max(peak, eq)
        equity_curve.append((iso(ts), eq))

    if pos is not None:
        close_position(pos, closes[-1], index[-1], "end_of_data")
        equity_curve[-1] = (iso(index[-1]), realized)

    metrics = compute_metrics(trades, equity_curve, initial)
    score = -1.0
    if metrics["trades"] >= 5:
        score = (
            metrics["sharpe"] * 0.55
            + min(metrics["calmar"], 6.0) * 0.10
            + min(metrics["profit_factor"], 5.0) * 0.15
            + metrics["net_return"] * 2.0
            - metrics["max_drawdown"] * 4.0
        )
        if metrics["trades"] < 12:
            score -= 0.25
    return {
        "symbol": symbol,
        "trades": trades,
        "equity_curve": equity_curve,
        "metrics": metrics,
        "score": round(float(score), 4),
        "funding_rate": funding_rate,
    }


def combine_results(results: list[dict], initial: float = 100.0) -> dict:
    if not results:
        return {"trades": [], "equity_curve": [], "metrics": compute_metrics([], [], initial), "score": -1.0,
                "per_symbol": {}}
    trades: list[dict] = []
    series: dict[str, pd.Series] = {}
    per_symbol: dict[str, dict] = {}
    for res in results:
        trades.extend(res["trades"])
        eq = res.get("equity_curve") or []
        if eq:
            idx = pd.to_datetime([parse_iso(ts) for ts, _ in eq], utc=True)
            series[res["symbol"]] = pd.Series([v for _, v in eq], index=idx)
        m = res["metrics"]
        per_symbol[res["symbol"]] = {"trades": m["trades"], "net_profit": m["net_profit"],
                                     "net_return": m["net_return"], "sharpe": m["sharpe"],
                                     "max_drawdown": m["max_drawdown"], "profit_factor": m["profit_factor"]}
    combined_curve: list[tuple[str, float]] = []
    if series:
        frame = pd.DataFrame(series).sort_index().ffill()
        # cada símbolo parte de su capital inicial; cartera equiponderada
        norm = frame.div(initial).mean(axis=1) * initial
        combined_curve = [(ts.isoformat(), float(v)) for ts, v in norm.items()]
    trades.sort(key=lambda t: t.get("entry_ts") or "")
    metrics = compute_metrics(trades, combined_curve, initial)
    scores = [r.get("score", -1.0) for r in results]
    score = float(np.mean(scores)) if scores else -1.0
    if metrics["net_profit"] <= 0:
        score -= 1.0
    return {
        "trades": trades,
        "equity_curve": combined_curve,
        "metrics": metrics,
        "score": round(score, 4),
        "per_symbol": per_symbol,
    }


def backtest_strategy(data: dict[str, pd.DataFrame], params: dict, costs: Costs, risk_cfg,
                      initial: float = 100.0, btc_symbol: str = "BTC/USDT:USDT",
                      strategy_id: str = "", strategy_name: str = "",
                      funding_rate: float = 0.0001, start_ts=None, end_ts=None) -> dict:
    """Backtest multi-activo. `start_ts`/`end_ts` restringen las operaciones pero los indicadores
    se calculan con todo el histórico disponible (sin look-ahead: solo pasado)."""
    btc_df = data.get(btc_symbol)
    results = []
    for symbol, df in data.items():
        if len(df) < 100:
            continue
        sig = compute_signals(df, params, btc_df=btc_df)
        if start_ts is not None:
            sig = sig[sig.index >= start_ts]
        if end_ts is not None:
            sig = sig[sig.index < end_ts]
        if len(sig) < 50:
            continue
        res = backtest_symbol(sig, params, costs, risk_cfg, symbol, initial=initial, funding_rate=funding_rate,
                              strategy_id=strategy_id, strategy_name=strategy_name)
        results.append(res)
    combined = combine_results(results, initial)
    combined["per_symbol_results"] = {r["symbol"]: r for r in results}
    return combined
