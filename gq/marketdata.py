from __future__ import annotations

import hashlib
import time
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

from .indicators import enrich
from .util import base_symbol, dt_to_ms, iso, ms_to_dt, utcnow

TF_MS = {"1m": 60_000, "5m": 300_000, "15m": 900_000, "1h": 3_600_000, "4h": 14_400_000, "1d": 86_400_000}

SYNTH_ASSETS = {
    "BTC": {"price": 45200.0, "vol": 0.00055, "volume": 480.0, "drift": 0.000004},
    "ETH": {"price": 2480.0, "vol": 0.00070, "volume": 5200.0, "drift": 0.000003},
    "AAVE": {"price": 182.0, "vol": 0.00105, "volume": 38000.0, "drift": 0.000002},
    "ARB": {"price": 0.92, "vol": 0.00125, "volume": 2_400_000.0, "drift": -0.000002},
    "TIA": {"price": 6.10, "vol": 0.00135, "volume": 920_000.0, "drift": -0.000003},
}


def _to_frame(rows: list) -> pd.DataFrame:
    if not rows:
        return pd.DataFrame(columns=["open", "high", "low", "close", "volume"])
    df = pd.DataFrame(rows, columns=["ts", "open", "high", "low", "close", "volume"])
    df["ts"] = pd.to_datetime(df["ts"], unit="ms", utc=True)
    df = df.drop_duplicates("ts", keep="last").set_index("ts").sort_index()
    for col in ("open", "high", "low", "close", "volume"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    return df.dropna()


class MarketData:
    def __init__(self, cfg, db=None):
        self.cfg = cfg
        self.db = db
        self.symbols = list(cfg.data.symbols)
        self.mode = str(cfg.data.mode).lower()
        self.tf = "15m"
        self.history_days = int(cfg.data.history_days)
        self.cache_ttl = int(cfg.data.cache_ttl_seconds)
        self.funding_cache = int(cfg.data.funding_cache_seconds)
        self._lock = __import__("threading").RLock()
        self._exchange = None
        self._live_ok = False
        self._last_error: str | None = None
        self._next_live_retry = 0.0
        self._full: dict[tuple[str, str], tuple[float, pd.DataFrame]] = {}
        self._tickers: dict[str, dict] = {}
        self._tickers_at = 0.0
        self._funding: dict[str, tuple[float, float]] = {}
        self._oi: dict[str, tuple[float, float]] = {}
        self._source: dict[str, str] = {}
        self._synth: dict[str, pd.DataFrame] = {}
        self._synth_meta: dict[str, dict] = {}
        self._synth_bin: int | None = None
        if self.mode != "synthetic":
            self._init_exchange()
        self._bootstrap_sources()

    # ---------- exchange ----------
    def _init_exchange(self):
        try:
            import ccxt
            cls = getattr(ccxt, str(self.cfg.data.exchange))
            self._exchange = cls({
                "enableRateLimit": True,
                "timeout": 15000,
                "options": {"defaultType": "future"},
            })
            self._exchange.load_markets()
            self._live_ok = True
            self._log("info", f"Exchange {self.cfg.data.exchange} conectado ({len(self._exchange.markets)} mercados)")
        except Exception as exc:  # pragma: no cover - depende de red
            self._exchange = None
            self._live_ok = False
            self._last_error = f"{type(exc).__name__}: {exc}"
            self._log("warn", f"No se pudo conectar al exchange ({self._last_error[:160]}); se usará mercado sintético")

    def _log(self, level: str, message: str):
        if self.db is not None:
            try:
                self.db.event("market_data", level, message)
            except Exception:
                pass

    def _bootstrap_sources(self):
        for sym in self.symbols:
            self._source[sym] = "live" if (self._live_ok and self.mode != "synthetic") else "synthetic"
        if self.mode == "synthetic":
            self._log("info", "Modo de datos: mercado sintético (sin red)")

    @property
    def source(self) -> str:
        vals = set(self._source.values())
        if vals == {"live"}:
            return "live"
        if vals == {"synthetic"}:
            return "synthetic"
        return "mixed"

    def source_of(self, symbol: str) -> str:
        return self._source.get(symbol, "synthetic")

    @property
    def last_error(self) -> str | None:
        return self._last_error

    def _use_live(self, symbol: str) -> bool:
        if self.mode == "synthetic" or self._exchange is None:
            return False
        if self.mode == "live":
            return True
        return self._live_ok and time.time() >= self._next_live_retry or self._source.get(symbol) == "live"

    # ---------- live fetch ----------
    def _fetch_live(self, symbol: str, tf: str, since_ms: int | None = None, limit: int = 500) -> list:
        for attempt in range(2):
            try:
                with self._lock:
                    if since_ms is None:
                        rows = self._exchange.fetch_ohlcv(symbol, tf, limit=limit)
                    else:
                        rows = self._exchange.fetch_ohlcv(symbol, tf, since=since_ms, limit=limit)
                self._last_error = None
                return rows or []
            except Exception as exc:
                self._last_error = f"{type(exc).__name__}: {exc}"
                time.sleep(0.4 * (attempt + 1))
        raise RuntimeError(self._last_error or "error de red")

    def _fetch_live_history(self, symbol: str, tf: str, days: int) -> pd.DataFrame:
        tf_ms = TF_MS[tf]
        now_ms = dt_to_ms(utcnow())
        since = now_ms - days * 86_400_000
        rows: list = []
        for _ in range(12):
            batch = self._fetch_live(symbol, tf, since_ms=since, limit=1500)
            if not batch:
                break
            rows.extend(batch)
            last_ms = int(batch[-1][0])
            if last_ms + tf_ms >= now_ms or len(batch) < 2:
                break
            since = last_ms + tf_ms
        df = _to_frame(rows)
        if len(df) < 30:
            raise RuntimeError("histórico insuficiente")
        return df

    def _refresh_live(self, symbol: str, tf: str, force_full: bool = False) -> pd.DataFrame:
        key = (symbol, tf)
        now = time.time()
        cached = self._full.get(key)
        age = now - cached[0] if cached else 1e9
        if cached and not force_full and age < self.cache_ttl and len(cached[1]) > 0:
            return cached[1]
        try:
            if not cached or force_full or age > 1800:
                df = self._fetch_live_history(symbol, tf, self.history_days)
            else:
                recent = self._fetch_live(symbol, tf, limit=30)
                fresh = _to_frame(recent)
                df = cached[1]
                if not fresh.empty:
                    combined = pd.concat([df, fresh])
                    df = combined[~combined.index.duplicated(keep="last")].sort_index()
            self._full[key] = (now, df)
            self._source[symbol] = "live"
            self._live_ok = True
            return df
        except Exception as exc:
            self._last_error = f"{type(exc).__name__}: {exc}"
            if self.mode == "live":
                raise
            self._next_live_retry = now + 60
            self._source[symbol] = "synthetic"
            self._log("warn", f"{symbol}: fallo de datos live ({self._last_error[:120]}). Fallback sintético.")
            return self._synthetic(symbol, tf)

    # ---------- synthetic ----------
    def _synth_seed(self, symbol: str) -> int:
        digest = hashlib.sha1(f"grokquant:{base_symbol(symbol)}".encode()).hexdigest()
        return int(digest[:8], 16)

    def _build_synthetic(self, symbol: str, tf: str):
        if tf != "15m":
            base = self._build_synthetic(symbol, "15m")
            rule = {"1m": "1min", "5m": "5min", "1h": "1h", "4h": "4h", "1d": "1D"}.get(tf, "15min")
            agg = {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}
            return base.resample(rule).agg(agg).dropna()
        base_name = base_symbol(symbol)
        meta = SYNTH_ASSETS.get(base_name, {"price": 10.0, "vol": 0.001, "volume": 1e6, "drift": 0.0})
        anchor = datetime(2026, 1, 1, tzinfo=timezone.utc)
        now_bin = int(utcnow().timestamp() * 1000 // 900_000) * 900_000
        if symbol in self._synth and self._synth_bin == now_bin:
            return self._synth[symbol]
        rng = np.random.default_rng(self._synth_seed(symbol))
        start_ms = int(anchor.timestamp() * 1000)
        n = (now_bin - start_ms) // 900_000 + 1
        # Generate the path; anchor to today's price using a deterministic bridge.
        rets = np.empty(n)
        vols = np.empty(n)
        regime_left = 0
        drift = meta["drift"]
        vol = meta["vol"]
        spike = 0.0
        for i in range(n):
            if regime_left <= 0:
                regime_left = int(rng.integers(180, 700))
                state = rng.random()
                if state < 0.33:
                    drift, vol = meta["drift"] * 1.6, meta["vol"] * 0.85
                elif state < 0.62:
                    drift, vol = -meta["drift"] * 1.8, meta["vol"] * 1.05
                else:
                    drift, vol = meta["drift"] * 0.2, meta["vol"] * 1.65
            regime_left -= 1
            # mean-reverting occasional volume spikes
            spike = spike * 0.82 + (rng.random() < 0.035) * rng.uniform(1.2, 3.4)
            shock = rng.standard_normal() * vol * (1.0 + 0.5 * spike)
            rets[i] = drift + shock
            vols[i] = 1.0 + 0.5 * abs(shock) / meta["vol"] + spike * 1.8 + rng.uniform(0, 0.6)
        # scale so last close matches the reference price
        log_path = np.cumsum(rets)
        path_close = np.exp(log_path)
        scale = meta["price"] / path_close[-1]
        closes = path_close * scale
        if n > 1:
            opens = np.empty(n)
            opens[0] = closes[0] / np.exp(rets[0])
            opens[1:] = closes[:-1]
        else:
            opens = closes.copy()
        wick = np.abs(rng.standard_normal(n)) * vol * 0.8
        highs = np.maximum(opens, closes) * (1.0 + wick)
        lows = np.minimum(opens, closes) * (1.0 - wick)
        base_vol = meta["volume"] * (1.0 + 0.15 * np.sin(np.linspace(0, 30, n)))
        volumes = base_vol * vols
        idx = pd.date_range(start=ms_to_dt(start_ms), periods=n, freq="15min", tz="UTC")
        df = pd.DataFrame({"open": opens, "high": highs, "low": lows, "close": closes, "volume": volumes}, index=idx)
        df.index.name = "ts"
        self._synth[symbol] = df
        self._synth_bin = now_bin
        self._synth_meta[symbol] = {"meta": meta, "scale": scale, "start_ms": start_ms, "n": n}
        return df

    def _synthetic(self, symbol: str, tf: str) -> pd.DataFrame:
        df = self._build_synthetic(symbol, tf)
        self._source[symbol] = "synthetic"
        return df

    # ---------- public API ----------
    def get_ohlcv(self, symbol: str, timeframe: str = "15m", limit: int | None = None,
                  closed_only: bool = False) -> pd.DataFrame:
        if self._use_live(symbol):
            try:
                df = self._refresh_live(symbol, timeframe)
            except Exception:
                df = self._synthetic(symbol, timeframe)
        else:
            if self._exchange is not None and self.mode == "auto" and time.time() >= self._next_live_retry:
                try:
                    df = self._refresh_live(symbol, timeframe)
                except Exception:
                    df = self._synthetic(symbol, timeframe)
            else:
                df = self._synthetic(symbol, timeframe)
        df = df.copy()
        if closed_only:
            tf_ms = TF_MS.get(timeframe, 900_000)
            now_ms = dt_to_ms(utcnow())
            cutoff = now_ms - tf_ms
            df = df[df.index.astype("int64") // 10**6 <= cutoff]
        if limit is not None and len(df) > limit:
            df = df.tail(limit)
        return df

    def get_enriched(self, symbol: str, timeframe: str = "15m", limit: int = 1500,
                     closed_only: bool = True) -> pd.DataFrame:
        return enrich(self.get_ohlcv(symbol, timeframe, limit=limit, closed_only=closed_only))

    def refresh_tickers(self, force: bool = False) -> dict[str, dict]:
        now = time.time()
        if not force and now - self._tickers_at < min(self.cache_ttl, 20) and self._tickers:
            return self._tickers
        out: dict[str, dict] = {}
        if self.mode != "synthetic" and self._exchange is not None and (self._live_ok or now >= self._next_live_retry):
            try:
                with self._lock:
                    raw = self._exchange.fetch_tickers(self.symbols)
                for sym in self.symbols:
                    t = raw.get(sym, {})
                    if t.get("last"):
                        bid, ask = t.get("bid"), t.get("ask")
                        spread_bps = 2.0
                        if bid and ask and bid > 0:
                            spread_bps = (ask - bid) / ((ask + bid) / 2) * 10_000
                        out[sym] = {
                            "last": float(t["last"]),
                            "percentage": float(t.get("percentage") or 0.0),
                            "quoteVolume": float(t.get("quoteVolume") or 0.0),
                            "spread_bps": float(spread_bps),
                            "source": "live",
                        }
                        self._source[sym] = "live"
                self._live_ok = True
            except Exception as exc:
                self._last_error = f"{type(exc).__name__}: {exc}"
                self._next_live_retry = now + 60
                if self.mode == "live":
                    self._log("warn", f"Ticker live falló: {self._last_error[:120]}")
        for sym in self.symbols:
            if sym in out:
                continue
            df = self._synthetic(sym, "15m") if self.mode == "synthetic" or not self._live_ok or self.mode == "auto" else self.get_ohlcv(sym, "15m", limit=30)
            last = float(df["close"].iloc[-1])
            # deterministic intra-bar tick noise for mark price
            tick_bin = int(now // 20)
            digest = hashlib.sha1(f"tick:{base_symbol(sym)}:{tick_bin}".encode()).hexdigest()
            noise = (int(digest[:4], 16) / 65535.0 - 0.5) * 0.0009
            last = last * (1.0 + noise)
            out[sym] = {
                "last": last,
                "percentage": float(df["close"].pct_change().tail(96).sum() * 100) if len(df) > 96 else 0.0,
                "quoteVolume": float((df["close"] * df["volume"]).tail(96).sum()),
                "spread_bps": 2.0,
                "source": "synthetic",
            }
            self._source[sym] = "synthetic"
        self._tickers = out
        self._tickers_at = now
        return out

    def price(self, symbol: str) -> float:
        tickers = self.refresh_tickers()
        if symbol in tickers:
            return float(tickers[symbol]["last"])
        return float(self.get_ohlcv(symbol, "15m", limit=1)["close"].iloc[-1])

    def funding_rate(self, symbol: str) -> float:
        now = time.time()
        cached = self._funding.get(symbol)
        if cached and now - cached[0] < self.funding_cache:
            return cached[1]
        rate = float(self.cfg.risk.default_funding_rate)
        if self.source_of(symbol) == "live" and self._exchange is not None:
            try:
                with self._lock:
                    fr = self._exchange.fetch_funding_rate(symbol)
                rate = float(fr.get("fundingRate") or rate)
            except Exception:
                pass
        else:
            digest = hashlib.sha1(f"funding:{base_symbol(symbol)}:{int(now // 3600)}".encode()).hexdigest()
            rate = (int(digest[:4], 16) / 65535.0 - 0.42) * 0.0006
        self._funding[symbol] = (now, rate)
        return rate

    def open_interest(self, symbol: str) -> float | None:
        now = time.time()
        cached = self._oi.get(symbol)
        if cached and now - cached[0] < self.funding_cache:
            return cached[1]
        value = None
        if self.source_of(symbol) == "live" and self._exchange is not None:
            try:
                with self._lock:
                    oi = self._exchange.fetch_open_interest(symbol)
                value = float(oi.get("openInterestAmount") or oi.get("openInterestValue") or 0) or None
            except Exception:
                value = None
        else:
            df = self._synthetic(symbol, "15m")
            value = float(df["volume"].tail(96).mean() * 3.5)
        self._oi[symbol] = (now, value)
        return value

    def market_status(self) -> dict:
        return {
            "source": self.source,
            "mode": self.mode,
            "symbols": {s: self.source_of(s) for s in self.symbols},
            "last_error": self._last_error,
            "exchange": str(self.cfg.data.exchange),
        }
