from __future__ import annotations

import hashlib
import math
from statistics import NormalDist

import numpy as np
import pandas as pd

from .util import parse_iso


def _equity_series(equity_curve) -> pd.Series:
    if isinstance(equity_curve, pd.Series):
        s = equity_curve.copy()
        s.index = pd.to_datetime(s.index, utc=True)
        return s.sort_index()
    if not equity_curve:
        return pd.Series(dtype=float)
    rows = []
    for item in equity_curve:
        if isinstance(item, (tuple, list)) and len(item) >= 2:
            ts, value = item[0], item[1]
        elif isinstance(item, dict):
            ts, value = item.get("ts"), item.get("equity")
        else:
            continue
        dt = parse_iso(ts) if isinstance(ts, str) else pd.Timestamp(ts)
        if dt is None:
            continue
        rows.append((pd.Timestamp(dt), float(value)))
    if not rows:
        return pd.Series(dtype=float)
    s = pd.Series([v for _, v in rows], index=pd.DatetimeIndex([t for t, _ in rows]))
    return s[~s.index.duplicated(keep="last")].sort_index()


def daily_returns(equity_curve, initial: float | None = None) -> pd.Series:
    s = _equity_series(equity_curve)
    if s.empty:
        return pd.Series(dtype=float)
    daily = s.resample("1D").last().dropna()
    if initial is not None:
        first_day = daily.index[0] - pd.Timedelta(days=1)
        daily = pd.concat([pd.Series([initial], index=[first_day]), daily])
    return daily.pct_change().dropna()


def drawdown_from_equity(equity_curve) -> float:
    s = _equity_series(equity_curve)
    if s.empty:
        return 0.0
    peak = s.cummax()
    dd = s / peak.replace(0.0, np.nan) - 1.0
    return float(abs(dd.min())) if dd.notna().any() else 0.0


def _safe_ratio(num: float, den: float, default: float = 0.0) -> float:
    if den == 0 or not math.isfinite(den) or not math.isfinite(num):
        return default
    return float(num / den)


