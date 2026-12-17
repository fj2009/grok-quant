from __future__ import annotations

from ..paper import control_state
from ..strategy import StrategySpec, compute_signals, explain_signal
from ..util import base_symbol, iso, jload, utcnow

from .base import BaseAgent


class ExecutionAgent(BaseAgent):
    key = "execution"

    def _active_strategies(self, allocations: list[dict]) -> list[dict]:
        out = []
        for alloc in allocations:
            row = self.db.one("SELECT * FROM strategies WHERE id=? AND status='APPROVED'", (alloc["strategy_id"],))
            if not row:
                continue
            params = jload(row.get("params"), {}) or {}
            spec = StrategySpec.from_params(params)
            out.append({"alloc": alloc, "row": row, "spec": spec, "params": spec.params})
        out.sort(key=lambda x: float(x["alloc"].get("weight", 0.0)), reverse=True)
        return out

    def run(self, prices: dict[str, float] | None = None, tickers: dict | None = None) -> dict:
        prices = prices or self.desk.mark_prices()
        tickers = tickers if tickers is not None else self.desk.tickers
        account = self.desk.account
        portfolio = self.db.kv_get("portfolio") or {}
        allocations = portfolio.get("allocations") or []
        strategies = self._active_strategies(allocations)
        control = control_state(self.db)
        watch = self.db.kv_get("trader_watch") or {}
        first_observation = not bool(watch)
        btc_df = self.market.get_ohlcv("BTC/USDT:USDT", "15m", limit=400, closed_only=True)
        executed = 0
        vetoes = 0
        new_candles = 0
        reasons_summary: list[str] = []

        for sym in self.cfg.data.symbols:
            df = self.market.get_ohlcv(sym, "15m", limit=400, closed_only=True)
            if len(df) < 120:
                continue
            last_ts = df.index[-1]
            ts_ms = int(last_ts.timestamp() * 1000)
            if first_observation:
                watch[sym] = ts_ms
                continue
            if watch.get(sym) == ts_ms:
                continue
            watch[sym] = ts_ms
            new_candles += 1

            if control.get("kill") or control.get("paused"):
                continue
            if not strategies:
                continue
            if any(p["symbol"] == sym for p in account.positions.values()):
                self.db.add_signal(sym, None, None, "IGNORED", "Ya existe una posición abierta en el activo",
                                   float(prices.get(sym, 0.0)))
                continue

            btc_feed = df if sym.startswith("BTC") else btc_df
            candidates: list[dict] = []
            for st in strategies:
                sigdf = compute_signals(df, st["params"], btc_df=btc_feed)
                last = sigdf.iloc[-1]
                sig = int(last.get("signal", 0))
                if sig == 0:
                    continue
                side = "LONG" if sig > 0 else "SHORT"
                candidates.append({
                    "strategy": st, "side": side,
                    "reason_in": explain_signal(last, st["params"], side),
                    "atr": float(last.get("atr", 0.0) or 0.0),
                    "volume_ratio": float(last.get("signal_vol_ratio", 0.0) or 0.0),
                    "btc_ret": float(last.get("btc_ret", 0.0) or 0.0),
                    "signal_ts": iso(last_ts),
                })
            if not candidates:
                continue

            for cand in candidates:
                st = cand["strategy"]
                alloc = st["alloc"]
                spec: StrategySpec = st["spec"]
                sym_price = float(prices.get(sym, 0.0))
                if sym_price <= 0:
                    continue
                request = {
                    "strategy_id": spec.id, "strategy_name": spec.name, "symbol": sym,
                    "side": cand["side"], "entry_raw": sym_price, "atr": cand["atr"],
                    "params": st["params"], "regime": (self.db.kv_get("intel") or {}).get("overall"),
                    "reason_in": cand["reason_in"], "candle_ts": cand["signal_ts"],
                    "risk_multiplier": float(alloc.get("risk_multiplier", 1.0)),
                }
                decision = self.desk.cro.evaluate(request, prices, tickers)
                meta = {
                    "candle_ts": cand["signal_ts"], "weight": alloc.get("weight"),
                    "risk_multiplier": request["risk_multiplier"], "volume_ratio": cand["volume_ratio"],
                    "btc_ret": cand["btc_ret"], "checks": {k: v["passed"] for k, v in decision["checks"].items()},
                }
                if not decision["approved"]:
                    vetoes += 1
                    why = "; ".join(decision["reasons"])
                    reasons_summary.append(f"{base_symbol(sym)} {spec.name}: {why}")
                    self.db.add_signal(sym, spec.id, cand["side"], "VETOED", why, sym_price, meta)
                    self.event("info", f"Veto CRO · {base_symbol(sym)} {cand['side']} · {why}",
                               {"strategy": spec.name, "symbol": sym})
                    continue
                trade_key = f"{spec.id}:{sym}:{int(last_ts.timestamp())}:{cand['side']}"
                order = {
                    "trade_key": trade_key, "strategy_id": spec.id, "strategy_name": spec.name,
                    "symbol": sym, "side": cand["side"], "entry_raw": sym_price, "qty": decision["qty"],
                    "stop": decision["stop"], "take_profit": decision["take_profit"],
                    "risk_amount": decision["risk_amount"], "reason_in": cand["reason_in"],
                    "regime": request["regime"], "params": st["params"],
                }
                pos = account.place(order, tickers=tickers)
                if pos is None:
                    vetoes += 1
                    reasons_summary.append(f"{base_symbol(sym)} {spec.name}: orden duplicada")
                    self.db.add_signal(sym, spec.id, cand["side"], "DUPLICATE", "Orden duplicada o posición ya abierta",
                                       sym_price, meta)
                    continue
                executed += 1
                meta.update({"trade_id": pos["id"], "qty": decision["qty"], "stop": decision["stop"],
                             "take_profit": decision["take_profit"], "risk_amount": decision["risk_amount"],
                             "rr": decision["rr"], "approved": True})
                self.db.add_signal(sym, spec.id, cand["side"], "EXECUTED", cand["reason_in"], sym_price, meta)
                reasons_summary.append(f"{base_symbol(sym)} {cand['side']} · {spec.name}")
                break

        self.db.kv_set("trader_watch", watch)
        if first_observation:
            self.report("idle", f"Observando {len(watch)} mercados · esperando el cierre de la próxima vela de 15m",
                        {"watching": len(watch)})
            return {"executed": 0, "vetoes": 0, "new_candles": 0, "first_observation": True}

        if not strategies:
            summary = "Sin estrategias aprobadas · el sistema permanece en NO TRADE"
            status = "idle"
        elif executed:
            summary = f"{executed} entrada(s) simulada(s) ejecutada(s) · {len(account.positions)} posición(es) abierta(s)"
            status = "idle"
        elif vetoes:
            summary = f"{vetoes} señal(es) vetada(s) por riesgos · {len(account.positions)} posición(es) abierta(s)"
            status = "idle"
        else:
            summary = f"Vigilando {len(self.cfg.data.symbols)} mercados · {len(strategies)} estrategia(s) activa(s)"
            status = "idle"
        self.report(status, summary, {"executed": executed, "vetoes": vetoes, "new_candles": new_candles,
                                      "active_strategies": len(strategies), "open_positions": len(account.positions)})
        return {"executed": executed, "vetoes": vetoes, "new_candles": new_candles,
                "reasons": reasons_summary[:10]}
