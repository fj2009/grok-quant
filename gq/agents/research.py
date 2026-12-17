from __future__ import annotations

import pandas as pd

from ..backtest import Costs, backtest_strategy
from ..metrics import monte_carlo
from ..strategy import FAMILY_LABELS, StrategySpec, default_variants, make_params
from ..util import iso, stable_id, utcnow

from .base import BaseAgent

CHECK_LABELS = {
    "rentabilidad_neta": "Rentabilidad neta tras costes",
    "drawdown": "Drawdown máximo aceptable",
    "estabilidad": "Estabilidad entre mercados y periodos",
    "fuera_muestra": "Validación fuera de muestra interna",
    "sensibilidad": "Resistencia a cambios de parámetros",
    "montecarlo": "Simulación Monte Carlo",
    "riesgo_ajustado": "Rentabilidad ajustada al riesgo",
}


def trim_metrics(metrics: dict) -> dict:
    drop = {"equity_curve", "daily_returns"}
    out = {k: v for k, v in metrics.items() if k not in drop}
    return out


def split_cutoffs(data: dict[str, pd.DataFrame], train_fraction: float) -> dict:
    starts = [df.index[0] for df in data.values() if len(df)]
    ends = [df.index[-1] for df in data.values() if len(df)]
    start = min(starts)
    end = max(ends)
    span = end - start
    cutoff = end - span * (1.0 - train_fraction)
    return {"start": start, "end": end, "cutoff": cutoff}


