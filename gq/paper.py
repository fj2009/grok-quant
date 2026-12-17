from __future__ import annotations

import math
from datetime import timedelta

import pandas as pd

from .backtest import Costs, FUNDING_HOURS
from .strategy import compute_signals, explain_signal, make_params, resolve_levels
from .util import base_symbol, iso, jdump, jload, ms_to_dt, next_funding_time, parse_iso, round_step, utcnow

PAPER_STEPS = {"BTC": 0.0001, "ETH": 0.0001, "AAVE": 0.01, "ARB": 0.01, "TIA": 0.1}
DEFAULT_STEP = 0.01


def step_for(symbol: str) -> float:
    return PAPER_STEPS.get(base_symbol(symbol), DEFAULT_STEP)


def control_state(db) -> dict:
    state = db.kv_get("control") or {}
    state.setdefault("kill", False)
    state.setdefault("paused", False)
    state.setdefault("reason", "")
    state.setdefault("updated_at", iso())
    return state


def set_control(db, *, kill: bool | None = None, paused: bool | None = None, reason: str = "", source: str = "ui") -> dict:
    state = control_state(db)
    if kill is not None:
        state["kill"] = bool(kill)
    if paused is not None:
        state["paused"] = bool(paused)
    if reason:
        state["reason"] = reason
    state["updated_at"] = iso()
    db.kv_set("control", state)
    return state