def compute_metrics(trades: list[dict], equity_curve, initial: float = 100.0) -> dict:
    closed = [t for t in trades if t.get("status", "CLOSED") != "OPEN" and t.get("pnl") is not None]
    pnls = np.array([float(t["pnl"]) for t in closed], dtype=float)
    s = _equity_series(equity_curve)
    if s.empty:
        final_equity = initial + float(pnls.sum())
        s = pd.Series([initial, final_equity], index=pd.to_datetime(["2026-01-01", "2026-01-02"], utc=True))
    final_equity = float(s.iloc[-1])
    net_profit = final_equity - initial
    net_return = _safe_ratio(net_profit, initial)

    wins = pnls[pnls > 0]
    losses = pnls[pnls < 0]
    gross_profit = float(wins.sum())
    gross_loss = float(abs(losses.sum()))
    win_rate = _safe_ratio(len(wins), len(pnls))
    avg_win = float(wins.mean()) if len(wins) else 0.0
    avg_loss = float(losses.mean()) if len(losses) else 0.0
    profit_factor = _safe_ratio(gross_profit, gross_loss, 0.0 if gross_profit == 0 else 99.0)
    if gross_loss == 0 and gross_profit > 0:
        profit_factor = 99.0
    expectancy = float(pnls.mean()) if len(pnls) else 0.0

    dr = daily_returns(s, initial)
    if len(dr) >= 2 and dr.std(ddof=0) > 0:
        sharpe = float(dr.mean() / dr.std(ddof=0) * math.sqrt(365))
    else:
        sharpe = 0.0
    downside = dr[dr < 0]
    downside_dev = float(np.sqrt((downside ** 2).mean())) if len(downside) else 0.0
    sortino = float(dr.mean() / downside_dev * math.sqrt(365)) if downside_dev > 0 else (99.0 if dr.mean() > 0 else 0.0)

    days = max(1, (s.index[-1] - s.index[0]).total_seconds() / 86400.0)
    annual_return = (final_equity / initial) ** (365.0 / days) - 1.0 if initial > 0 and final_equity > 0 else -1.0
    max_dd = drawdown_from_equity(s)
    calmar = _safe_ratio(annual_return, max_dd)
    recovery_factor = _safe_ratio(net_profit, max_dd * initial) if max_dd > 0 else (99.0 if net_profit > 0 else 0.0)

    total_fees = float(sum(float(t.get("fees") or 0.0) for t in closed))
    total_funding = float(sum(float(t.get("funding") or 0.0) for t in closed))
    total_slippage = float(sum(float(t.get("slippage") or 0.0) for t in closed))

    hold_minutes = []
    for t in closed:
        a, b = parse_iso(t.get("entry_ts")), parse_iso(t.get("exit_ts"))
        if a and b:
            hold_minutes.append((b - a).total_seconds() / 60.0)
    avg_hold = float(np.mean(hold_minutes)) if hold_minutes else 0.0

    monthly = s.resample("ME").last().dropna()
    month_rets = []
    prev = initial
    for _, value in monthly.items():
        month_rets.append(_safe_ratio(value - prev, prev))
        prev = float(value)
    profit_months = sum(1 for r in month_rets if r > 0)
    monthly_consistency = _safe_ratio(profit_months, len(month_rets))

    consecutive_losses = 0
    max_consecutive = 0
    for p in pnls:
        if p < 0:
            consecutive_losses += 1
            max_consecutive = max(max_consecutive, consecutive_losses)
        else:
            consecutive_losses = 0

    by_symbol: dict[str, dict] = {}
    by_regime: dict[str, dict] = {}
    by_strategy: dict[str, dict] = {}
    for t in closed:
        p = float(t["pnl"])
        for bucket, key in ((by_symbol, t.get("symbol") or "?"), (by_regime, t.get("regime") or "?"),
                            (by_strategy, t.get("strategy_name") or t.get("strategy_id") or "?")):
            row = bucket.setdefault(key, {"trades": 0, "pnl": 0.0, "wins": 0, "fees": 0.0})
            row["trades"] += 1
            row["pnl"] += p
            row["wins"] += int(p > 0)
            row["fees"] += float(t.get("fees") or 0.0)
    for bucket in (by_symbol, by_regime, by_strategy):
        for row in bucket.values():
            row["pnl"] = round(row["pnl"], 4)
            row["win_rate"] = round(_safe_ratio(row["wins"], row["trades"]), 4)
            row["fees"] = round(row["fees"], 4)

    return {
        "initial": round(initial, 4),
        "final_equity": round(final_equity, 4),
        "net_profit": round(net_profit, 4),
        "net_return": round(net_return, 6),
        "win_rate": round(win_rate, 4),
        "wins": int(len(wins)),
        "losses": int(len(losses)),
        "avg_win": round(avg_win, 4),
        "avg_loss": round(avg_loss, 4),
        "payoff_ratio": round(_safe_ratio(avg_win, abs(avg_loss)), 4),
        "expectancy": round(expectancy, 4),
        "profit_factor": round(profit_factor, 4),
        "sharpe": round(sharpe, 4),
        "sortino": round(sortino, 4),
        "calmar": round(calmar, 4),
        "annual_return": round(annual_return, 6),
        "max_drawdown": round(max_dd, 6),
        "recovery_factor": round(recovery_factor, 4),
        "trades": int(len(pnls)),
        "avg_hold_minutes": round(avg_hold, 2),
        "total_fees": round(total_fees, 4),
        "total_funding": round(total_funding, 4),
        "total_slippage": round(total_slippage, 4),
        "monthly_consistency": round(monthly_consistency, 4),
        "profit_months": profit_months,
        "total_months": len(month_rets),
        "monthly_returns": [round(r, 6) for r in month_rets],
        "max_consecutive_losses": int(max_consecutive),
        "best_trade": round(float(pnls.max()), 4) if len(pnls) else 0.0,
        "worst_trade": round(float(pnls.min()), 4) if len(pnls) else 0.0,
        "by_symbol": by_symbol,
        "by_regime": by_regime,
        "by_strategy": by_strategy,
        "daily_returns": {d.strftime("%Y-%m-%d"): round(float(v), 8) for d, v in dr.items()},
        "equity_curve": {pd.Timestamp(k).isoformat(): round(float(v), 6) for k, v in s.items()},
    }


