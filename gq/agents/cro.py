from __future__ import annotations

from ..paper import control_state, set_control, step_for
from ..strategy import make_params, resolve_levels
from ..util import base_symbol, iso, parse_iso, round_step, utcnow

from .base import BaseAgent


class RiskAgent(BaseAgent):
    key = "cro"

    def _limits(self) -> dict:
        r = self.cfg.risk
        return {
            "risk_per_trade": float(r.risk_per_trade),
            "daily_loss_limit": float(r.daily_loss_limit),
            "max_trades_per_day": int(r.max_trades_per_day),
            "max_drawdown": float(r.max_drawdown),
            "max_positions": int(r.max_positions),
            "max_total_exposure": float(r.max_total_exposure),
            "max_symbol_exposure": float(r.max_symbol_exposure),
            "consecutive_loss_pause": int(r.consecutive_loss_pause),
            "cooldown_minutes": int(r.cooldown_minutes),
            "min_notional": float(r.min_notional),
            "min_volume_24h": float(r.min_volume_24h),
            "max_spread_bps": float(r.max_spread_bps),
        }

    def risk_snapshot(self, prices: dict[str, float]) -> dict:
        account = self.desk.account
        account.roll_day(prices)
        snap = account.snapshot(prices)
        control = control_state(self.db)
        halt = self.db.kv_get("risk_halt") or {}
        limits = self._limits()
        daily_used = max(0.0, -float(snap["day_pnl_pct"])) / max(limits["daily_loss_limit"], 1e-9)
        dd_used = float(snap["drawdown"]) / max(limits["max_drawdown"], 1e-9)
        exposure_used = float(snap["exposure"]) / max(limits["max_total_exposure"], 1e-9)
        trades_used = int(snap["day_trades"]) / max(limits["max_trades_per_day"], 1)
        positions_used = len(snap["positions"]) / max(limits["max_positions"], 1)
        cooldown_until = parse_iso(snap.get("cooldown_until"))
        cooldown_active = bool(cooldown_until and utcnow() < cooldown_until)

        if float(snap["drawdown"]) >= limits["max_drawdown"] and not halt.get("halted"):
            halt = {"halted": True, "reason": f"Drawdown acumulado {snap['drawdown'] * 100:.2f}% ≥ límite "
                                               f"{limits['max_drawdown'] * 100:.1f}%", "ts": iso()}
            self.db.kv_set("risk_halt", halt)
            self.event("error", "Interruptor de emergencia activado: " + halt["reason"], halt)

        blockers = []
        if control.get("kill"):
            blockers.append("KILL activo")
        if control.get("paused"):
            blockers.append("Sistema en pausa")
        if halt.get("halted"):
            blockers.append("Halt por riesgo: " + str(halt.get("reason", "")))
        if daily_used >= 1.0:
            blockers.append("Límite de pérdida diaria alcanzado")
        if trades_used >= 1.0:
            blockers.append("Máximo de operaciones diarias alcanzado")
        if positions_used >= 1.0:
            blockers.append("Máximo de posiciones simultáneas alcanzado")
        if cooldown_active:
            blockers.append(f"Cooldown hasta {iso(cooldown_until)}")
        if int(snap["consecutive_losses"]) >= limits["consecutive_loss_pause"]:
            blockers.append("Protección por pérdidas consecutivas")

        return {
            "ts": iso(), "equity": round(snap["equity"], 4), "peak": round(snap["peak"], 4),
            "drawdown": round(snap["drawdown"], 6), "day_pnl": round(snap["day_pnl"], 4),
            "day_pnl_pct": round(snap["day_pnl_pct"], 6), "exposure": round(snap["exposure"], 6),
            "open_positions": len(snap["positions"]), "trades_today": int(snap["day_trades"]),
            "consecutive_losses": int(snap["consecutive_losses"]), "cooldown_active": cooldown_active,
            "cooldown_until": snap.get("cooldown_until"),
            "daily_used": round(min(daily_used, 9.99), 4), "dd_used": round(min(dd_used, 9.99), 4),
            "exposure_used": round(exposure_used, 4), "trades_used": round(trades_used, 4),
            "positions_used": round(positions_used, 4),
            "blockers": blockers, "can_open": len(blockers) == 0, "halt": halt, "limits": limits,
            "kill": bool(control.get("kill")), "paused": bool(control.get("paused")),
        }

    def run(self) -> dict:
        prices = self.desk.mark_prices()
        snap = self.risk_snapshot(prices)
        self.db.kv_set("risk", snap)
        self.report(
            "halted" if snap["blockers"] else "idle",
            (f"VETO · {snap['blockers'][0]}" if snap["blockers"] else
             f"Riesgo bajo control · DD {snap['drawdown'] * 100:.2f}% · exposición {snap['exposure'] * 100:.0f}% · "
             f"{snap['trades_today']}/{snap['limits']['max_trades_per_day']} ops hoy"),
            {"drawdown": snap["drawdown"], "exposure": snap["exposure"], "blockers": snap["blockers"]},
        )
        return snap

    def evaluate(self, request: dict, prices: dict[str, float], tickers: dict | None = None) -> dict:
        account = self.desk.account
        snap = account.snapshot(prices)
        risk = self.risk_snapshot(prices)
        reasons: list[str] = []
        checks: dict[str, dict] = {}
        side = request["side"]
        symbol = request["symbol"]
        params = make_params(**request.get("params", {}))
        risk_mult = min(1.0, max(0.05, float(request.get("risk_multiplier", 1.0))))
        limits = self._limits()

        def add(name: str, ok: bool, detail: str) -> None:
            checks[name] = {"passed": bool(ok), "detail": detail}
            if not ok:
                reasons.append(detail)

        add("control", not risk["kill"] and not risk["paused"] and not risk["halt"].get("halted"),
            "Control operativo" if not risk["kill"] and not risk["paused"] and not risk["halt"].get("halted")
            else "; ".join(risk["blockers"]))
        add("limite_diario", risk["daily_used"] < 1.0,
            f"Pérdida diaria {risk['day_pnl_pct'] * 100:+.2f}% (límite -{limits['daily_loss_limit'] * 100:.1f}%)")
        add("drawdown", risk["drawdown"] < limits["max_drawdown"],
            f"Drawdown {risk['drawdown'] * 100:.2f}% (límite {limits['max_drawdown'] * 100:.1f}%)")
        add("operaciones_dia", int(snap["day_trades"]) < limits["max_trades_per_day"],
            f"{snap['day_trades']}/{limits['max_trades_per_day']} operaciones hoy")
        add("max_posiciones", len(snap["positions"]) < limits["max_positions"],
            f"{len(snap['positions'])}/{limits['max_positions']} posiciones abiertas")
        add("cooldown", not risk["cooldown_active"] and int(snap["consecutive_losses"]) < limits["consecutive_loss_pause"],
            "Sin cooldown" if not risk["cooldown_active"] and int(snap["consecutive_losses"]) < limits["consecutive_loss_pause"]
            else f"Cooldown activo hasta {risk['cooldown_until']} ({snap['consecutive_losses']} pérdidas seguidas)")
        add("sin_duplicado", not any(p["symbol"] == symbol for p in snap["positions"]),
            f"Sin posición abierta en {base_symbol(symbol)}")
        add("sin_promediar", True, "Prohibido promediar pérdidas o usar martingala")

        # liquidez y spread
        liq = (tickers or {}).get(symbol, {})
        qv = liq.get("quoteVolume")
        spread_bps = liq.get("spread_bps")
        liq_ok = True
        liq_detail = "Liquidez suficiente"
        if qv is not None and float(qv) > 0 and float(qv) < limits["min_volume_24h"]:
            liq_ok = False
            liq_detail = f"Volumen 24h insuficiente ({float(qv):,.0f} USDT < {limits['min_volume_24h']:,.0f})"
        if spread_bps is not None and float(spread_bps) > limits["max_spread_bps"]:
            liq_ok = False
            liq_detail = f"Spread excesivo ({float(spread_bps):.1f} bps > {limits['max_spread_bps']:.1f} bps)"
        add("liquidez", liq_ok, liq_detail)

        # correlación con posiciones abiertas
        intel = (self.db.kv_get("intel") or {}).get("correlations") or {}
        corr_block = False
        corr_name = ""
        corr_val = 0.0
        for pos in snap["positions"]:
            c = abs(float((intel.get(symbol) or {}).get(pos["symbol"], 0.0)))
            if pos["symbol"] != symbol and pos["side"] == side and c >= 0.85:
                corr_block = True
                corr_name = pos["symbol"]
                corr_val = c
                break
        add("correlacion", not corr_block,
            "Correlación controlada" if not corr_block else f"Correlación {corr_val:.2f} con posición abierta en {base_symbol(corr_name)}")

        # niveles y tamaño
        entry_raw = float(request["entry_raw"])
        entry_expected, _ = account._entry_fill(side, entry_raw, symbol, tickers)
        atr_v = float(request.get("atr") or 0.0)
        levels = resolve_levels(entry_expected, atr_v, params)
        stop_dist = levels["stop_dist"]
        add("stop_obligatorio", stop_dist > 0, f"Stop-loss obligatorio a {levels['stop_pct'] * 100:.2f}% de la entrada")
        tp_ok = levels["tp_dist"] > 0 and levels["rr"] >= 1.0
        add("take_profit", tp_ok, f"Take-profit RR {levels['rr']:.2f} (mín. 1.0)")

        equity = float(snap["equity"])
        risk_budget = equity * limits["risk_per_trade"] * risk_mult
        qty_risk = risk_budget / stop_dist if stop_dist > 0 else 0.0
        current_notional = sum(float(p["qty"]) * float(p["mark"]) for p in snap["positions"])
        room_total = max(0.0, equity * limits["max_total_exposure"] - current_notional)
        room_symbol_cap = equity * limits["max_symbol_exposure"]
        qty_cap = min(room_total, room_symbol_cap) / max(entry_expected, 1e-12)
        qty = round_step(max(0.0, min(qty_risk, qty_cap)), step_for(symbol))
        notional = qty * entry_expected
        size_ok = qty > 0 and notional >= limits["min_notional"]
        add("tamano", size_ok,
            f"Tamaño {qty:g} ({notional:.2f} USDT, riesgo {qty * stop_dist:.3f} USDT)" if size_ok
            else f"Capital insuficiente o mín. no alcanzado (notional {notional:.2f} USDT)")
        if size_ok:
            final_risk_pct = qty * stop_dist / equity if equity > 0 else 0.0
            add("riesgo_por_operacion", final_risk_pct <= limits["risk_per_trade"] + 1e-9,
                f"Riesgo {final_risk_pct * 100:.3f}% del capital (máx. {limits['risk_per_trade'] * 100:.2f}%)")
            add("exposicion", (current_notional + notional) / equity <= limits["max_total_exposure"] + 1e-6,
                f"Exposición total {(current_notional + notional) / max(equity, 1e-9) * 100:.1f}%")

        approved = all(c["passed"] for c in checks.values())
        stop = entry_expected - stop_dist if side == "LONG" else entry_expected + stop_dist
        take_profit = (entry_expected + levels["tp_dist"] if side == "LONG" else entry_expected - levels["tp_dist"]) if levels["tp_dist"] > 0 else None
        return {
            "approved": approved, "reasons": reasons, "checks": checks,
            "qty": qty if approved else 0.0, "stop": stop, "take_profit": take_profit,
            "stop_dist": stop_dist, "rr": levels["rr"], "risk_amount": qty * stop_dist if approved else 0.0,
            "notional": notional if approved else 0.0, "equity": equity, "risk_budget": risk_budget,
            "risk_multiplier": risk_mult, "entry_expected": entry_expected, "ts": iso(),
        }
