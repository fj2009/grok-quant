from __future__ import annotations

from ..backtest import Costs, backtest_strategy
from ..metrics import deflated_sharpe_ratio
from ..strategy import StrategySpec
from ..util import iso, jload, utcnow

from .base import BaseAgent
from .research import split_cutoffs, trim_metrics


class ValidatorAgent(BaseAgent):
    key = "validator"

    def run(self) -> dict:
        self.report("working", "Auditando candidatas con datos no vistos y costes ×1,5…")
        rows = self.db.query("SELECT * FROM strategies WHERE status='CANDIDATE' ORDER BY score DESC")
        data: dict = {}
        limit = int(self.cfg.data.history_days) * 96
        for sym in self.cfg.data.symbols:
            df = self.market.get_ohlcv(sym, "15m", limit=limit, closed_only=True)
            if len(df) >= 600:
                data[sym] = df
        if len(data) < 2:
            self.report("error", "Sin datos para validar")
            return {"tested": 0, "approved": 0, "rejected": 0, "error": "histórico insuficiente"}
        rc = self.cfg.research
        risk_cfg = self.cfg.risk
        initial = float(self.cfg.desk.capital)
        cuts = split_cutoffs(data, float(rc.train_fraction))
        cutoff = cuts["cutoff"]
        costs = Costs.from_cfg(self.cfg, float(rc.validator_cost_multiplier))
        trials_info = self.db.kv_get("research_trials") or {}
        all_sharpes = [float(x) for x in (trials_info.get("sharpes") or [])]
        n_trials = max(int(trials_info.get("trials") or len(rows) or 1), len(rows), 1)
        btc_symbol = next((s for s in data if s.startswith("BTC")), "BTC/USDT:USDT")

        approved: list[str] = []
        rejected: list[str] = []
        verdicts: list[dict] = []
        for row in rows:
            params = jload(row.get("params"), {}) or {}
            spec = StrategySpec.from_params(params)
            res = backtest_strategy(data, spec.params, costs, risk_cfg, initial=initial, btc_symbol=btc_symbol,
                                    strategy_id=row["id"], strategy_name=row["name"], start_ts=cutoff)
            m = res["metrics"]
            trades = res["trades"]
            checks: dict[str, dict] = {}

            checks["muestra_suficiente"] = {
                "passed": m["trades"] >= int(rc.min_trades_oos),
                "detail": f"{m['trades']} operaciones fuera de muestra (mín. {int(rc.min_trades_oos)})",
            }
            checks["rentabilidad_oos"] = {
                "passed": m["net_profit"] > 0,
                "detail": f"PnL neto {m['net_profit']:+.2f} USDT con costes ×{float(rc.validator_cost_multiplier):.1f}",
            }
            checks["profit_factor"] = {
                "passed": m["profit_factor"] >= float(rc.min_profit_factor_oos),
                "detail": f"Profit factor {m['profit_factor']:.2f} (mín. {float(rc.min_profit_factor_oos):.2f})",
            }
            checks["sharpe_oos"] = {
                "passed": m["sharpe"] >= float(rc.min_sharpe_oos),
                "detail": f"Sharpe {m['sharpe']:.2f} (mín. {float(rc.min_sharpe_oos):.2f})",
            }
            checks["drawdown_oos"] = {
                "passed": m["max_drawdown"] <= float(rc.max_drawdown_oos),
                "detail": f"Drawdown {m['max_drawdown'] * 100:.2f}% (máx. {float(rc.max_drawdown_oos) * 100:.1f}%)",
            }
            by_symbol = m.get("by_symbol", {})
            profitable_symbols = sum(1 for x in by_symbol.values() if x.get("pnl", 0) > 0)
            positives = [x.get("pnl", 0.0) for x in by_symbol.values() if x.get("pnl", 0.0) > 0]
            max_dep = (max(positives) / sum(positives)) if positives and sum(positives) > 0 else 1.0
            checks["estabilidad_oos"] = {
                "passed": profitable_symbols >= min(2, len(by_symbol)) and max_dep <= 0.85,
                "detail": f"{profitable_symbols}/{len(by_symbol)} activos rentables · dependencia {max_dep * 100:.0f}%",
            }
            trade_returns = [float(t["pnl"]) / float(t["notional"]) for t in trades if t.get("notional")]
            dsr = deflated_sharpe_ratio(all_sharpes, trade_returns, trials=n_trials)
            checks["deflated_sharpe"] = {
                "passed": dsr["dsr"] >= float(rc.deflated_sharpe_min),
                "detail": f"DSR {dsr['dsr']:.3f} (mín. {float(rc.deflated_sharpe_min):.2f}) · {n_trials} estrategias probadas",
            }
            passed = all(c["passed"] for c in checks.values())
            failed = [k for k, c in checks.items() if not c["passed"]]
            verdict = "APPROVED" if passed else "REJECTED"
            reason = "Aprobada por el validador independiente" if passed else "Rechazada: " + ", ".join(failed)
            validation = {
                "ts": iso(), "verdict": verdict, "cost_multiplier": float(rc.validator_cost_multiplier),
                "oos_start": iso(cutoff), "metrics": trim_metrics(m), "checks": checks,
                "deflated_sharpe": dsr, "reason": reason,
                "daily_returns": m.get("daily_returns", {}),
            }
            self.db.strategy_status(row["id"], "APPROVED" if passed else "REJECTED_VALIDATION", reason,
                                    stage="validation", validation=validation)
            if passed:
                approved.append(row["id"])
                self.event("info", f"APPROVED · {row['name']}", {"id": row["id"], "sharpe": m["sharpe"],
                                                                  "pnl": m["net_profit"]})
            else:
                rejected.append(row["id"])
                self.event("info", f"REJECTED · {row['name']} · {reason}", {"id": row["id"], "failed": failed})
            verdicts.append({"id": row["id"], "name": row["name"], "verdict": verdict, "reason": reason,
                             "sharpe": m["sharpe"], "pnl": m["net_profit"], "checks": checks})
            self.db.add_signal("—", row["id"], None, "VALIDATION_" + verdict, reason, None,
                               {"sharpe_oos": m["sharpe"], "dsr": dsr["dsr"]})

        summary = {"ts": iso(), "tested": len(rows), "approved": len(approved), "rejected": len(rejected),
                   "approved_ids": approved, "verdicts": verdicts}
        self.db.kv_set("validation", summary)
        if approved:
            summary_text = f"{len(approved)} aprobada(s) y {len(rejected)} rechazada(s) de {len(rows)} candidatas"
        else:
            summary_text = f"0 aprobadas · {len(rejected)} rechazadas: el sistema permanece sin operar"
        self.report("idle", summary_text, {"approved": len(approved), "rejected": len(rejected)})
        self.event("info", "Validación completada: " + summary_text)
        return {"tested": len(rows), "approved": len(approved), "rejected": len(rejected),
                "approved_ids": approved, "verdicts": verdicts}
