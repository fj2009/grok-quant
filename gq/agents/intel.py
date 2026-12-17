from __future__ import annotations

from ..indicators import correlation_matrix
from ..regime import FAMILY_BY_REGIME, REGIME_LABELS, analyze_symbol, overall_regime
from ..util import iso, jdump, utcnow

from .base import BaseAgent


class IntelAgent(BaseAgent):
    key = "intel"

    def run(self) -> dict:
        self.report("working", "Analizando régimen, volatilidad y correlaciones…")
        previous = self.db.kv_get("intel") or {}
        prev_symbols = previous.get("symbols") or {}
        tickers = self.market.refresh_tickers(force=True)
        results: dict[str, dict] = {}
        closes: dict[str, object] = {}
        transitions: list[str] = []
        now = utcnow()
        for sym in self.cfg.data.symbols:
            df = self.market.get_enriched(sym, "15m", limit=1500, closed_only=True)
            if len(df) < 60:
                self.event("warn", f"{sym}: histórico insuficiente para análisis")
                continue
            prev_regime = (prev_symbols.get(sym) or {}).get("regime")
            funding = self.market.funding_rate(sym)
            oi = self.market.open_interest(sym)
            spread = (tickers.get(sym) or {}).get("spread_bps")
            item = analyze_symbol(
                df, sym, funding=funding, open_interest=oi, spread_bps=spread, prev_regime=prev_regime,
                source=self.market.source_of(sym),
            )
            results[sym] = item
            closes[sym] = df["close"]
            self.db.execute(
                "INSERT INTO intel(ts,symbol,source,close,change_15m,change_24h,trend,regime,volatility,hurst,rsi,"
                "macd,atr,adx,vol_ratio,funding,open_interest,spread,meta) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (iso(now), sym, item.get("source"), item["close"], item["change_15m"], item["change_24h"],
                 item["trend"], item["regime"], item["volatility"], item["hurst"], item["rsi"], item["macd_hist"],
                 item["atr"], item["adx"], item["vol_ratio"], item["funding"], item.get("open_interest"),
                 item.get("spread_bps"), jdump({"volatility_regime": item["volatility_regime"],
                                                "families": item.get("families", [])})),
            )
            if item["transition"]:
                transitions.append(f"{sym}: {prev_regime} → {item['regime']}")
                self.event("info", f"Transición de régimen en {sym}: {prev_regime} → {item['regime']}",
                           {"symbol": sym, "from": prev_regime, "to": item["regime"]})
        corr = correlation_matrix(closes, lookback=500) if len(closes) >= 2 else {}
        overall = overall_regime(results)
        snapshot = {
            "ts": iso(now), "overall": overall, "label": REGIME_LABELS.get(overall, overall),
            "families": FAMILY_BY_REGIME.get(overall, []), "symbols": results,
            "correlations": corr, "transitions": transitions, "source": self.market.source,
            "summary": previous.get("summary"),
        }
        self.db.kv_set("intel", snapshot)
        parts = []
        for s, v in list(results.items())[:3]:
            parts.append(f"{s.split('/')[0]} {REGIME_LABELS.get(v.get('regime'), '')} RSI {v.get('rsi', 0):.0f}")
        summary = f"Régimen {REGIME_LABELS.get(overall, overall).lower()} · " + " · ".join(parts)
        self.report("idle", summary, {"regime": overall, "transitions": transitions, "source": self.market.source})
        self.event("info", f"Informe de mercado publicado: régimen {overall}", {"regime": overall, "transitions": transitions})
        snapshot["summary"] = summary
        return snapshot
