from __future__ import annotations

import math

import numpy as np
import pandas as pd

from ..strategy import FAMILY_LABELS, StrategySpec
from ..util import iso, jload

from .base import BaseAgent


def _cap_weights(weights: dict[str, float], cap: float) -> dict[str, float]:
    if not weights:
        return {}
    total = sum(max(0.0, v) for v in weights.values())
    if total <= 0:
        n = len(weights)
        return {k: 1.0 / n for k in weights}
    w = {k: max(0.0, v) / total for k, v in weights.items()}
    for _ in range(20):
        over = {k: v for k, v in w.items() if v > cap + 1e-12}
        if not over:
            break
        excess = sum(v - cap for v in over.values())
        for k in over:
            w[k] = cap
        rest = {k: v for k, v in w.items() if v < cap - 1e-12}
        rest_total = sum(rest.values())
        if rest_total <= 0:
            break
        for k in rest:
            w[k] += excess * rest[k] / rest_total
    s = sum(w.values())
    return {k: v / s for k, v in w.items()} if s > 0 else {}


class PortfolioAgent(BaseAgent):
    key = "portfolio"

    def run(self) -> dict:
        self.report("working", "Eliminando exposiciones redundantes y calculando pesos…")
        rows = self.db.query(
            "SELECT * FROM strategies WHERE status='APPROVED' ORDER BY score DESC, updated_at DESC"
        )
        pc = self.cfg.portfolio
        if not rows:
            plan = {
                "ts": iso(), "allocations": [], "removed": [], "correlations": {},
                "portfolio_vol": 0.0, "target_vol": float(pc.target_vol), "vol_scale": 0.0,
                "note": "Sin estrategias aprobadas: el sistema permanece en NO TRADE.",
            }
            self.db.kv_set("portfolio", plan)
            self.report("idle", "Sin estrategias aprobadas · NO TRADE", {"allocations": 0})
            self.event("info", "Cartera vacía: ninguna estrategia ha superado la validación")
            return plan

        items = []
        for row in rows:
            params = jload(row.get("params"), {}) or {}
            spec = StrategySpec.from_params(params)
            validation = jload(row.get("validation"), {}) or {}
            vm = validation.get("metrics", {})
            daily = validation.get("daily_returns", {}) or {}
            vol = float(np.std(list(daily.values()), ddof=0) * math.sqrt(365)) if len(daily) >= 3 else 0.25
            items.append({
                "id": row["id"], "name": row["name"], "family": row["family"],
                "family_label": FAMILY_LABELS.get(row["family"], row["family"]),
                "params": spec.params, "spec": spec,
                "sharpe": float(vm.get("sharpe", 0.0) or 0.0), "net_profit": float(vm.get("net_profit", 0.0) or 0.0),
                "profit_factor": float(vm.get("profit_factor", 0.0) or 0.0),
                "max_drawdown": float(vm.get("max_drawdown", 0.0) or 0.0),
                "volatility": max(vol, 0.02), "daily": daily,
            })

        items.sort(key=lambda x: (x["sharpe"], x["net_profit"]), reverse=True)
        # correlaciones entre retornos diarios fuera de muestra
        date_series = {it["id"]: pd.Series(it["daily"], dtype=float) for it in items if it["daily"]}
        corr_matrix: dict[str, dict[str, float]] = {}
        for it in items:
            corr_matrix[it["id"]] = {}
            for other in items:
                if it["id"] == other["id"]:
                    corr_matrix[it["id"]][other["id"]] = 1.0
                    continue
                a, b = date_series.get(it["id"]), date_series.get(other["id"])
                if a is None or b is None:
                    corr_matrix[it["id"]][other["id"]] = 0.0
                    continue
                df = pd.concat([a, b], axis=1, join="inner").dropna()
                corr_matrix[it["id"]][other["id"]] = round(float(df.iloc[:, 0].corr(df.iloc[:, 1])), 4) if len(df) >= 4 else 0.0

        kept: list[dict] = []
        removed: list[dict] = []
        for it in items:
            redundant_with = None
            for k in kept:
                c = corr_matrix[it["id"]].get(k["id"], 0.0)
                if abs(c) >= float(pc.max_correlation):
                    redundant_with = (k, c)
                    break
            if redundant_with is not None:
                removed.append({
                    "id": it["id"], "name": it["name"], "correlated_with": redundant_with[0]["name"],
                    "correlation": redundant_with[1], "reason": "Exposición redundante (correlación ≥ umbral)",
                })
                self.event("info", f"Exposición duplicada descartada: {it['name']} ≈ {redundant_with[0]['name']} (ρ={redundant_with[1]:.2f})")
            else:
                kept.append(it)

        raw_weights = {it["id"]: 1.0 / it["volatility"] for it in kept}
        weights = _cap_weights(raw_weights, float(pc.max_strategy_weight))
        w_vec = np.array([weights[it["id"]] for it in kept], dtype=float)
        vols = np.array([it["volatility"] for it in kept], dtype=float)
        corr_ids = [it["id"] for it in kept]
        corr = np.array([[corr_matrix[a].get(b, 0.0) for b in corr_ids] for a in corr_ids], dtype=float)
        cov = corr * np.outer(vols, vols)
        port_vol = float(np.sqrt(max(0.0, w_vec @ cov @ w_vec)))
        vol_scale = min(1.0, float(pc.target_vol) / port_vol) if port_vol > 0 else 1.0
        allocations = []
        for it in kept:
            allocations.append({
                "strategy_id": it["id"], "name": it["name"], "family": it["family"],
                "family_label": it["family_label"], "weight": round(weights[it["id"]], 6),
                "effective_weight": round(weights[it["id"]] * vol_scale, 6),
                "volatility": round(it["volatility"], 4), "sharpe_oos": round(it["sharpe"], 4),
                "net_profit_oos": round(it["net_profit"], 4), "profit_factor": round(it["profit_factor"], 4),
                "max_drawdown_oos": round(it["max_drawdown"], 4),
            })
        n_alloc = len(allocations)
        for a in allocations:
            a["risk_multiplier"] = round(min(1.0, a["weight"] * n_alloc), 4)
        symbol_exposure = {}
        n_symbols = max(1, len(self.cfg.data.symbols))
        for sym in self.cfg.data.symbols:
            symbol_exposure[sym] = round(sum(a["weight"] for a in allocations) / n_symbols, 4)
        plan = {
            "ts": iso(), "allocations": allocations, "removed": removed,
            "correlations": {k: {kk: vv for kk, vv in v.items() if kk in [i["id"] for i in kept]} for k, v in corr_matrix.items() if k in [i["id"] for i in kept]},
            "strategy_correlations": corr_matrix, "portfolio_vol": round(port_vol, 4),
            "target_vol": float(pc.target_vol), "vol_scale": round(vol_scale, 4),
            "symbol_exposure": symbol_exposure, "note": "Pesos relativos; el CRO aplica los límites finales.",
        }
        self.db.kv_set("portfolio", plan)
        self.report(
            "idle",
            f"{n_alloc} estrategia(s) activa(s) · {len(removed)} redundante(s) · vol. cartera {port_vol * 100:.1f}%",
            {"allocations": n_alloc, "removed": len(removed), "vol": port_vol},
        )
        self.event("info", f"Cartera actualizada: {n_alloc} estrategias, {len(removed)} descartadas por correlación")
        return plan
