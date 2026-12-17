from __future__ import annotations

import os
import threading
import time
import traceback

import pandas as pd

from .agents import AGENT_ORDER
from .agents.chief import ChiefAgent
from .agents.cro import RiskAgent
from .agents.execution import ExecutionAgent
from .agents.intel import IntelAgent
from .agents.portfolio import PortfolioAgent
from .agents.research import ResearchAgent, trim_metrics
from .agents.validator import ValidatorAgent
from .config import data_dir, load_config, logs_dir
from .db import Database
from .llm import GrokClient
from .marketdata import MarketData
from .metrics import compute_metrics
from .paper import PaperAccount, control_state, replay_portfolio
from .strategy import StrategySpec
from .util import iso, jload, redact, utcnow

VERSION = "1.0.0"


def _downsample(rows: list[dict], max_points: int = 420) -> list[dict]:
    if len(rows) <= max_points:
        return rows
    step = len(rows) / float(max_points)
    idx = sorted({int(i * step) for i in range(max_points)} | {len(rows) - 1})
    return [rows[i] for i in idx]


class Desk:
    def __init__(self, cfg=None):
        self.cfg = cfg or load_config()
        self.data_path = data_dir(self.cfg)
        self.log_path = logs_dir(self.cfg)
        self.db = Database(self.data_path / "grokquant.db")
        self.market = MarketData(self.cfg, self.db)
        self.account = PaperAccount(self.cfg, self.db, self.market, origin="live")
        self.llm = GrokClient(self.cfg)
        self.intel = IntelAgent(self)
        self.research = ResearchAgent(self)
        self.validator = ValidatorAgent(self)
        self.portfolio = PortfolioAgent(self)
        self.cro = RiskAgent(self)
        self.execution = ExecutionAgent(self)
        self.chief = ChiefAgent(self)
        self.agents = {
            "chief": self.chief, "intel": self.intel, "research": self.research,
            "validator": self.validator, "portfolio": self.portfolio, "cro": self.cro,
            "execution": self.execution,
        }
        self.tickers: dict[str, dict] = {}
        self._tickers_at = 0.0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.RLock()
        self._state_cache: tuple[float, dict] | None = None
        self._last = {"intel": 0.0, "portfolio": 0.0}
        self.booted = False
        self.boot_error: str | None = None
        self._boot_lock = threading.RLock()

    # ---------- logging ----------
    def event(self, agent: str, level: str, message: str, payload: dict | None = None) -> None:
        self.db.event(agent, level, redact(message), payload)

    def _log_file(self, text: str) -> None:
        try:
            p = self.log_path / "desk.log"
            with p.open("a", encoding="utf-8") as fh:
                fh.write(f"{iso()} {redact(text)}\n")
        except OSError:
            pass

    def _safe(self, fn, label: str, *args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except Exception as exc:
            tb = traceback.format_exc()
            msg = redact(f"{label}: {type(exc).__name__}: {exc}")
            self.event("system", "error", msg, {"trace": tb[-1500:]})
            self._log_file(msg + "\n" + tb)
            agent = getattr(self, label, None)
            if agent is not None and hasattr(agent, "report"):
                try:
                    agent.report("error", msg[:300])
                except Exception:
                    pass
            return None

    # ---------- prices ----------
    def refresh_tickers(self, force: bool = True) -> dict[str, dict]:
        try:
            self.tickers = self.market.refresh_tickers(force=force)
            self._tickers_at = time.time()
        except Exception as exc:
            self.event("market_data", "warn", f"No se pudieron actualizar tickers: {type(exc).__name__}: {exc}")
        return self.tickers

    def mark_prices(self, refresh: bool = False) -> dict[str, float]:
        if refresh or not self.tickers:
            self.refresh_tickers(force=refresh)
        return {sym: float(t.get("last") or 0.0) for sym, t in self.tickers.items() if t.get("last")}

    def atr_map(self) -> dict[str, float]:
        out: dict[str, float] = {}
        for sym in self.cfg.data.symbols:
            try:
                df = self.market.get_enriched(sym, "15m", limit=120, closed_only=True)
                if len(df) and df["atr"].notna().any():
                    out[sym] = float(df["atr"].iloc[-1])
            except Exception:
                continue
        return out

    # ---------- research cycle ----------
    def run_research_cycle(self) -> dict:
        with self._boot_lock:
            r = self._safe(self.research.run, "research") or {"candidates": 0, "trials": 0}
            v = self._safe(self.validator.run, "validator") or {"approved": 0, "rejected": 0, "tested": 0}
            p = self._safe(self.portfolio.run, "portfolio") or {}
            self._last["portfolio"] = time.time()
            self.db.kv_set("last_research_date", utcnow().date().isoformat())
            return {"research": r, "validation": v, "portfolio": p}

    # ---------- warmup ----------
    def _warmup(self) -> dict:
        now = utcnow()
        portfolio = self.db.kv_get("portfolio") or {}
        allocations = portfolio.get("allocations") or []
        warmup_days = int(self.cfg.desk.warmup_days)
        info = {"ts": iso(now), "start_ts": iso(now), "end_ts": iso(now), "trades": 0,
                "final_equity": float(self.account.state["realized"]), "origin": "warmup"}
        if not allocations or not self.cfg.desk.warmup_enabled:
            reason = "sin estrategias aprobadas" if not allocations else "warmup desactivado en configuración"
            self.db.kv_set("warmup", info)
            self.db.kv_set("warmup_done", 1)
            self.event("chief", "info", f"Sin replay de calentamiento ({reason})")
            return info
        top = allocations[0]
        row = self.db.one("SELECT * FROM strategies WHERE id=?", (top["strategy_id"],))
        if not row:
            self.db.kv_set("warmup_done", 1)
            return info
        spec = StrategySpec.from_params(jload(row["params"], {}) or {})
        data: dict[str, object] = {}
        limit = int(self.cfg.data.history_days) * 96
        for sym in self.cfg.data.symbols:
            df = self.market.get_ohlcv(sym, "15m", limit=limit, closed_only=True)
            if len(df) >= 200:
                data[sym] = df
        start_ts = pd.Timestamp(now) - pd.Timedelta(days=warmup_days)
        strategy_map = {sym: {"id": spec.id, "name": spec.name, "family": spec.family, "params": spec.params}
                        for sym in data}
        self.event("chief", "info", f"Ejecutando replay de calentamiento ({warmup_days} días) con {spec.name}…")
        res = replay_portfolio(data, strategy_map, self.cfg, start_ts=start_ts,
                               initial=float(self.cfg.desk.capital), origin="warmup")
        intel = self.db.kv_get("intel") or {}
        overall = intel.get("overall", "lateral")
        source = self.market.source
        for t in res["trades"]:
            t["meta"] = t.get("meta") or {}
            t["meta"]["warmup"] = True
            try:
                self.db.insert_trade(t)
            except Exception:
                pass
        peak = float(res["peak"])
        last = float(self.cfg.desk.capital)
        rows = res.get("equity_curve") or []
        for ts, eq in rows:
            drawdown = (peak - eq) / peak if peak > 0 else 0.0
            self.db.add_equity(eq, eq, 0.0, eq, drawdown, 0.0, overall, source, "warmup", ts=ts)
            last = eq
        state = self.account.state
        state["initial"] = float(self.cfg.desk.capital)
        state["realized"] = float(res["final_equity"])
        state["peak"] = max(peak, float(res["peak"]))
        state["start_ts"] = iso(start_ts)
        state["day"] = now.date().isoformat()
        state["day_start_equity"] = float(res["final_equity"])
        state["day_trades"] = 0
        state["consecutive_losses"] = 0
        state["cooldown_until"] = None
        self.account._save_state()
        info = {"ts": iso(now), "start_ts": iso(start_ts), "end_ts": iso(now), "trades": len(res["trades"]),
                "final_equity": round(float(res["final_equity"]), 4), "peak": round(peak, 4), "origin": "warmup",
                "strategy": spec.name, "note": "Replay histórico de calentamiento; no es una validación fuera de muestra."}
        self.db.kv_set("warmup", info)
        self.db.kv_set("warmup_done", 1)
        self.event("chief", "info",
                   f"Replay de calentamiento completado: {len(res['trades'])} operaciones, equity {res['final_equity']:.2f} USDT",
                   info)
        return info

    # ---------- boot ----------
    def boot(self) -> None:
        self._boot_lock.acquire()
        try:
            if self.booted:
                return
            if self.llm.enabled_but_missing_key():
                self.event("chief", "warn", "XAI_API_KEY no está definida con provider=xai: los agentes funcionan en modo determinista local.")
            self.event("system", "info", f"GROK QUANT v{VERSION} arrancando · datos: {self.market.source} · "
                                         f"capital simulado {self.cfg.desk.capital} USDT")
            self._safe(self.intel.run, "intel")
            self._last["intel"] = time.time()
            has_strategies = bool(self.db.one("SELECT id FROM strategies LIMIT 1"))
            if not has_strategies and self.cfg.research.enabled:
                self.run_research_cycle()
            else:
                self._safe(self.portfolio.run, "portfolio")
                self._last["portfolio"] = time.time()
            if not self.db.kv_get("warmup_done"):
                self._safe(self._warmup, "chief")
            self.refresh_tickers(force=True)
            self._safe(self.cro.run, "cro")
            self._safe(self.chief.run, "chief")
            if not self.db.one("SELECT id FROM reports LIMIT 1"):
                self._safe(lambda: self.chief.generate_report("morning"), "chief")
                self._safe(lambda: self.chief.generate_report("evening"), "chief")
            self.db.kv_set("initialized", {"ts": iso(), "pid": os.getpid(), "version": VERSION})
            self._snapshot_equity(self.mark_prices())
            self.booted = True
            self.boot_error = None
            self.event("system", "info", "Sistema operativo: 7 agentes, paper trading 24/7")
        except Exception as exc:
            self.boot_error = redact(f"{type(exc).__name__}: {exc}")
            self._log_file("BOOT ERROR " + traceback.format_exc())
            self.event("system", "error", f"Error de arranque: {self.boot_error}")
        finally:
            self._boot_lock.release()

    # ---------- cycle ----------
    def _snapshot_equity(self, prices: dict[str, float]) -> dict:
        intel = self.db.kv_get("intel") or {}
        snap = self.account.record_equity(prices, intel.get("overall", "lateral"), self.market.source, origin="live")
        return snap

    def cycle(self) -> dict:
        if not self.booted:
            return {"booted": False}
        now = utcnow()
        self.refresh_tickers(force=True)
        prices = self.mark_prices()
        atrs = self.atr_map()
        closed = self.account.update(prices, tickers=self.tickers, atrs=atrs, now=now)
        if closed:
            self.event("execution", "info", f"{len(closed)} posición(es) cerrada(s) por gestión de salida")
        exec_res = self._safe(self.execution.run, "execution", prices, self.tickers) or {}
        self._safe(self.cro.run, "cro")
        self._snapshot_equity(prices)

        now_ts = time.time()
        if now_ts - self._last.get("intel", 0) >= 3600:
            self._safe(self.intel.run, "intel")
            self._last["intel"] = time.time()
        if now_ts - self._last.get("portfolio", 0) >= 900:
            self._safe(self.portfolio.run, "portfolio")
            self._last["portfolio"] = time.time()
        if self.cfg.research.enabled:
            today = now.date().isoformat()
            if now.hour >= int(self.cfg.research.hour_utc) and self.db.kv_get("last_research_date") != today:
                self.event("chief", "info", "Ventana nocturna de investigación iniciada")
                self.run_research_cycle()
        self._safe(self.chief.run, "chief")
        self._backup_if_needed(now)
        self._state_cache = None
        return {"booted": True, "execution": exec_res, "closed": len(closed), "ts": iso(now)}

    def _backup_if_needed(self, now) -> None:
        today = now.date().isoformat()
        if self.db.kv_get("last_backup_date") == today:
            return
        try:
            backups = self.data_path / "backups"
            path = self.db.backup(backups)
            self.db.kv_set("last_backup_date", today)
            files = sorted(backups.glob("grokquant-*.db"))
            for old in files[:-7]:
                old.unlink(missing_ok=True)
            self._prune(now)
            self.event("system", "info", f"Copia de seguridad creada: {path.name}")
        except Exception as exc:
            self.event("system", "warn", f"No se pudo crear la copia de seguridad: {type(exc).__name__}: {exc}")

    def _prune(self, now) -> None:
        cutoff_equity = (pd.Timestamp(now) - pd.Timedelta(days=45)).isoformat()
        cutoff_events = (pd.Timestamp(now) - pd.Timedelta(days=60)).isoformat()
        cutoff_signals = (pd.Timestamp(now) - pd.Timedelta(days=30)).isoformat()
        try:
            self.db.execute("DELETE FROM equity WHERE origin != 'warmup' AND ts < ?", (cutoff_equity,))
            self.db.execute("DELETE FROM agent_events WHERE ts < ?", (cutoff_events,))
            self.db.execute("DELETE FROM signals WHERE ts < ?", (cutoff_signals,))
        except Exception as exc:
            self.event("system", "warn", f"No se pudo podar el histórico: {type(exc).__name__}: {exc}")

    # ---------- thread control ----------
    def _run(self) -> None:
        self.boot()
        interval = max(5.0, float(self.cfg.desk.loop_seconds))
        while not self._stop.is_set():
            if self.booted:
                try:
                    self.cycle()
                except Exception as exc:
                    msg = redact(f"cycle: {type(exc).__name__}: {exc}")
                    self._log_file(msg + "\n" + traceback.format_exc())
                    self.event("system", "error", msg)
            self._stop.wait(interval)

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="gq-desk", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=10)

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    # ---------- API state ----------
    def _cached_prices(self) -> dict[str, float]:
        if not self.tickers and (self.booted or not self.running):
            self.refresh_tickers(force=False)
        return {sym: float(t.get("last") or 0.0) for sym, t in self.tickers.items() if t.get("last")}

    def state(self) -> dict:
        now_ts = time.time()
        if self._state_cache and now_ts - self._state_cache[0] < 1.0:
            return self._state_cache[1]
        prices = self._cached_prices()
        snap = self.account.snapshot(prices)
        closed = self.db.query("SELECT * FROM trades WHERE status='CLOSED' ORDER BY exit_ts")
        open_rows = self.db.query("SELECT * FROM trades WHERE status='OPEN' ORDER BY id DESC")
        eq_rows = self.db.query("SELECT ts, equity, drawdown, origin, regime FROM equity ORDER BY id")
        curve_for_metrics = [(r["ts"], r["equity"]) for r in eq_rows]
        # limitar el cálculo de métricas a una ventana razonable
        if len(curve_for_metrics) > 6000:
            curve_for_metrics = curve_for_metrics[-6000:]
        initial = float(self.account.state["initial"])
        metrics = compute_metrics(closed, curve_for_metrics, initial)
        metrics_light = trim_metrics(metrics)
        intel = self.db.kv_get("intel") or {}
        portfolio = self.db.kv_get("portfolio") or {}
        research = self.db.kv_get("research") or {}
        validation = self.db.kv_get("validation") or {}
        control = control_state(self.db)
        risk = self.db.kv_get("risk") or {}
        if not risk or risk.get("ts") is None:
            risk = self.cro.risk_snapshot(prices)
        chief = self.db.kv_get("chief") or {}
        warmup = self.db.kv_get("warmup") or {}
        agents = [self.agents[k].snapshot() for k in AGENT_ORDER]
        for a in agents:
            if a.get("meta"):
                try:
                    a["meta"] = jload(a["meta"], {})
                except Exception:
                    pass
        strategies_rows = self.db.query(
            "SELECT id,name,family,params,metrics,validation,checks,status,stage,reason,score,updated_at "
            "FROM strategies ORDER BY score DESC"
        )
        strategies = []
        for r in strategies_rows:
            m = jload(r.get("metrics"), {}) or {}
            v = jload(r.get("validation"), {}) or {}
            strategies.append({
                "id": r["id"], "name": r["name"], "family": r["family"], "family_label": _family_label(r["family"]),
                "status": r["status"], "stage": r["stage"], "reason": r["reason"], "score": round(float(r["score"] or 0), 4),
                "updated_at": r["updated_at"],
                "metrics": {"net_profit": m.get("net_profit"), "net_return": m.get("net_return"), "sharpe": m.get("sharpe"),
                            "profit_factor": m.get("profit_factor"), "max_drawdown": m.get("max_drawdown"),
                            "trades": m.get("trades"), "win_rate": m.get("win_rate"), "monthly_consistency": m.get("monthly_consistency")},
                "checks": jload(r.get("checks"), {}) or {},
                "validation": {"metrics": (v.get("metrics") or {}), "checks": v.get("checks") or {},
                               "deflated_sharpe": v.get("deflated_sharpe"), "oos_start": v.get("oos_start"),
                               "verdict": v.get("verdict")},
                "params": {k: v2 for k, v2 in (jload(r.get("params"), {}) or {}).items() if k != "name"},
            })
        events = self.db.query("SELECT ts, agent, level, message FROM agent_events ORDER BY id DESC LIMIT 45")
        signals = self.db.query("SELECT ts, symbol, strategy_id, side, status, reason, price FROM signals ORDER BY id DESC LIMIT 40")
        trades = self.db.query(
            "SELECT id, strategy_name, symbol, side, qty, entry_price, exit_price, entry_ts, exit_ts, pnl, pnl_pct, "
            "fees, funding, slippage, reason_in, reason_out, status, origin, regime, stop, take_profit "
            "FROM trades ORDER BY COALESCE(exit_ts, entry_ts) DESC LIMIT 80"
        )
        reports = self.db.query("SELECT id, ts, kind, title FROM reports ORDER BY id DESC LIMIT 12")
        equity_light = _downsample([{"ts": r["ts"], "equity": r["equity"], "drawdown": r["drawdown"],
                                     "origin": r["origin"], "regime": r["regime"]} for r in eq_rows], 420)
        counts = {
            "strategies": len(strategies),
            "approved": sum(1 for s in strategies if s["status"] == "APPROVED"),
            "rejected": sum(1 for s in strategies if s["status"].startswith("REJECTED")),
            "candidates": sum(1 for s in strategies if s["status"] == "CANDIDATE"),
            "trades": len(closed),
        }
        market_status = self.market.market_status()
        state = {
            "meta": {
                "version": VERSION, "ts": iso(), "booted": self.booted, "boot_error": self.boot_error,
                "running": self.running, "paper": True, "capital": initial, "quote": str(self.cfg.desk.quote),
                "loop_seconds": float(self.cfg.desk.loop_seconds), "symbols": list(self.cfg.data.symbols),
                "market": market_status, "llm": {"available": self.llm.available(), "model": self.llm.model,
                                                 "provider": self.llm.provider, "local": not self.llm.needs_key},
                "source": market_status.get("source"),
            },
            "account": snap,
            "metrics": metrics_light,
            "equity": equity_light,
            "intel": intel,
            "portfolio": portfolio,
            "research": research,
            "validation": {k: v for k, v in (validation or {}).items() if k != "verdicts"},
            "risk": risk,
            "control": control,
            "chief": chief,
            "warmup": warmup,
            "agents": agents,
            "strategies": strategies,
            "events": events,
            "signals": signals,
            "trades": trades,
            "open_positions": snap["positions"],
            "reports": reports,
            "counts": counts,
        }
        self._state_cache = (now_ts, state)
        return state

    def market_chart(self, base: str, limit: int = 180) -> dict:
        wanted = base.upper()
        symbol = next((s for s in self.cfg.data.symbols if s.split("/")[0].upper() == wanted), None)
        if not symbol:
            return {"error": "símbolo desconocido"}
        df = self.market.get_enriched(symbol, "15m", limit=limit, closed_only=True)
        candles = []
        for ts, row in df.iterrows():
            candles.append({
                "ts": iso(ts.to_pydatetime()), "o": round(float(row["open"]), 8), "h": round(float(row["high"]), 8),
                "l": round(float(row["low"]), 8), "c": round(float(row["close"]), 8), "v": round(float(row["volume"]), 4),
                "ema_fast": round(float(row["ema_fast"]), 8) if row["ema_fast"] == row["ema_fast"] else None,
                "ema_slow": round(float(row["ema_slow"]), 8) if row["ema_slow"] == row["ema_slow"] else None,
            })
        intel = (self.db.kv_get("intel") or {}).get("symbols", {}).get(symbol, {})
        return {"symbol": symbol, "base": wanted, "candles": candles, "intel": intel,
                "source": self.market.source_of(symbol)}

    def report(self, report_id: int) -> dict | None:
        return self.db.one("SELECT id, ts, kind, title, body FROM reports WHERE id=?", (report_id,))

    def command(self, cmd: str, source: str = "ui", reason: str = "") -> dict:
        self._state_cache = None
        return self.chief.command(cmd, source=source, reason=reason)

    def ask(self, question: str, source: str = "ui") -> dict:
        self._state_cache = None
        return self.chief.ask(question, source=source)


def _family_label(family: str) -> str:
    from .strategy import FAMILY_LABELS
    return FAMILY_LABELS.get(family, family)