class ResearchAgent(BaseAgent):
    key = "research"

    def _load_data(self) -> dict[str, pd.DataFrame]:
        data: dict[str, pd.DataFrame] = {}
        limit = int(self.cfg.data.history_days) * 96
        for sym in self.cfg.data.symbols:
            df = self.market.get_ohlcv(sym, "15m", limit=limit, closed_only=True)
            if len(df) >= 600:
                data[sym] = df
        return data

    def _passes(self, params: dict, data: dict[str, pd.DataFrame], costs: Costs, cutoff, internal_start,
                initial: float, idx: int = 0) -> dict:
        spec = StrategySpec.from_params(params)
        rc = self.cfg.research
        risk_cfg = self.cfg.risk
        btc_symbol = next((s for s in data if s.startswith("BTC")), "BTC/USDT:USDT")

        train = backtest_strategy(data, spec.params, costs, risk_cfg, initial=initial, btc_symbol=btc_symbol,
                                  strategy_id=spec.id, strategy_name=spec.name, end_ts=cutoff)
        m = train["metrics"]
        trades = train["trades"]
        checks: dict[str, dict] = {}

        net_ok = m["net_profit"] > 0 and m["trades"] >= 5
        checks["rentabilidad_neta"] = {
            "passed": bool(net_ok),
            "detail": f"PnL neto {m['net_profit']:+.2f} USDT · {m['trades']} operaciones · comisiones {m['total_fees']:.2f}",
        }

        dd_ok = m["max_drawdown"] <= float(rc.max_drawdown)
        checks["drawdown"] = {
            "passed": bool(dd_ok),
            "detail": f"Drawdown máximo {m['max_drawdown'] * 100:.2f}% (límite {float(rc.max_drawdown) * 100:.1f}%)",
        }

        by_symbol = m.get("by_symbol", {})
        profitable_symbols = sum(1 for row in by_symbol.values() if row.get("pnl", 0) > 0)
        positives = [row.get("pnl", 0.0) for row in by_symbol.values() if row.get("pnl", 0.0) > 0]
        total_pos = sum(positives)
        max_dep = (max(positives) / total_pos) if total_pos > 0 else 1.0
        stab_ok = (
            profitable_symbols >= int(rc.min_symbols_profitable)
            and m["monthly_consistency"] >= float(rc.min_monthly_consistency)
            and max_dep <= float(rc.max_single_asset_dependence)
        )
        checks["estabilidad"] = {
            "passed": bool(stab_ok),
            "detail": f"{profitable_symbols}/{len(by_symbol)} activos rentables · consistencia mensual "
                      f"{m['monthly_consistency'] * 100:.0f}% · dependencia mayor activo {max_dep * 100:.0f}%",
        }

        internal = None
        if internal_start < cutoff:
            internal_res = backtest_strategy(data, spec.params, costs, risk_cfg, initial=initial,
                                             btc_symbol=btc_symbol, strategy_id=spec.id, strategy_name=spec.name,
                                             start_ts=internal_start, end_ts=cutoff)
            internal = internal_res["metrics"]
        if internal:
            oos_ok = (internal["net_profit"] > 0 and internal["trades"] >= 5
                      and internal["profit_factor"] >= 1.05 and internal["sharpe"] >= 0.20)
            checks["fuera_muestra"] = {
                "passed": bool(oos_ok),
                "detail": f"Tramo final del entrenamiento: PnL {internal['net_profit']:+.2f} · "
                          f"Sharpe {internal['sharpe']:.2f} · PF {internal['profit_factor']:.2f} · {internal['trades']} ops",
            }
        else:
            checks["fuera_muestra"] = {"passed": False, "detail": "Sin tramo suficiente para validación interna"}

        # Las pruebas costosas solo se ejecutan si las cuatro primeras son razonables.
        first_four_ok = all(checks[k]["passed"] for k in ("rentabilidad_neta", "drawdown", "estabilidad", "fuera_muestra"))
        sensitivity_ok = False
        sens_detail = "No ejecutada: la estrategia no superó las pruebas previas"
        mc_result = {"runs": 0, "p5": 0.0, "prob_profit": 0.0, "max_dd_p95": 0.0, "p50": 0.0, "p95": 0.0}
        mc_ok = False
        if first_four_ok:
            base = make_params(**spec.params)
            perturbations: list[dict] = []
            if float(base["vol_mult"]) > 0:
                for mult in (0.8, 1.2):
                    perturbations.append({**base, "vol_mult": round(float(base["vol_mult"]) * mult, 4)})
            if base["tp_mode"] == "rr" and float(base["rr"]) > 0:
                for mult in (0.8, 1.2):
                    perturbations.append({**base, "rr": round(float(base["rr"]) * mult, 4)})
            if base["stop_mode"] == "pct" and float(base["stop_pct"]) > 0:
                for mult in (0.8, 1.2):
                    perturbations.append({**base, "stop_pct": round(float(base["stop_pct"]) * mult, 5)})
            elif float(base["atr_stop_mult"]) > 0:
                for mult in (0.8, 1.2):
                    perturbations.append({**base, "atr_stop_mult": round(float(base["atr_stop_mult"]) * mult, 4)})
            positive = 0
            for pert in perturbations:
                pert.pop("name", None)
                res = backtest_strategy(data, pert, costs, risk_cfg, initial=initial, btc_symbol=btc_symbol,
                                        strategy_id=spec.id, strategy_name=spec.name, end_ts=cutoff)
                if res["metrics"]["net_profit"] > 0:
                    positive += 1
            frac = positive / len(perturbations) if perturbations else 0.0
            sensitivity_ok = frac >= float(rc.sensitivity_min_positive)
            sens_detail = f"{positive}/{len(perturbations)} vecinos (±20%) siguen siendo rentables ({frac * 100:.0f}%)"
            pnls = [t["pnl"] for t in trades]
            mc_result = monte_carlo(pnls, initial=initial, runs=int(rc.monte_carlo_runs),
                                    seed=stable_id(spec.id, idx))
            mc_ok = (mc_result["p5"] >= float(rc.monte_carlo_p5_min)
                     and mc_result["prob_profit"] >= float(rc.monte_carlo_min_prob_profit))
            mc_result["runs"] = int(rc.monte_carlo_runs)
        checks["sensibilidad"] = {"passed": bool(sensitivity_ok), "detail": sens_detail}
        checks["montecarlo"] = {
            "passed": bool(mc_ok),
            "detail": f"IC5 {mc_result['p5'] * 100:+.2f}% · prob. beneficio {mc_result['prob_profit'] * 100:.0f}% · "
                      f"DD p95 {mc_result['max_dd_p95'] * 100:.2f}%",
        }

        risk_ok = (m["sharpe"] >= float(rc.min_sharpe) and m["profit_factor"] >= float(rc.min_profit_factor)
                   and m["trades"] >= int(rc.min_trades) and m["calmar"] > 0)
        checks["riesgo_ajustado"] = {
            "passed": bool(risk_ok),
            "detail": f"Sharpe {m['sharpe']:.2f} (mín. {float(rc.min_sharpe)}) · PF {m['profit_factor']:.3f} "
                      f"(mín. {float(rc.min_profit_factor):.2f}) · Calmar {m['calmar']:.2f} · {m['trades']} ops",
        }

        passed = all(c["passed"] for c in checks.values())
        failed = [CHECK_LABELS[k] for k, c in checks.items() if not c["passed"]]
        return {
            "spec": spec, "checks": checks, "passed": passed, "failed": failed,
            "train": train, "metrics": m, "trades": trades, "mc": mc_result,
            "internal_metrics": internal, "reason": "7/7 pruebas superadas" if passed else "No supera: " + "; ".join(failed),
        }

    def run(self) -> dict:
        self.report("working", "Activando seis subagentes de investigación…")
        data = self._load_data()
        if len(data) < 2:
            self.report("error", "Histórico insuficiente para investigar")
            self.event("error", "No hay datos suficientes para ejecutar la investigación")
            return {"candidates": 0, "trials": 0, "error": "histórico insuficiente"}
        rc = self.cfg.research
        initial = float(self.cfg.desk.capital)
        costs = Costs.from_cfg(self.cfg, 1.0)
        cuts = split_cutoffs(data, float(rc.train_fraction))
        cutoff = cuts["cutoff"]
        train_span = cutoff - cuts["start"]
        internal_start = cutoff - train_span * 0.25
        variants = default_variants()
        grouped: dict[str, list[dict]] = {}
        for v in variants:
            grouped.setdefault(v["family"], []).append(v)

        family_summary: dict[str, dict] = {}
        candidates: list[dict] = []
        all_sharpes: list[float] = []
        results_by_id: dict[str, dict] = {}
        idx = 0
        for family, plist in grouped.items():
            label = FAMILY_LABELS.get(family, family)
            self.report("working", f"Subagente {label}: {len(plist)} variantes en estudio…")
            self.event("info", f"Subagente {label}: inicia investigación de {len(plist)} variantes",
                       {"family": family, "variants": len(plist)})
            fam_cands = 0
            best_score = None
            best_name = ""
            for params in plist:
                idx += 1
                res = self._passes(params, data, costs, cutoff, internal_start, initial, idx)
                spec: StrategySpec = res["spec"]
                m = res["metrics"]
                all_sharpes.append(float(m.get("sharpe", 0.0)))
                score = float(res["train"].get("score", -1.0))
                results_by_id[spec.id] = res
                status = "CANDIDATE" if res["passed"] else "REJECTED_RESEARCH"
                self.db.upsert_strategy(
                    spec.id, spec.name, spec.family, spec.params, status, "research",
                    metrics={**trim_metrics(m), "score": score, "tested_variants": len(variants)},
                    checks=res["checks"], reason=res["reason"], score=score,
                )
                if best_score is None or score > best_score:
                    best_score, best_name = score, spec.name
                if res["passed"]:
                    candidates.append({**res, "id": spec.id, "name": spec.name, "family": spec.family})
                    fam_cands += 1
                self.db.add_signal("—", spec.id, None, "RESEARCH_" + ("PASS" if res["passed"] else "FAIL"),
                                   res["reason"], None, {"score": score, "family": spec.family})
            family_summary[family] = {"label": label, "tested": len(plist), "candidates": fam_cands,
                                      "best": best_name, "best_score": round(best_score or 0.0, 4)}
            self.event("info", f"Subagente {label}: {fam_cands} candidata(s) de {len(plist)} · mejor: {best_name}",
                       family_summary[family])

        self.db.kv_set("research", {
            "ts": iso(), "trials": len(variants), "candidates": len(candidates),
            "families": family_summary, "train_start": iso(cuts["start"]), "train_end": iso(cutoff),
            "test_start": iso(cutoff), "source": self.market.source,
        })
        self.db.kv_set("research_trials", {"sharpes": all_sharpes, "trials": len(variants), "ts": iso()})
        self.report(
            "idle",
            f"{len(candidates)} candidata(s) de {len(variants)} variantes superan las 7 pruebas",
            {"candidates": len(candidates), "trials": len(variants), "families": family_summary},
        )
        self.event("info", f"Investigación completada: {len(candidates)}/{len(variants)} candidatas")
        return {"candidates": len(candidates), "trials": len(variants), "families": family_summary,
                "candidate_ids": [c["id"] for c in candidates]}
