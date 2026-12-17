from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from .util import iso, jdump, jload, redact, utcnow

SCHEMA = """
CREATE TABLE IF NOT EXISTS kv (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS agent_state (
    agent TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    role TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'idle',
    summary TEXT NOT NULL DEFAULT '',
    last_run TEXT,
    cadence TEXT NOT NULL DEFAULT '',
    permissions TEXT NOT NULL DEFAULT '',
    meta TEXT
);
CREATE TABLE IF NOT EXISTS agent_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    agent TEXT NOT NULL,
    level TEXT NOT NULL DEFAULT 'info',
    message TEXT NOT NULL,
    payload TEXT
);
CREATE TABLE IF NOT EXISTS strategies (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    family TEXT NOT NULL,
    params TEXT NOT NULL,
    metrics TEXT,
    validation TEXT,
    checks TEXT,
    status TEXT NOT NULL DEFAULT 'CANDIDATE',
    stage TEXT NOT NULL DEFAULT 'research',
    reason TEXT,
    score REAL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS trades (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    trade_key TEXT UNIQUE,
    strategy_id TEXT,
    strategy_name TEXT,
    symbol TEXT NOT NULL,
    side TEXT NOT NULL,
    qty REAL NOT NULL,
    entry_price REAL NOT NULL,
    exit_price REAL,
    entry_ts TEXT NOT NULL,
    exit_ts TEXT,
    stop REAL,
    take_profit REAL,
    pnl REAL,
    pnl_pct REAL,
    gross_pnl REAL,
    fees REAL DEFAULT 0,
    funding REAL DEFAULT 0,
    slippage REAL DEFAULT 0,
    notional REAL,
    risk_amount REAL,
    reason_in TEXT,
    reason_out TEXT,
    status TEXT NOT NULL DEFAULT 'OPEN',
    regime TEXT,
    origin TEXT NOT NULL DEFAULT 'live',
    meta TEXT
);
CREATE INDEX IF NOT EXISTS idx_trades_status ON trades(status);
CREATE INDEX IF NOT EXISTS idx_trades_exit ON trades(exit_ts);
CREATE TABLE IF NOT EXISTS equity (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    equity REAL NOT NULL,
    cash REAL NOT NULL,
    unrealized REAL NOT NULL DEFAULT 0,
    realized REAL NOT NULL DEFAULT 0,
    drawdown REAL NOT NULL DEFAULT 0,
    exposure REAL NOT NULL DEFAULT 0,
    regime TEXT,
    source TEXT,
    origin TEXT NOT NULL DEFAULT 'live'
);
CREATE INDEX IF NOT EXISTS idx_equity_ts ON equity(ts);
CREATE TABLE IF NOT EXISTS intel (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    symbol TEXT NOT NULL,
    source TEXT,
    close REAL,
    change_15m REAL,
    change_24h REAL,
    trend TEXT,
    regime TEXT,
    volatility REAL,
    hurst REAL,
    rsi REAL,
    macd REAL,
    atr REAL,
    adx REAL,
    vol_ratio REAL,
    funding REAL,
    open_interest REAL,
    spread REAL,
    meta TEXT
);
CREATE INDEX IF NOT EXISTS idx_intel_ts ON intel(ts);
CREATE TABLE IF NOT EXISTS signals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    symbol TEXT NOT NULL,
    strategy_id TEXT,
    side TEXT,
    status TEXT NOT NULL,
    reason TEXT,
    price REAL,
    meta TEXT
);
CREATE TABLE IF NOT EXISTS reports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    body TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS commands (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    command TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'ui',
    status TEXT NOT NULL DEFAULT 'done',
    detail TEXT
);
"""