class PaperAccount:
    """Cuenta de futuros perpetuos en papel, persistida en SQLite."""

    def __init__(self, cfg, db, market, origin: str = "live"):
        self.cfg = cfg
        self.db = db
        self.market = market
        self.origin = origin
        self.costs = Costs.from_cfg(cfg, 1.0)
        raw = db.kv_get("account") or {}
        self.state = {
            "initial": float(raw.get("initial", cfg.desk.capital)),
            "realized": float(raw.get("realized", cfg.desk.capital)),
            "peak": float(raw.get("peak", cfg.desk.capital)),
            "start_ts": raw.get("start_ts") or iso(),
            "day": raw.get("day") or utcnow().date().isoformat(),
            "day_start_equity": float(raw.get("day_start_equity", cfg.desk.capital)),
            "day_trades": int(raw.get("day_trades", 0)),
            "consecutive_losses": int(raw.get("consecutive_losses", 0)),
            "cooldown_until": raw.get("cooldown_until"),
            "peak_ts": raw.get("peak_ts") or iso(),
        }
        self.positions: dict[int, dict] = {}
        for row in db.query("SELECT * FROM trades WHERE status='OPEN' ORDER BY id"):
            self.positions[int(row["id"])] = self._row_to_pos(row)

    def _save_state(self) -> None:
        self.db.kv_set("account", self.state)

    def _row_to_pos(self, row: dict) -> dict:
        meta = jload(row.get("meta"), {}) or {}
        pos = dict(row)
        pos["id"] = int(row["id"])
        pos["meta"] = meta
        pos["entry_fee"] = float(meta.get("entry_fee", row.get("fees") or 0.0))
        pos["entry_slip"] = float(meta.get("entry_slip", row.get("slippage") or 0.0))
        pos["funding"] = float(meta.get("funding", row.get("funding") or 0.0))
        pos["be"] = bool(meta.get("be", False))
        pos["params"] = meta.get("params") or {}
        pos["next_funding_ts"] = meta.get("next_funding_ts") or iso(next_funding_time(parse_iso(row["entry_ts"]) or utcnow()))
        pos["mark"] = float(meta.get("mark", row["entry_price"]))
        pos["bars_held"] = int(meta.get("bars_held", 0))
        pos["entry_dt"] = parse_iso(row["entry_ts"]) or utcnow()
        if not pos.get("notional"):
            pos["notional"] = float(row["entry_price"]) * float(row["qty"])
        return pos

    # ---------- pricing ----------
    def _spread_rate(self, symbol: str, tickers: dict | None = None) -> float:
        cfg_spread = float(self.cfg.risk.spread_bps)
        if tickers and symbol in tickers:
            example = float(tickers[symbol].get("spread_bps") or 0.0)
            usable = max(cfg_spread, min(example, 25.0))
        else:
            usable = cfg_spread
        return usable / 10_000.0

    def _entry_fill(self, side: str, raw: float, symbol: str, tickers: dict | None = None) -> tuple[float, float]:
        slip = self.costs.slip + self._spread_rate(symbol, tickers) / 2.0
        price = raw * (1.0 + slip) if side == "LONG" else raw * (1.0 - slip)
        return max(price, 1e-12), abs(price - raw)

    def _exit_fill(self, side: str, raw: float, symbol: str, tickers: dict | None = None) -> tuple[float, float]:
        slip = self.costs.slip + self._spread_rate(symbol, tickers) / 2.0
        price = raw * (1.0 - slip) if side == "LONG" else raw * (1.0 + slip)
        return max(price, 1e-12), abs(price - raw)

    # ---------- equity ----------
    def equity(self, prices: dict[str, float]) -> float:
        total = self.state["realized"]
        for pos in self.positions.values():
            mark = float(prices.get(pos["symbol"], pos.get("mark") or pos["entry_price"]))
            side_mult = 1.0 if pos["side"] == "LONG" else -1.0
            total += side_mult * (mark - pos["entry_price"]) * pos["qty"] - pos["entry_fee"] - pos["funding"]
        return float(total)

    def unrealized(self, prices: dict[str, float]) -> float:
        return self.equity(prices) - self.state["realized"]

    def exposure(self, prices: dict[str, float]) -> float:
        eq = max(self.equity(prices), 1e-9)
        notional = 0.0
        for pos in self.positions.values():
            mark = float(prices.get(pos["symbol"], pos.get("mark") or pos["entry_price"]))
            notional += pos["qty"] * mark
        return notional / eq

    def drawdown(self, prices: dict[str, float]) -> float:
        eq = self.equity(prices)
        peak = max(self.state["peak"], eq)
        return (peak - eq) / peak if peak > 0 else 0.0

    def roll_day(self, prices: dict[str, float], now=None) -> None:
        now = now or utcnow()
        today = now.date().isoformat()
        if self.state["day"] != today:
            self.state["day"] = today
            self.state["day_start_equity"] = self.equity(prices)
            self.state["day_trades"] = 0
            self._save_state()

    def snapshot(self, prices: dict[str, float]) -> dict:
        eq = self.equity(prices)
        peak = max(self.state["peak"], eq)
        dd = (peak - eq) / peak if peak > 0 else 0.0
        open_list = []
        for pos in self.positions.values():
            mark = float(prices.get(pos["symbol"], pos.get("mark") or pos["entry_price"]))
            side_mult = 1.0 if pos["side"] == "LONG" else -1.0
            unreal_gross = side_mult * (mark - pos["entry_price"]) * pos["qty"]
            unreal_net = unreal_gross - pos["entry_fee"] - pos["funding"]
            open_list.append({
                "id": pos["id"], "symbol": pos["symbol"], "side": pos["side"], "qty": pos["qty"],
                "entry_price": pos["entry_price"], "mark": mark, "stop": pos["stop"],
                "take_profit": pos.get("take_profit"), "entry_ts": pos["entry_ts"],
                "strategy_id": pos.get("strategy_id"), "strategy_name": pos.get("strategy_name"),
                "notional": pos["qty"] * mark, "unrealized": round(unreal_net, 4),
                "unrealized_pct": round(unreal_net / max(pos["notional"], 1e-9), 6),
                "reason_in": pos.get("reason_in"), "regime": pos.get("regime"),
                "origin": pos.get("origin"), "be": pos["be"],
            })
        realized = float(self.state["realized"])
        return {
            "initial": self.state["initial"],
            "equity": eq, "cash": realized, "realized": realized,
            "realized_pnl": realized - self.state["initial"],
            "unrealized": eq - realized,
            "exposure": self.exposure(prices),
            "drawdown": dd, "peak": peak,
            "day": self.state["day"],
            "day_start_equity": self.state["day_start_equity"],
            "day_pnl": eq - self.state["day_start_equity"],
            "day_pnl_pct": (eq - self.state["day_start_equity"]) / self.state["day_start_equity"] if self.state["day_start_equity"] else 0.0,
            "day_trades": self.state["day_trades"],
            "consecutive_losses": self.state["consecutive_losses"],
            "cooldown_until": self.state["cooldown_until"],
            "positions": open_list,
        }

    # ---------- management ----------
    def update(self, prices: dict[str, float], tickers: dict | None = None, atrs: dict[str, float] | None = None,
               now=None) -> list[dict]:
        now = now or utcnow()
        self.roll_day(prices, now)
        atrs = atrs or {}
        closed: list[dict] = []
        for pid in list(self.positions.keys()):
            pos = self.positions.get(pid)
            if not pos:
                continue
            symbol = pos["symbol"]
            mark = float(prices.get(symbol, pos.get("mark") or pos["entry_price"]))
            side_mult = 1.0 if pos["side"] == "LONG" else -1.0
            pos["mark"] = mark
            meta = pos["meta"]

            # funding
            nf = parse_iso(pos["next_funding_ts"]) or now
            while now >= nf:
                rate = self.market.funding_rate(symbol)
                cost = side_mult * pos["qty"] * mark * rate
                pos["funding"] += cost
                meta["funding"] = pos["funding"]
                nf = nf + timedelta(hours=float(self.cfg.risk.funding_interval_hours))
            pos["next_funding_ts"] = iso(nf)

            params = pos.get("params") or {}
            be_trig = float(params.get("breakeven_trigger", self.cfg.risk.breakeven_trigger))
            cost_buffer = float(self.cfg.risk.cost_buffer_bps) / 10_000.0
            stop_hit = mark <= pos["stop"] if side_mult > 0 else mark >= pos["stop"]
            tp = pos.get("take_profit")
            tp_hit = bool(tp) and (mark >= tp if side_mult > 0 else mark <= tp)
            closed_reason = None
            raw_exit = None
            if stop_hit:
                raw_exit = min(pos["stop"], mark) if side_mult > 0 else max(pos["stop"], mark)
                closed_reason = "stop_loss"
                if pos["be"]:
                    closed_reason = "breakeven" if (side_mult > 0 and pos["stop"] >= pos["entry_price"]) or (side_mult < 0 and pos["stop"] <= pos["entry_price"]) else "trailing_stop"
            elif tp_hit:
                raw_exit = float(tp)
                closed_reason = "take_profit"

            if closed_reason is None:
                if be_trig > 0 and not pos["be"]:
                    trigger = pos["entry_price"] * (1.0 + be_trig) if side_mult > 0 else pos["entry_price"] * (1.0 - be_trig)
                    if (side_mult > 0 and mark >= trigger) or (side_mult < 0 and mark <= trigger):
                        new_stop = pos["entry_price"] * (1.0 + cost_buffer) if side_mult > 0 else pos["entry_price"] * (1.0 - cost_buffer)
                        pos["stop"] = max(pos["stop"], new_stop) if side_mult > 0 else min(pos["stop"], new_stop)
                        pos["be"] = True
                        meta["be"] = True
                trailing = params.get("trailing", "none")
                if trailing == "atr" and atrs.get(symbol, 0) > 0:
                    atr_v = float(atrs[symbol])
                    mult = float(params.get("trail_atr", self.cfg.risk.trailing_atr_mult))
                    if side_mult > 0:
                        pos["stop"] = max(pos["stop"], mark - mult * atr_v)
                    else:
                        pos["stop"] = min(pos["stop"], mark + mult * atr_v)
                elif trailing == "pct" and float(params.get("trail_pct", 0)) > 0:
                    pct = float(params.get("trail_pct"))
                    if side_mult > 0:
                        pos["stop"] = max(pos["stop"], mark * (1.0 - pct))
                    else:
                        pos["stop"] = min(pos["stop"], mark * (1.0 + pct))

                max_bars = int(params.get("max_bars", self.cfg.risk.max_hold_bars))
                held_bars = (now - pos["entry_dt"]).total_seconds() / 900.0
                pos["bars_held"] = int(held_bars)
                if held_bars >= max_bars:
                    closed_reason = "time_exit"
                    raw_exit = mark

            meta["mark"] = mark
            meta["bars_held"] = pos["bars_held"]
            meta["next_funding_ts"] = pos["next_funding_ts"]
            pos["meta"] = meta
            if closed_reason is not None:
                closed.append(self.close(pid, float(raw_exit), closed_reason, tickers=tickers, now=now))
            else:
                self.db.execute(
                    "UPDATE trades SET stop=?, fees=?, funding=?, slippage=?, meta=? WHERE id=?",
                    (pos["stop"], pos["entry_fee"], pos["funding"], pos["entry_slip"], jdump(meta), pid),
                )
        eq = self.equity(prices)
        if eq > self.state["peak"]:
            self.state["peak"] = eq
            self.state["peak_ts"] = iso(now)
        self._save_state()
        return closed

    def place(self, order: dict, tickers: dict | None = None, now=None) -> dict | None:
        now = now or utcnow()
        trade_key = order.get("trade_key")
        if trade_key and self.db.one("SELECT id FROM trades WHERE trade_key=?", (trade_key,)):
            return None
        for pos in self.positions.values():
            if pos["symbol"] == order["symbol"]:
                return None
        side = order["side"]
        symbol = order["symbol"]
        entry, slip_abs = self._entry_fill(side, float(order["entry_raw"]), symbol, tickers)
        qty = round_step(float(order["qty"]), step_for(symbol))
        if qty <= 0:
            return None
        notional = qty * entry
        fee = notional * self.costs.fee
        meta = {
            "entry_fee": fee, "entry_slip": slip_abs * qty, "funding": 0.0, "be": False,
            "params": order.get("params") or {}, "next_funding_ts": iso(next_funding_time(now)),
            "mark": entry, "bars_held": 0, "replay": self.origin != "live",
        }
        trade = {
            "trade_key": trade_key or f"{order.get('strategy_id')}:{symbol}:{int(now.timestamp())}:{side}",
            "strategy_id": order.get("strategy_id"), "strategy_name": order.get("strategy_name"),
            "symbol": symbol, "side": side, "qty": qty, "entry_price": round(entry, 8),
            "entry_ts": iso(now), "stop": round(float(order["stop"]), 8),
            "take_profit": round(float(order["take_profit"]), 8) if order.get("take_profit") else None,
            "fees": fee, "funding": 0.0, "slippage": slip_abs * qty, "notional": notional,
            "risk_amount": float(order.get("risk_amount") or 0.0), "reason_in": order.get("reason_in", ""),
            "status": "OPEN", "regime": order.get("regime"), "origin": self.origin, "meta": meta,
        }
        tid = self.db.insert_trade(trade)
        row = self.db.one("SELECT * FROM trades WHERE id=?", (tid,))
        pos = self._row_to_pos(row)
        self.positions[tid] = pos
        self.state["day_trades"] = int(self.state["day_trades"]) + 1
        self._save_state()
        self.db.event("execution", "info", f"Entrada {side} simulada en {symbol}",
                      {"trade_id": tid, "qty": qty, "entry": entry, "stop": pos["stop"], "tp": pos.get("take_profit"),
                       "strategy": pos.get("strategy_name"), "origin": self.origin})
        return pos

    def close(self, trade_id: int, raw_exit: float, reason: str, tickers: dict | None = None, now=None) -> dict:
        now = now or utcnow()
        pos = self.positions.pop(trade_id)
        meta = pos["meta"]
        side = pos["side"]
        symbol = pos["symbol"]
        exit_price, slip_abs = self._exit_fill(side, float(raw_exit), symbol, tickers)
        side_mult = 1.0 if side == "LONG" else -1.0
        gross = side_mult * (exit_price - pos["entry_price"]) * pos["qty"]
        exit_fee = exit_price * pos["qty"] * self.costs.fee
        fees = pos["entry_fee"] + exit_fee
        funding = pos["funding"]
        pnl = gross - fees - funding
        slip_cost = pos["entry_slip"] + slip_abs * pos["qty"]
        self.state["realized"] += pnl
        self.state["peak"] = max(self.state["peak"], self.state["realized"])
        if pnl < 0:
            self.state["consecutive_losses"] = int(self.state["consecutive_losses"]) + 1
            if self.state["consecutive_losses"] >= int(self.cfg.risk.consecutive_loss_pause):
                until = now + timedelta(minutes=int(self.cfg.risk.cooldown_minutes))
                self.state["cooldown_until"] = iso(until)
        else:
            self.state["consecutive_losses"] = 0
        self._save_state()
        meta["exit_fee"] = exit_fee
        meta["mark"] = exit_price
        pnl_pct = pnl / pos["notional"] if pos.get("notional") else 0.0
        self.db.execute(
            "UPDATE trades SET exit_price=?, exit_ts=?, pnl=?, pnl_pct=?, gross_pnl=?, fees=?, funding=?, "
            "slippage=?, reason_out=?, status='CLOSED', meta=? WHERE id=?",
            (round(exit_price, 8), iso(now), round(pnl, 6), round(pnl_pct, 6), round(gross, 6), round(fees, 6),
             round(funding, 6), round(slip_cost, 6), reason, jdump(meta), trade_id),
        )
        trade = dict(pos)
        trade.update({
            "exit_price": exit_price, "exit_ts": iso(now), "pnl": pnl, "pnl_pct": pnl_pct, "gross_pnl": gross,
            "fees": fees, "funding": funding, "slippage": slip_cost, "reason_out": reason, "status": "CLOSED",
        })
        self.db.event("execution", "info" if pnl >= 0 else "warn",
                      f"Salida {side} en {symbol}: {pnl:+.4f} USDT ({reason})",
                      {"trade_id": trade_id, "pnl": pnl, "reason": reason, "exit": exit_price})
        return trade

    def close_all(self, prices: dict[str, float], reason: str, tickers: dict | None = None, now=None) -> list[dict]:
        out = []
        for pid, pos in list(self.positions.items()):
            mark = float(prices.get(pos["symbol"], pos.get("mark") or pos["entry_price"]))
            out.append(self.close(pid, mark, reason, tickers=tickers, now=now))
        return out

    def record_equity(self, prices: dict[str, float], regime: str, source: str, origin: str | None = None,
                      ts=None) -> dict:
        snap = self.snapshot(prices)
        self.db.add_equity(snap["equity"], snap["cash"], snap["unrealized"], snap["realized"], snap["drawdown"],
                           snap["exposure"], regime, source, origin or self.origin, ts=ts)
        return snap