def monte_carlo(trade_pnls: list[float] | np.ndarray, initial: float = 100.0, runs: int = 500,
                seed: int = 42) -> dict:
    pnls = np.asarray(trade_pnls, dtype=float)
    if len(pnls) < 3:
        return {"runs": 0, "p5": 0.0, "p50": 0.0, "p95": 0.0, "prob_profit": 0.0, "max_dd_p95": 0.0,
                "worst_path": 0.0}
    if isinstance(seed, str):
        seed = int(hashlib.sha1(seed.encode("utf-8")).hexdigest()[:8], 16)
    rng = np.random.default_rng(seed)
    samples = rng.choice(pnls, size=(runs, len(pnls)), replace=True)
    paths = initial + np.cumsum(samples, axis=1)
    final = paths[:, -1]
    returns = final / initial - 1.0
    peaks = np.maximum.accumulate(np.column_stack([np.full(runs, initial), paths]), axis=1)
    dds = (np.column_stack([np.full(runs, initial), paths]) / peaks - 1.0).min(axis=1)
    return {
        "runs": int(runs),
        "p5": round(float(np.percentile(returns, 5)), 6),
        "p50": round(float(np.percentile(returns, 50)), 6),
        "p95": round(float(np.percentile(returns, 95)), 6),
        "prob_profit": round(float((returns > 0).mean()), 4),
        "max_dd_p95": round(float(abs(np.percentile(dds, 5))), 6),
        "worst_path": round(float(returns.min()), 6),
    }


def deflated_sharpe_ratio(sharpe_values: list[float], returns: pd.Series | np.ndarray, trials: int | None = None) -> dict:
    rets = np.asarray(returns, dtype=float)
    rets = rets[np.isfinite(rets)]
    n_trials = max(1, int(trials or len(sharpe_values) or 1))
    if len(rets) < 8:
        return {"dsr": 0.0, "sr0": 0.0, "trials": n_trials, "observed": 0.0}
    # Sharpe por observación (no anualizado) para la fórmula de Bailey & López de Prado.
    sd = rets.std(ddof=1)
    sr = float(rets.mean() / sd) if sd > 0 else 0.0
    skew = float(pd.Series(rets).skew()) if len(rets) > 2 else 0.0
    kurt = float(pd.Series(rets).kurtosis() + 3.0) if len(rets) > 3 else 3.0
    gamma = 0.5772156649
    norm = NormalDist()
    var_sr = float(np.var(np.asarray(sharpe_values, dtype=float), ddof=1)) if len(sharpe_values) > 1 else 0.0
    if n_trials > 1 and var_sr > 0:
        sr0 = math.sqrt(var_sr) * ((1 - gamma) * norm.inv_cdf(1 - 1 / n_trials) + gamma * norm.inv_cdf(1 - 1 / (n_trials * math.e)))
    else:
        sr0 = 0.0
    denom = math.sqrt(max(1e-9, 1 - skew * sr + ((kurt - 1) / 4.0) * sr * sr))
    z = (sr - sr0) * math.sqrt(max(1, len(rets) - 1)) / denom
    return {
        "dsr": round(float(norm.cdf(z)), 4),
        "sr0": round(float(sr0), 6),
        "observed": round(float(sr), 6),
        "trials": n_trials,
    }


def summarize_trades(trades: list[dict]) -> list[dict]:
    return trades
