from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture()
def cfg(tmp_path, monkeypatch):
    monkeypatch.setenv("GQ_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("GQ_LOG_DIR", str(tmp_path / "logs"))
    from gq.config import load_config

    c = load_config()
    c.data.mode = "synthetic"
    c.data.history_days = 12
    c.desk.warmup_enabled = False
    c.research.enabled = False
    c.llm.enabled = "false"
    return c


@pytest.fixture()
def desk(cfg):
    from gq.desk import Desk

    d = Desk(cfg)
    yield d
    d.db.close()


@pytest.fixture()
def market_data(cfg):
    from gq.db import Database
    from gq.marketdata import MarketData
    from gq.config import data_dir

    db = Database(data_dir(cfg) / "market-test.db")
    md = MarketData(cfg, db)
    frames = {}
    for sym in cfg.data.symbols:
        frames[sym] = md.get_ohlcv(sym, "15m", limit=900, closed_only=True)
    yield md, frames
    db.close()