class Database:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False, timeout=30)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA synchronous=NORMAL")
            self._conn.execute("PRAGMA foreign_keys=ON")
            self._conn.executescript(SCHEMA)
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    @contextmanager
    def tx(self):
        with self._lock:
            try:
                yield self._conn
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise

    def execute(self, sql: str, params: tuple | list = ()) -> int:
        with self._lock:
            cur = self._conn.execute(sql, params)
            self._conn.commit()
            return int(cur.lastrowid or 0)

    def executemany(self, sql: str, rows: list[tuple]) -> None:
        with self._lock:
            self._conn.executemany(sql, rows)
            self._conn.commit()

    def query(self, sql: str, params: tuple | list = ()) -> list[dict]:
        with self._lock:
            cur = self._conn.execute(sql, params)
            return [dict(r) for r in cur.fetchall()]

    def one(self, sql: str, params: tuple | list = ()) -> dict | None:
        rows = self.query(sql, params)
        return rows[0] if rows else None

    def scalar(self, sql: str, params: tuple | list = (), default: Any = None) -> Any:
        row = self.one(sql, params)
        if not row:
            return default
        value = next(iter(row.values()))
        return default if value is None else value

    # ---- key/value ----
    def kv_get(self, key: str, default: Any = None) -> Any:
        row = self.one("SELECT value FROM kv WHERE key=?", (key,))
        return jload(row["value"], default) if row else default

    def kv_set(self, key: str, value: Any) -> None:
        self.execute(
            "INSERT INTO kv(key,value,updated_at) VALUES(?,?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
            (key, jdump(value), iso()),
        )

    # ---- agents ----
    def register_agent(self, agent: str, name: str, role: str, cadence: str, permissions: str) -> None:
        self.execute(
            "INSERT INTO agent_state(agent,name,role,cadence,permissions) VALUES(?,?,?,?,?) "
            "ON CONFLICT(agent) DO UPDATE SET name=excluded.name, role=excluded.role, "
            "cadence=excluded.cadence, permissions=excluded.permissions",
            (agent, name, role, cadence, permissions),
        )

    def set_agent(self, agent: str, status: str, summary: str, meta: dict | None = None) -> None:
        self.execute(
            "UPDATE agent_state SET status=?, summary=?, last_run=?, meta=? WHERE agent=?",
            (status, redact(summary), iso(), jdump(meta) if meta is not None else None, agent),
        )

    def event(self, agent: str, level: str, message: str, payload: dict | None = None) -> None:
        self.execute(
            "INSERT INTO agent_events(ts,agent,level,message,payload) VALUES(?,?,?,?,?)",
            (iso(), agent, level, redact(message), jdump(payload) if payload is not None else None),
        )

    # ---- strategies ----
    def upsert_strategy(
        self,
        sid: str,
        name: str,
        family: str,
        params: dict,
        status: str,
        stage: str,
        metrics: dict | None = None,
        validation: dict | None = None,
        checks: dict | None = None,
        reason: str = "",
        score: float = 0.0,
    ) -> None:
        now = iso()
        self.execute(
            "INSERT INTO strategies(id,name,family,params,metrics,validation,checks,status,stage,reason,score,created_at,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(id) DO UPDATE SET name=excluded.name, family=excluded.family, params=excluded.params, "
            "metrics=excluded.metrics, validation=excluded.validation, checks=excluded.checks, status=excluded.status, "
            "stage=excluded.stage, reason=excluded.reason, score=excluded.score, updated_at=excluded.updated_at",
            (
                sid, name, family, jdump(params), jdump(metrics) if metrics is not None else None,
                jdump(validation) if validation is not None else None, jdump(checks) if checks is not None else None,
                status, stage, redact(reason), float(score), now, now,
            ),
        )

    def strategy_status(self, sid: str, status: str, reason: str = "", stage: str | None = None,
                        validation: dict | None = None) -> None:
        sets = ["status=?", "reason=?", "updated_at=?"]
        vals: list[Any] = [status, redact(reason), iso()]
        if stage:
            sets.append("stage=?")
            vals.append(stage)
        if validation is not None:
            sets.append("validation=?")
            vals.append(jdump(validation))
        vals.append(sid)
        self.execute(f"UPDATE strategies SET {', '.join(sets)} WHERE id=?", vals)

    # ---- trading ----
    def add_signal(self, symbol: str, strategy_id: str | None, side: str | None, status: str, reason: str,
                   price: float | None = None, meta: dict | None = None) -> None:
        self.execute(
            "INSERT INTO signals(ts,symbol,strategy_id,side,status,reason,price,meta) VALUES(?,?,?,?,?,?,?,?)",
            (iso(), symbol, strategy_id, side, status, redact(reason), price, jdump(meta) if meta else None),
        )

    TRADE_COLUMNS = (
        "trade_key", "strategy_id", "strategy_name", "symbol", "side", "qty", "entry_price", "exit_price",
        "entry_ts", "exit_ts", "stop", "take_profit", "pnl", "pnl_pct", "gross_pnl", "fees", "funding",
        "slippage", "notional", "risk_amount", "reason_in", "reason_out", "status", "regime", "origin", "meta",
    )

    def insert_trade(self, trade: dict) -> int:
        cols = [c for c in self.TRADE_COLUMNS if c in trade]
        vals = []
        for c in cols:
            v = trade[c]
            if c == "meta" and not isinstance(v, str):
                v = jdump(v) if v is not None else None
            vals.append(v)
        sql = f"INSERT INTO trades({','.join(cols)}) VALUES({','.join('?' for _ in cols)})"
        return self.execute(sql, vals)

    def add_equity(self, equity: float, cash: float, unrealized: float, realized: float, drawdown: float,
                   exposure: float, regime: str = "", source: str = "", origin: str = "live",
                   ts: str | None = None) -> None:
        self.execute(
            "INSERT INTO equity(ts,equity,cash,unrealized,realized,drawdown,exposure,regime,source,origin) "
            "VALUES(?,?,?,?,?,?,?,?,?,?)",
            (ts or iso(), equity, cash, unrealized, realized, drawdown, exposure, regime, source, origin),
        )

    def add_command(self, command: str, source: str = "ui", status: str = "done", detail: str = "") -> None:
        self.execute(
            "INSERT INTO commands(ts,command,source,status,detail) VALUES(?,?,?,?,?)",
            (iso(), command, source, status, redact(detail)),
        )

    def add_report(self, kind: str, title: str, body: str) -> int:
        return self.execute(
            "INSERT INTO reports(ts,kind,title,body) VALUES(?,?,?,?)",
            (iso(), kind, title, body),
        )

    def backup(self, backups_dir: str | Path) -> Path:
        target_dir = Path(backups_dir)
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / f"grokquant-{utcnow().strftime('%Y%m%d-%H%M%S')}.db"
        with self._lock:
            dest = sqlite3.connect(str(target))
            try:
                self._conn.backup(dest)
            finally:
                dest.close()
        return target

    def db_size_bytes(self) -> int:
        try:
            return self.path.stat().st_size
        except OSError:
            return 0
