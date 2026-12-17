from __future__ import annotations

from datetime import timedelta

from ..metrics import compute_metrics
from ..paper import control_state, set_control
from ..util import day_start, iso, parse_iso, utcnow

from . import AGENT_DEFS, AGENT_ORDER
from .base import BaseAgent


def _usdt(value: float, signed: bool = False) -> str:
    return f"{value:+,.2f} USDT" if signed else f"{value:,.2f} USDT"


def _pct(value: float, signed: bool = True) -> str:
    return f"{value * 100:+.2f}%" if signed else f"{value * 100:.2f}%"


def _fmt_dt(value: str | None) -> str:
    dt = parse_iso(value)
    return dt.strftime("%d/%m %H:%M UTC") if dt else "—"


class ChiefAgent(BaseAgent):
    key = "chief"

    # ---------- narrativa ----------
    def _team_rows(self) -> list[dict]:
        rows = {r["agent"]: r for r in self.db.query("SELECT * FROM agent_state")}
        out = []
        for key in AGENT_ORDER:
            row = rows.get(key, {})
            meta = AGENT_DEFS[key]
            out.append({
                "key": key, "code": meta["code"], "name": meta["name"],
                "status": row.get("status", "idle"), "last_run": row.get("last_run"),
                "summary": row.get("summary", ""), "cadence": meta["cadence"],
            })
        return out

    def _team_table(self) -> str:
        lines = ["| Agente | Estado | Última ejecución | Resumen |", "|---|---|---|---|"]
        for r in self._team_rows():
            summary = (r["summary"] or "").replace("|", "/")[:110]
            lines.append(f"| {r['code']} · {r['name']} | {r['status']} | {_fmt_dt(r['last_run'])} | {summary} |")
        return "\n".join(lines)

    def _market_section(self, intel: dict) -> str:
        symbols = intel.get("symbols") or {}
        if not symbols:
            return "_Sin datos de mercado todavía._"
        lines = ["| Activo | Régimen | Vol. anual | Hurst | RSI | ADX | Funding |", "|---|---|---:|---:|---:|---:|---:|"]
        for sym, s in symbols.items():
            lines.append(
                f"| {sym.split('/')[0]} | {s.get('regime', '—')} | {s.get('volatility', 0) * 100:.1f}% | "
                f"{s.get('hurst', 0):.2f} | {s.get('rsi', 0):.1f} | {s.get('adx', 0):.1f} | "
                f"{s.get('funding', 0) * 100:+.4f}% |"
            )
        transitions = intel.get("transitions") or []
        extra = "\n\n**Transiciones detectadas:** " + "; ".join(transitions) if transitions else ""
        return "\n".join(lines) + extra

    def _vol_section(self, intel: dict) -> str:
        symbols = intel.get("symbols") or {}
        if not symbols:
            return "_Sin datos._"
        parts = []
        for sym, s in symbols.items():
            parts.append(f"- **{sym.split('/')[0]}**: volatilidad realizada {s.get('volatility', 0) * 100:.1f}% anual "
                         f"({s.get('volatility_regime', 'normal')}), ATR {s.get('atr_pct', 0) * 100:.2f}% por vela.")
        return "\n".join(parts)

    def _portfolio_section(self, portfolio: dict) -> str:
        allocations = portfolio.get("allocations") or []
        if not allocations:
            return "Ninguna estrategia aprobada. El sistema permanece en **NO TRADE**."
        lines = ["| Estrategia | Familia | Peso | Vol. OOS | Sharpe OOS | PnL OOS |", "|---|---|---:|---:|---:|---:|"]
        for a in allocations:
            lines.append(f"| {a['name']} | {a['family_label']} | {a['weight'] * 100:.1f}% | "
                         f"{a['volatility'] * 100:.1f}% | {a['sharpe_oos']:.2f} | {_usdt(a['net_profit_oos'], True)} |")
        removed = portfolio.get("removed") or []
        if removed:
            lines.append("")
            lines.append("**Exposiciones redundantes descartadas:** " + "; ".join(
                f"{r['name']} ≈ {r['correlated_with']} (ρ={r['correlation']:.2f})" for r in removed))
        lines.append("")
        lines.append(f"Volatilidad de cartera estimada {portfolio.get('portfolio_vol', 0) * 100:.1f}% · "
                     f"objetivo {portfolio.get('target_vol', 0) * 100:.0f}% · escala {portfolio.get('vol_scale', 0):.2f}")
        return "\n".join(lines)

    def _risk_section(self, risk: dict) -> str:
        limits = risk.get("limits") or {}
        lines = [
            f"- **Riesgo por operación:** máx. {limits.get('risk_per_trade', 0) * 100:.2f}% · el CRO calcula el tamaño según distancia al stop.",
            f"- **Pérdida diaria:** {risk.get('day_pnl_pct', 0) * 100:+.2f}% (límite -{limits.get('daily_loss_limit', 0) * 100:.1f}%).",
            f"- **Drawdown acumulado:** {risk.get('drawdown', 0) * 100:.2f}% (límite {limits.get('max_drawdown', 0) * 100:.1f}%).",
            f"- **Exposición total:** {risk.get('exposure', 0) * 100:.1f}% (máx. {limits.get('max_total_exposure', 0) * 100:.0f}%).",
            f"- **Operaciones hoy:** {risk.get('trades_today', 0)}/{limits.get('max_trades_per_day', 0)} · "
            f"posiciones {risk.get('open_positions', 0)}/{limits.get('max_positions', 0)}.",
            f"- **Pérdidas consecutivas:** {risk.get('consecutive_losses', 0)}/{limits.get('consecutive_loss_pause', 0)}.",
            f"- **Veto actual:** {'sí — ' + '; '.join(risk.get('blockers') or []) if risk.get('blockers') else 'no'}.",
        ]
        return "\n".join(lines)

    def _closed_trades(self) -> list[dict]:
        return self.db.query("SELECT * FROM trades WHERE status='CLOSED' ORDER BY exit_ts")

    def _metrics_snapshot(self, prices: dict[str, float] | None = None) -> dict:
        closed = self._closed_trades()
        eq_rows = self.db.query("SELECT ts, equity FROM equity ORDER BY id")
        curve = [(r["ts"], r["equity"]) for r in eq_rows]
        if prices is not None:
            snap = self.desk.account.snapshot(prices)
            curve.append((iso(), snap["equity"]))
        initial = float(self.desk.account.state["initial"])
        return compute_metrics(closed, curve, initial)

    def _day_stats(self, now) -> dict:
        start = iso(day_start(now))
        rows = self.db.query("SELECT * FROM trades WHERE status='CLOSED' AND exit_ts >= ? ORDER BY exit_ts", (start,))
        pnls = [float(r["pnl"] or 0) for r in rows]
        return {
            "trades": len(rows), "wins": sum(1 for p in pnls if p > 0), "losses": sum(1 for p in pnls if p <= 0),
            "pnl": sum(pnls), "fees": sum(float(r["fees"] or 0) for r in rows),
            "funding": sum(float(r["funding"] or 0) for r in rows),
            "slippage": sum(float(r["slippage"] or 0) for r in rows),
            "rows": rows, "start": start,
        }

    def _signals_section(self, now, limit: int = 12) -> str:
        since = iso(now - timedelta(hours=24))
        rows = self.db.query("SELECT * FROM signals WHERE ts >= ? AND status IN ('EXECUTED','VETOED','DUPLICATE','IGNORED') ORDER BY id DESC LIMIT ?", (since, limit))
        if not rows:
            return "Sin señales ejecutadas ni vetadas en las últimas 24 horas. El sistema solo opera cuando se cumplen todas las condiciones."
        lines = ["| Hora | Activo | Estrategia | Estado | Motivo |", "|---|---|---|---|---|"]
        for r in rows:
            strat = r.get("strategy_id") or "—"
            srow = self.db.one("SELECT name FROM strategies WHERE id=?", (strat,)) if strat != "—" else None
            name = srow["name"] if srow else "—"
            reason = (r.get("reason") or "").replace("|", "/")[:140]
            lines.append(f"| {_fmt_dt(r['ts'])} | {r['symbol'].split('/')[0]} | {name} | {r['status']} | {reason} |")
        return "\n".join(lines)

    def _strategies_rejected_section(self) -> str:
        rows = self.db.query("SELECT name, status, reason, family FROM strategies WHERE status LIKE 'REJECTED%' ORDER BY updated_at DESC")
        if not rows:
            return "No hay estrategias rechazadas registradas."
        lines = [f"**{len(rows)} estrategias descartadas** (no pasan el filtro de robustez):"]
        for r in rows[:10]:
            lines.append(f"- {r['name']} — {r['status']}: {(r['reason'] or '')[:140]}")
        if len(rows) > 10:
            lines.append(f"- … y {len(rows) - 10} más en el laboratorio de estrategias.")
        return "\n".join(lines)

    def _per_strategy_section(self, closed: list[dict]) -> str:
        buckets: dict[str, dict] = {}
        for t in closed:
            k = t.get("strategy_name") or t.get("strategy_id") or "—"
            b = buckets.setdefault(k, {"trades": 0, "pnl": 0.0, "wins": 0, "fees": 0.0})
            b["trades"] += 1
            b["pnl"] += float(t.get("pnl") or 0.0)
            b["wins"] += int(float(t.get("pnl") or 0.0) > 0)
            b["fees"] += float(t.get("fees") or 0.0)
        if not buckets:
            return "Todavía no hay operaciones cerradas."
        lines = ["| Estrategia | Ops | Acierto | PnL neto | Comisiones |", "|---|---:|---:|---:|---:|"]
        for k, b in sorted(buckets.items(), key=lambda kv: kv[1]["pnl"], reverse=True):
            lines.append(f"| {k} | {b['trades']} | {b['wins'] / b['trades'] * 100:.0f}% | {_usdt(b['pnl'], True)} | {b['fees']:.2f} USDT |")
        return "\n".join(lines)

    def _anomalies(self, risk: dict) -> list[str]:
        out: list[str] = []
        control = control_state(self.db)
        if control.get("kill"):
            out.append("KILL activo: nuevas operaciones bloqueadas")
        if control.get("paused"):
            out.append("Sistema en pausa")
        if risk.get("halt", {}).get("halted"):
            out.append("Halt de riesgo: " + str(risk["halt"].get("reason")))
        if risk.get("daily_used", 0) >= 1.0:
            out.append("Límite de pérdida diaria alcanzado")
        if risk.get("drawdown", 0) >= 0.5 * float(risk.get("limits", {}).get("max_drawdown", 0.1)):
            out.append("Drawdown por encima del 50% del límite")
        ms = self.market.market_status()
        if ms.get("source") == "synthetic":
            out.append("Datos sintéticos: mercado real no disponible")
        elif ms.get("source") == "mixed":
            out.append("Fuente de datos mixta (live + sintético)")
        if ms.get("last_error"):
            out.append(f"Último error de datos: {str(ms['last_error'])[:120]}")
        for a in self._team_rows():
            if a["status"] == "error":
                out.append(f"Agente {a['code']} en error: {(a['summary'] or '')[:120]}")
        return out

    # ---------- informes ----------
    def generate_report(self, kind: str, now=None) -> dict:
        now = now or utcnow()
        prices = self.desk.mark_prices()
        self.desk.account.roll_day(prices, now)
        account_snap = self.desk.account.snapshot(prices)
        risk = self.desk.cro.risk_snapshot(prices)
        intel = self.db.kv_get("intel") or {}
        portfolio = self.db.kv_get("portfolio") or {}
        research = self.db.kv_get("research") or {}
        validation = self.db.kv_get("validation") or {}
        metrics = self._metrics_snapshot(prices)
        day = self._day_stats(now)
        date_txt = now.strftime("%d/%m/%Y")
        initial = account_snap["initial"]
        equity = account_snap["equity"]
        pnl = equity - initial
        ret = pnl / initial if initial else 0.0
        kind_label = "mañana" if kind == "morning" else "noche"
        title = f"Informe de {kind_label} · {date_txt}"
        lines: list[str] = [f"# {title}", ""]
        lines.append(f"**Capital inicial:** {_usdt(initial)} · **Equity actual:** {_usdt(equity)} · "
                     f"**Beneficio/Pérdida:** {_usdt(pnl, True)} ({_pct(ret)})")
        lines.append("")

        if kind == "morning":
            lines.append("## Situación del mercado")
            lines.append(f"Régimen agregado: **{intel.get('label', 'sin datos')}**. Fuente de datos: **{intel.get('source', '—')}**.")
            lines.append("")
            lines.append(self._market_section(intel))
            lines.append("")
            lines.append("## Régimen de volatilidad")
            lines.append(self._vol_section(intel))
            lines.append("")
            lines.append("## Estrategias activas")
            lines.append(self._portfolio_section(portfolio))
            lines.append("")
            lines.append("## Riesgo disponible")
            lines.append(self._risk_section(risk))
            lines.append("")
            lines.append("## Oportunidades detectadas")
            if account_snap["positions"]:
                lines.append("Posiciones abiertas:")
                for p in account_snap["positions"]:
                    lines.append(f"- **{p['symbol'].split('/')[0]} {p['side']}** · entrada {p['entry_price']:.6g} · "
                                 f"mark {p['mark']:.6g} · stop {p['stop']:.6g} · PnL abierto {_usdt(p['unrealized'], True)} · "
                                 f"{p.get('strategy_name') or '—'}")
            else:
                lines.append("Sin posiciones abiertas. El sistema permanece selectivo y solo operará si aparece una señal válida.")
            lines.append("")
            lines.append(self._signals_section(now, limit=6))
            lines.append("")
            lines.append("## Estado del equipo")
            lines.append(self._team_table())
        else:
            lines.append("## Balance")
            lines.append(f"- **Balance actual (equity):** {_usdt(equity)}")
            lines.append(f"- **Beneficio/Pérdida total:** {_usdt(pnl, True)} ({_pct(ret)})")
            lines.append(f"- **Realizado:** {_usdt(account_snap['realized_pnl'], True)} · **No realizado:** {_usdt(account_snap['unrealized'], True)}")
            lines.append(f"- **Rentabilidad porcentual:** {_pct(ret)} · **Drawdown actual:** {_pct(account_snap['drawdown'], False)}")
            lines.append("")
            lines.append("## Operaciones de hoy")
            lines.append(f"- Operaciones cerradas: **{day['trades']}** · ganadoras {day['wins']} · perdedoras {day['losses']} · "
                         f"PnL neto {_usdt(day['pnl'], True)}")
            lines.append(f"- Comisiones {day['fees']:.4f} USDT · funding {day['funding']:+.4f} USDT · slippage {day['slippage']:.4f} USDT")
            lines.append("")
            lines.append("## Métricas acumuladas (después de costes)")
            lines.append(f"- **Net Profit:** {_usdt(metrics['net_profit'], True)} · **Net Return:** {_pct(metrics['net_return'])}")
            lines.append(f"- **Win Rate:** {metrics['win_rate'] * 100:.1f}% · **Expectancy:** {metrics['expectancy']:+.4f} USDT · "
                         f"**Profit Factor:** {metrics['profit_factor']:.2f}")
            lines.append(f"- **Sharpe:** {metrics['sharpe']:.2f} · **Sortino:** {metrics['sortino']:.2f} · **Calmar:** {metrics['calmar']:.2f}")
            lines.append(f"- **Max Drawdown:** {metrics['max_drawdown'] * 100:.2f}% · **Recovery Factor:** {metrics['recovery_factor']:.2f}")
            lines.append(f"- **Operaciones totales:** {metrics['trades']} · **Comisiones:** {metrics['total_fees']:.4f} USDT · "
                         f"**Funding:** {metrics['total_funding']:+.4f} USDT · **Slippage:** {metrics['total_slippage']:.4f} USDT")
            lines.append("")
            lines.append("## Resultados por estrategia")
            lines.append(self._per_strategy_section(self._closed_trades()))
            lines.append("")
            lines.append("## Estrategias descartadas")
            lines.append(self._strategies_rejected_section())
            lines.append("")
            lines.append("## Cambios y decisiones")
            lines.append(f"- Investigación: {research.get('trials', 0)} variantes probadas · {research.get('candidates', 0)} candidatas · fuente {research.get('source', '—')}.")
            lines.append(f"- Validación: {validation.get('approved', 0)} aprobadas · {validation.get('rejected', 0)} rechazadas.")
            transitions = intel.get("transitions") or []
            lines.append("- Cambios de régimen: " + ("; ".join(transitions) if transitions else "sin transiciones en el último análisis."))
            lines.append("")
            lines.append("### Por qué se ejecutó o descartó cada operación")
            lines.append(self._signals_section(now, limit=12))
            if day["rows"]:
                lines.append("")
                lines.append("**Operaciones cerradas hoy:**")
                for t in day["rows"]:
                    lines.append(f"- {t['symbol'].split('/')[0]} {t['side']} · {t.get('strategy_name') or '—'} · "
                                 f"PnL {_usdt(float(t['pnl'] or 0), True)} · salida `{t.get('reason_out')}` · "
                                 f"motivo de entrada: {(t.get('reason_in') or '')[:160]}")
            lines.append("")
            lines.append("## Estado del equipo")
            lines.append(self._team_table())
            anomalies = self._anomalies(risk)
            lines.append("")
            lines.append("## Riesgos detectados")
            lines.append("\n".join(f"- {a}" for a in anomalies) if anomalies else "- Ninguno. Todos los límites bajo control.")

        body = "\n".join(lines)
        rid = self.db.add_report(kind, title, body)
        self.event("info", f"Informe de {kind_label} generado", {"report_id": rid})
        return {"id": rid, "kind": kind, "title": title, "body": body, "ts": iso(now)}

    def _report_exists_today(self, kind: str, now) -> bool:
        prefix = now.date().isoformat()
        row = self.db.one("SELECT id FROM reports WHERE kind=? AND ts LIKE ? ORDER BY id DESC LIMIT 1", (kind, prefix + "%"))
        return bool(row)

    def run(self) -> dict:
        now = utcnow()
        prices = self.desk.mark_prices()
        risk = self.desk.cro.risk_snapshot(prices)
        anomalies = self._anomalies(risk)
        generated = []
        morning_h = int(self.cfg.reports.morning_utc)
        evening_h = int(self.cfg.reports.evening_utc)
        if now.hour >= morning_h and not self._report_exists_today("morning", now):
            self.report("working", "Redactando informe de mañana…")
            generated.append(self.generate_report("morning", now)["kind"])
        if now.hour >= evening_h and not self._report_exists_today("evening", now):
            self.report("working", "Redactando informe de noche…")
            generated.append(self.generate_report("evening", now)["kind"])
        control = control_state(self.db)
        snapshot = {
            "ts": iso(now), "anomalies": anomalies, "control": control, "generated": generated,
            "risk": {"drawdown": risk["drawdown"], "day_pnl_pct": risk["day_pnl_pct"],
                     "exposure": risk["exposure"], "blockers": risk["blockers"], "can_open": risk["can_open"]},
        }
        self.db.kv_set("chief", snapshot)
        if control.get("kill"):
            summary = "KILL activo · operaciones bloqueadas · " + ", ".join(anomalies[:2])
            self.report("halted", summary, snapshot)
        elif anomalies:
            summary = f"Equipo operativo con {len(anomalies)} incidencia(s): {anomalies[0]}"
            self.report("warning", summary, snapshot)
        else:
            summary = "Equipo operativo · 7 agentes supervisados · sin incidencias"
            self.report("idle", summary, snapshot)
        return snapshot

    # ---------- órdenes administrativas ----------
    def command(self, command: str, source: str = "ui", reason: str = "") -> dict:
        cmd = str(command or "").strip().upper()
        now = utcnow()
        prices = self.desk.mark_prices()
        tickers = self.desk.tickers
        if cmd in ("KILL", "STOP", "DETENER"):
            set_control(self.db, kill=True, paused=False, reason=reason or "Orden KILL recibida", source=source)
            closed = self.desk.account.close_all(prices, "KILL switch", tickers=tickers, now=now)
            self.db.add_command("KILL", source, "done", f"{len(closed)} posición(es) cerrada(s). {reason}")
            self.event("error", f"KILL ejecutado ({source}): {len(closed)} posición(es) cerrada(s), nuevas órdenes bloqueadas",
                       {"closed": len(closed), "reason": reason})
            self.report("halted", f"KILL activo · {len(closed)} posición(es) cerrada(s) · esperando RESUME explícito")
            self.desk._safe(self.desk.cro.run, "cro")
            return {"ok": True, "command": "KILL", "closed": len(closed),
                    "message": f"KILL ejecutado. {len(closed)} posición(es) cerrada(s). El sistema no abrirá nuevas operaciones hasta RESUME."}
        if cmd in ("PAUSE", "PAUSA"):
            set_control(self.db, paused=True, reason=reason or "Pausa administrativa", source=source)
            self.db.add_command("PAUSE", source, "done", reason)
            self.event("warn", f"Sistema en pausa ({source}). Las posiciones abiertas siguen gestionadas por sus stops.",
                       {"reason": reason})
            self.desk._safe(self.desk.cro.run, "cro")
            return {"ok": True, "command": "PAUSE", "closed": 0,
                    "message": "Pausa activada: no se abrirán nuevas operaciones. Stops y take-profits siguen activos."}
        if cmd in ("RESUME", "REANUDAR", "START"):
            prev = control_state(self.db)
            set_control(self.db, kill=False, paused=False, reason="", source=source)
            self.db.add_command("RESUME", source, "done", reason)
            halt = self.db.kv_get("risk_halt") or {}
            self.event("info", f"Sistema reanudado ({source})", {"had_kill": prev.get("kill"), "risk_halt": halt.get("halted")})
            msg = "Sistema reanudado. Se evaluarán nuevas señales en la próxima vela cerrada."
            if halt.get("halted"):
                msg += " Atención: el halt por drawdown sigue activo (" + str(halt.get("reason")) + ")."
            self.desk._safe(self.desk.cro.run, "cro")
            return {"ok": True, "command": "RESUME", "closed": 0, "message": msg, "risk_halt": halt}
        return {"ok": False, "command": cmd, "message": f"Comando no reconocido: {cmd}"}

    def ask(self, question: str, source: str = "ui") -> dict:
        q = (question or "").strip()
        low = q.lower()
        direct = {"kill": "KILL", "detener": "KILL", "detén todo": "KILL", "parar todo": "KILL",
                  "pause": "PAUSE", "pausa": "PAUSE", "pausar": "PAUSE",
                  "resume": "RESUME", "reanudar": "RESUME"}
        if low in direct:
            res = self.command(direct[low], source=source, reason="Orden administrativa desde consola")
            return {"answer": res["message"], "command": res}
        prices = self.desk.mark_prices()
        snap = self.desk.account.snapshot(prices)
        risk = self.desk.cro.risk_snapshot(prices)
        intel = self.db.kv_get("intel") or {}
        portfolio = self.db.kv_get("portfolio") or {}
        validation = self.db.kv_get("validation") or {}
        research = self.db.kv_get("research") or {}
        equity = snap["equity"]
        pnl = equity - snap["initial"]
        ret = pnl / snap["initial"] if snap["initial"] else 0.0
        allocs = portfolio.get("allocations") or []
        intents = {
            "estado": f"Equity {_usdt(equity)} ({_pct(ret)} desde el inicio). {len(snap['positions'])} posición(es) abierta(s). "
                      f"Régimen {intel.get('label', 'sin datos')}. {'Veto: ' + '; '.join(risk['blockers']) if risk['blockers'] else 'Riesgo bajo control.'}",
            "riesgo": f"Drawdown {risk['drawdown'] * 100:.2f}% (límite {risk['limits']['max_drawdown'] * 100:.1f}%), "
                      f"pérdida diaria {risk['day_pnl_pct'] * 100:+.2f}% (límite -{risk['limits']['daily_loss_limit'] * 100:.1f}%), "
                      f"exposición {risk['exposure'] * 100:.1f}%. {'Veto: ' + '; '.join(risk['blockers']) if risk['blockers'] else 'Sin bloqueos.'}",
            "posiciones": ("Posiciones abiertas: " + "; ".join(
                f"{p['symbol'].split('/')[0]} {p['side']} {p['qty']:g} @ {p['entry_price']:.6g} (PnL {p['unrealized']:+.2f} USDT)"
                for p in snap["positions"])) if snap["positions"] else "No hay posiciones abiertas.",
            "estrategias": (f"{len(allocs)} estrategia(s) activa(s): " + "; ".join(
                f"{a['name']} ({a['weight'] * 100:.0f}%)" for a in allocs)) if allocs else
                f"No hay estrategias activas. Investigación: {research.get('candidates', 0)} candidatas de {research.get('trials', 0)}; "
                f"validación: {validation.get('approved', 0)} aprobadas, {validation.get('rejected', 0)} rechazadas.",
            "mercado": f"Régimen agregado: {intel.get('label', 'sin datos')}. " + "; ".join(
                f"{s.split('/')[0]}: {v.get('regime')} RSI {v.get('rsi', 0):.0f} vol {v.get('volatility', 0) * 100:.0f}%"
                for s, v in (intel.get("symbols") or {}).items()),
            "operaciones": self._signals_section(utcnow(), limit=5).replace("\n", " "),
            "ayuda": "Puedes pedirme estado, riesgo, posiciones, estrategias, mercado u operaciones. Órdenes: KILL, PAUSE, RESUME. "
                     "Los informes completos están en el panel de informes.",
        }
        top_row = self.db.one(
            "SELECT name, reason, score FROM strategies WHERE status IN ('REJECTED_RESEARCH','REJECTED_VALIDATION') "
            "ORDER BY score DESC LIMIT 1"
        )
        top_reason = ""
        if top_row and top_row.get("reason"):
            top_reason = top_row["reason"][0].lower() + top_row["reason"][1:]
        families = research.get("families") or {}
        family_bits = "; ".join(
            f"{f.get('label', k)}: {f.get('candidates', 0)}/{f.get('tested', 0)} candidatas, mejor «{f.get('best', '—')}» ({f.get('best_score', 0):+.2f})"
            for k, f in families.items()
        )
        if allocs:
            no_trade_text = f"El sistema sí opera: {len(allocs)} estrategia(s) aprobada(s) con capital asignado."
        else:
            no_trade_text = (
                f"El sistema permanece en NO TRADE porque ninguna de las {research.get('trials', 0)} variantes investigadas superó las siete pruebas "
                f"de robustez; {validation.get('tested', 0)} llegaron al validador y {validation.get('approved', 0)} fueron aprobadas. "
                + (f"La más cercana fue «{top_row['name']}» (score {top_row['score']:+.2f}), pero {top_reason}. " if top_row else "")
                + "Sin estrategia aprobada, el CRO no tiene nada que autorizar y la ejecución no envía órdenes; el capital sigue en USDT."
            )
        intents["por_que_no_opera"] = no_trade_text
        intents["investigacion"] = (
            f"Investigación: {research.get('trials', 0)} variantes en {len(families)} familias, {research.get('candidates', 0)} candidatas. "
            + (f"Mejores por familia: {family_bits}. " if family_bits else "")
            + f"Validador: {validation.get('tested', 0)} revisadas, {validation.get('approved', 0)} aprobadas, {validation.get('rejected', 0)} rechazadas. "
            + (f"Mejor rechazada: «{top_row['name']}» — {top_reason}." if top_row else "")
        )
        matching = [
            ("por_que_no_opera", ("no opera", "no está operando", "no esta operando", "por qué no", "por que no",
                                  "no trade", "sin operar", "no abre", "no operar")),
            ("investigacion", ("investig", "rechaz", "variante", "candidat", "siete pruebas", "7 pruebas",
                               "por qué falla", "por que falla", "robustez")),
            ("riesgo", ("riesgo", "drawdown", "exposic", "pérdida", "perdida", "límite", "limite", "bloque", "cooldown")),
            ("posiciones", ("posicion", "posición", "abiert")),
            ("operaciones", ("operacion", "operación", "señal", "senal", "trade")),
            ("mercado", ("mercado", "régimen", "regimen", "btc", "eth", "aave", "arb", "tia", "volatilidad", "funding")),
            ("estrategias", ("estrategia", "cartera", "peso", "asignaci")),
            ("ayuda", ("ayuda", "ayúdame", "ayudame", "comando", "qué puedes", "que puedes", "informe")),
            ("estado", ("estado", "status", "resumen", "balance", "equity", "cómo va", "como va")),
        ]
        answer = None
        for key, words in matching:
            if any(w in low for w in words):
                answer = intents[key]
                break
        if answer is None:
            answer = intents["estado"] + " Pregúntame por riesgo, posiciones, estrategias, mercado, operaciones o ayuda."
        llm = getattr(self.desk, "llm", None)
        if llm is not None and llm.available():
            context = (
                f"Equity {equity:.2f} USDT, inicial {snap['initial']:.2f}, retorno {ret * 100:.2f}%, PnL {pnl:+.2f}. "
                f"Riesgo: dd {risk['drawdown'] * 100:.2f}%, día {risk['day_pnl_pct'] * 100:+.2f}%, exposición {risk['exposure'] * 100:.1f}%, "
                f"bloqueos {risk['blockers']}. Régimen {intel.get('label')}. Estrategias activas: {[a['name'] for a in allocs]}. "
                f"Posiciones: {snap['positions']}. Investigación: {research.get('trials', 0)} variantes, {research.get('candidates', 0)} candidatas; "
                f"validación {validation.get('approved', 0)} aprobadas. Respuesta base del sistema: {answer}"
            )
            reply = llm.answer(q, context)
            if reply:
                answer = reply
        self.db.add_command("ASK", source, "done", q[:200])
        return {"answer": answer}
