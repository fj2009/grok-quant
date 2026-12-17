from __future__ import annotations

from fastapi.testclient import TestClient

import gq.agents.research as research_module
from gq.api import create_app
from gq.desk import Desk
from gq.strategy import default_variants


def test_api_boot_state_commands_and_reports(desk):
    desk.boot()
    assert desk.booted is True and desk.boot_error is None
    app = create_app(start_loop=False, desk=desk)
    with TestClient(app) as client:
        h = client.get("/api/health").json()
        assert h["ok"] is True and h["paper"] is True and h["booted"] is True

        html = client.get("/")
        assert html.status_code == 200 and "Grok Quant" in html.text
        assert client.get("/assets/app.css").status_code == 200
        assert client.get("/assets/app.js").status_code == 200
        assert client.get("/assets/fonts/instrumentserif-400-normal.woff2").status_code == 200

        s = client.get("/api/state").json()
        assert s["meta"]["paper"] is True
        assert s["account"]["equity"] == 100.0
        assert len(s["agents"]) == 7
        assert s["counts"]["strategies"] == 0
        assert "NO TRADE" in (s["portfolio"].get("note") or "") or s["portfolio"].get("note")
        assert len(s["reports"]) >= 1
        assert s["intel"]["symbols"]

        # Informe y generación
        rep_id = s["reports"][0]["id"]
        rep = client.get(f"/api/reports/{rep_id}").json()
        assert rep["body"].startswith("#")
        assert client.get("/api/reports/999999").status_code == 404
        gen = client.post("/api/reports/generate", json={"kind": "morning"})
        assert gen.status_code == 200 and gen.json()["id"] > rep_id
        gen_eve = client.post("/api/reports/generate", json={"kind": "evening"})
        assert gen_eve.status_code == 200 and gen_eve.json()["id"] > gen.json()["id"]

        # Pregunta al jefe
        ans = client.post("/api/ask", json={"question": "¿Por qué no opera el sistema?"})
        assert ans.status_code == 200 and isinstance(ans.json().get("answer"), str) and ans.json()["answer"]
        assert "NO TRADE" in ans.json()["answer"]

        # PAUSA / RESUME / KILL / RESUME
        assert client.post("/api/command", json={"command": "PAUSE", "reason": "test"}).status_code == 200
        s = client.get("/api/state").json()
        assert s["control"]["paused"] is True and s["control"]["kill"] is False
        assert s["risk"]["can_open"] is False
        assert client.post("/api/command", json={"command": "RESUME"}).status_code == 200
        s = client.get("/api/state").json()
        assert s["control"]["paused"] is False and s["control"]["kill"] is False

        assert client.post("/api/command", json={"command": "KILL", "reason": "prueba api"}).status_code == 200
        s = client.get("/api/state").json()
        assert s["control"]["kill"] is True
        assert s["account"]["positions"] == []
        assert s["risk"]["can_open"] is False
        assert client.post("/api/command", json={"command": "RESUME"}).status_code == 200
        s = client.get("/api/state").json()
        assert s["control"]["kill"] is False
        assert client.post("/api/command", json={"command": "FOO"}).status_code == 400
        assert client.post("/api/command", json={"command": ""}).status_code == 400

        # Mercado
        mk = client.get("/api/market/BTC?limit=80").json()
        assert mk["symbol"].startswith("BTC/") and len(mk["candles"]) == 80
        assert {"o", "h", "l", "c", "v"}.issubset(mk["candles"][0].keys())
        assert client.get("/api/market/DOGE").status_code == 404


def test_research_validation_portfolio_flow(desk, monkeypatch):
    real = default_variants()
    subset = real[:2]
    monkeypatch.setattr(research_module, "default_variants", lambda: subset)
    desk.cfg.research.enabled = True
    desk.boot()
    assert desk.booted is True and desk.boot_error is None

    research = desk.db.kv_get("research") or {}
    assert research.get("trials") == 2
    rows = desk.db.query("SELECT * FROM strategies ORDER BY score DESC")
    assert len(rows) == 2
    for row in rows:
        assert row["status"] in ("CANDIDATE", "REJECTED_RESEARCH", "APPROVED", "REJECTED_VALIDATION")
        import json

        checks = json.loads(row["checks"])
        assert len(checks) == 7
        assert "rentabilidad_neta" in checks and "riesgo_ajustado" in checks
    candidates = [r for r in rows if r["status"] in ("APPROVED", "REJECTED_VALIDATION")]
    validation = desk.db.kv_get("validation") or {}
    assert validation.get("tested") == len(candidates)
    assert research.get("candidates") == len(candidates)
    portfolio = desk.db.kv_get("portfolio") or {}
    approved = [r for r in rows if r["status"] == "APPROVED"]
    if approved:
        assert portfolio["allocations"], "si hay aprobadas la cartera debe asignar peso"
        assert sum(a["weight"] for a in portfolio["allocations"]) <= 1.0001
    else:
        assert portfolio["allocations"] == []
        assert "NO TRADE" in portfolio["note"]
    s = desk.state()
    assert s["meta"]["paper"] is True
    assert len(s["strategies"]) == 2
    assert s["counts"]["strategies"] == 2