def replay_portfolio(market_data: dict[str, pd.DataFrame], strategy_map: dict[str, dict], cfg,
                     start_ts, initial: float = 100.0, origin: str = "warmup",
                     funding_rate: float = 0.0001) -> dict:
    """Replay histórico multi-activo con las mismas reglas de riesgo del sistema en vivo."""
    risk = cfg.risk
    costs = Costs.from_cfg(cfg, 1.0)
    btc_symbol = next((s for s in market_data if s.startswith("BTC")), None)
    btc_df = market_data.get(btc_symbol) if btc_symbol else None
    frames: dict[str, pd.DataFrame] = {}
    for sym, df in market_data.items():
        spec = strategy_map.get(sym)
        if not spec or len(df) < 80:
            continue
        frames[sym] = compute_signals(df, spec["params"], btc_df=btc_df)

    start_ts = pd.Timestamp(start_ts)
    if start_ts.tzinfo is None:
        start_ts = start_ts.tz_localize("UTC")
    index_maps = {sym: {ts: i for i, ts in enumerate(df.index)} for sym, df in frames.items()}
    timeline = sorted({ts for df in frames.values() for ts in df.index if ts >= start_ts})
    if not timeline:
        return {"trades": [], "equity_curve": [], "final_equity": initial, "peak": initial, "stats": {"trades": 0}}

    def step_entry_cost(side: str, raw: float) -> float:
        adj = costs.slip + costs.half_spread
        return raw * (1.0 + adj) if side == "LONG" else raw * (1.0 - adj)

    def step_exit_cost(side: str, raw: float) -> float:
        adj = costs.slip + costs.half_spread
        return raw * (1.0 - adj) if side == "LONG" else raw * (1.0 + adj)

    realized = float(initial)
    peak = realized
    positions: dict[str, dict] = {}
    marks: dict[str, float] = {}
    trades: list[dict] = []
    equity_curve: list[tuple[str, float]] = []
    day = None
    day_start_equity = initial
    day_trades = 0
    consecutive_losses = 0
    cooldown_until = None
    fee_rate = costs.fee
    min_notional = float(risk.min_notional)
    max_exposure = float(risk.max_total_exposure)
    max_symbol_exposure = float(risk.max_symbol_exposure)

    def current_equity() -> float:
        eq = realized
        for sym, pos in positions.items():
            m = marks.get(sym, pos["entry"])
            sm = 1.0 if pos["side"] == "LONG" else -1.0
            eq += sm * (m - pos["entry"]) * pos["qty"] - pos["entry_fee"] - pos["funding"]
        return eq

    def close_pos(sym: str, raw_exit: float, ts, reason: str) -> None:
        nonlocal realized, peak, consecutive_losses, cooldown_until
        pos = positions.pop(sym)
        sm = 1.0 if pos["side"] == "LONG" else -1.0
        exit_price = max(step_exit_cost(pos["side"], raw_exit), 1e-12)
        gross = sm * (exit_price - pos["entry"]) * pos["qty"]
        exit_fee = exit_price * pos["qty"] * fee_rate
        fees = pos["entry_fee"] + exit_fee
        pnl = gross - fees - pos["funding"]
        realized += pnl
        peak = max(peak, realized)
        if pnl < 0:
            consecutive_losses += 1
            if consecutive_losses >= int(risk.consecutive_loss_pause):
                cooldown_until = ts + timedelta(minutes=int(risk.cooldown_minutes))
        else:
            consecutive_losses = 0
        trades.append({
            "trade_key": pos["trade_key"], "strategy_id": pos["strategy_id"],
            "strategy_name": pos["strategy_name"], "symbol": sym, "side": pos["side"],
            "qty": round(pos["qty"], 8), "entry_price": round(pos["entry"], 8),
            "exit_price": round(exit_price, 8), "entry_ts": iso(pos["entry_ts"]), "exit_ts": iso(ts),
            "stop": round(pos["stop"], 8), "take_profit": round(pos["tp"], 8) if pos["tp"] else None,
            "pnl": round(pnl, 6), "pnl_pct": round(pnl / pos["notional"], 6) if pos["notional"] else 0.0,
            "gross_pnl": round(gross, 6), "fees": round(fees, 6), "funding": round(pos["funding"], 6),
            "slippage": round(pos["entry_slip"] + abs(exit_price - raw_exit) * pos["qty"], 6),
            "notional": round(pos["notional"], 6), "risk_amount": round(pos["risk_amount"], 6),
            "reason_in": pos["reason_in"], "reason_out": reason, "status": "CLOSED",
            "regime": pos["regime"], "origin": origin,
            "meta": {"be_moved": pos["be"], "trailing": pos["params"].get("trailing", "none"), "replay": True},
        })

    for ts in timeline:
        if day != ts.date():
            day = ts.date()
            day_start_equity = current_equity()
            day_trades = 0

        # 1) gestión de posiciones abiertas
        for sym in list(positions.keys()):
            df = frames.get(sym)
            i = index_maps.get(sym, {}).get(ts)
            if df is None or i is None:
                continue
            pos = positions[sym]
            row = df.iloc[i]
            high, low, close = float(row["high"]), float(row["low"]), float(row["close"])
            marks[sym] = close
            sm = 1.0 if pos["side"] == "LONG" else -1.0
            pos["bars"] += 1
            stop_hit = low <= pos["stop"] if sm > 0 else high >= pos["stop"]
            tp_hit = bool(pos["tp"]) and (high >= pos["tp"] if sm > 0 else low <= pos["tp"])
            if stop_hit:
                reason = "stop_loss"
                if pos["be"]:
                    reason = "breakeven" if (sm > 0 and pos["stop"] >= pos["entry"]) or (sm < 0 and pos["stop"] <= pos["entry"]) else "trailing_stop"
                close_pos(sym, pos["stop"], ts, reason)
                continue
            if tp_hit:
                close_pos(sym, pos["tp"], ts, "take_profit")
                continue
            params = pos["params"]
            be_trig = float(params.get("breakeven_trigger", 0.0))
            if be_trig > 0 and not pos["be"]:
                trigger = pos["entry"] * (1.0 + be_trig) if sm > 0 else pos["entry"] * (1.0 - be_trig)
                if (sm > 0 and high >= trigger) or (sm < 0 and low <= trigger):
                    buf = float(risk.cost_buffer_bps) / 10_000.0
                    new_stop = pos["entry"] * (1.0 + buf) if sm > 0 else pos["entry"] * (1.0 - buf)
                    pos["stop"] = max(pos["stop"], new_stop) if sm > 0 else min(pos["stop"], new_stop)
                    pos["be"] = True
            trailing = params.get("trailing", "none")
            atr_v = float(row["atr"]) if pd.notna(row["atr"]) else 0.0
            if trailing == "atr" and atr_v > 0:
                mult = float(params.get("trail_atr", risk.trailing_atr_mult))
                pos["stop"] = max(pos["stop"], high - mult * atr_v) if sm > 0 else min(pos["stop"], low + mult * atr_v)
            elif trailing == "pct" and float(params.get("trail_pct", 0)) > 0:
                pct = float(params["trail_pct"])
                pos["stop"] = max(pos["stop"], high * (1.0 - pct)) if sm > 0 else min(pos["stop"], low * (1.0 + pct))
            if ts.hour in FUNDING_HOURS and ts.minute == 0:
                pos["funding"] += sm * pos["qty"] * close * funding_rate
            if pos["bars"] >= int(params.get("max_bars", risk.max_hold_bars)):
                close_pos(sym, close, ts, "time_exit")

        # 2) nuevas entradas con la señal de la vela anterior
        eq_now = current_equity()
        peak = max(peak, eq_now)
        dd_now = (peak - eq_now) / peak if peak > 0 else 0.0
        daily_ok = eq_now > day_start_equity * (1.0 - float(risk.daily_loss_limit))
        cooldown_ok = cooldown_until is None or ts > cooldown_until
        for sym, df in frames.items():
            i = index_maps[sym].get(ts)
            if i is None or i < 1 or sym in positions:
                continue
            if len(positions) >= int(risk.max_positions) or day_trades >= int(risk.max_trades_per_day):
                continue
            if not daily_ok or dd_now > float(risk.max_drawdown) or not cooldown_ok:
                continue
            prev_sig = int(df["signal"].iloc[i - 1])
            if prev_sig == 0:
                continue
            side = "LONG" if prev_sig == 1 else "SHORT"
            sm = 1.0 if side == "LONG" else -1.0
            raw_entry = float(df["open"].iloc[i])
            entry = step_entry_cost(side, raw_entry)
            atr_prev = float(df["atr"].iloc[i - 1]) if pd.notna(df["atr"].iloc[i - 1]) else 0.0
            spec = strategy_map[sym]
            levels = resolve_levels(entry, atr_prev, spec["params"])
            if levels["stop_dist"] <= 0:
                continue
            exposure_now = sum(p["qty"] * marks.get(s, p["entry"]) for s, p in positions.items()) / max(eq_now, 1e-9)
            room = max(0.0, (max_exposure - exposure_now) * eq_now)
            risk_amount = eq_now * float(risk.risk_per_trade)
            qty = min(risk_amount / levels["stop_dist"], eq_now * max_symbol_exposure / entry, room / entry)
            qty = round_step(max(qty, 0.0), step_for(sym))
            notional = qty * entry
            if qty <= 0 or notional < min_notional:
                continue
            stop = entry - levels["stop_dist"] if sm > 0 else entry + levels["stop_dist"]
            tp = (entry + levels["tp_dist"] if sm > 0 else entry - levels["tp_dist"]) if levels["tp_dist"] > 0 else None
            fee = notional * fee_rate
            try:
                reason_in = explain_signal(df.iloc[i - 1], spec["params"], side)
            except Exception:
                reason_in = f"{spec.get('family', 'estrategia')} {side}"
            positions[sym] = {
                "trade_key": f"replay:{spec['id']}:{sym}:{int(ts.timestamp())}:{side}",
                "strategy_id": spec["id"], "strategy_name": spec["name"], "side": side, "qty": qty,
                "entry": entry, "stop": stop, "tp": tp, "entry_ts": ts, "entry_idx": i, "entry_fee": fee,
                "entry_slip": abs(entry - raw_entry) * qty, "funding": 0.0, "notional": notional,
                "risk_amount": min(risk_amount, qty * levels["stop_dist"]), "reason_in": reason_in,
                "regime": str(df["regime"].iloc[i - 1]), "be": False, "bars": 0, "params": spec["params"],
            }
            day_trades += 1

        for sym in frames:
            i = index_maps[sym].get(ts)
            if i is not None:
                marks[sym] = float(frames[sym]["close"].iloc[i])
        eq = current_equity()
        peak = max(peak, eq)
        equity_curve.append((iso(ts), eq))

    if positions:
        last_ts = timeline[-1]
        for sym in list(positions.keys()):
            close_pos(sym, marks.get(sym, positions[sym]["entry"]), last_ts, "warmup_end")
        equity_curve[-1] = (iso(last_ts), realized)

    return {"trades": trades, "equity_curve": equity_curve, "final_equity": realized, "peak": peak,
            "stats": {"trades": len(trades), "final_equity": round(realized, 4), "peak": round(peak, 4)}}
