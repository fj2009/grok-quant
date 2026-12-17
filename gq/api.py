from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .config import ROOT
from .desk import VERSION, Desk
from .util import iso, redact

UI_DIR = ROOT / "ui"


class CommandBody(BaseModel):
    command: str
    reason: str = ""


class AskBody(BaseModel):
    question: str


class ReportBody(BaseModel):
    kind: str = "evening"


def create_app(cfg=None, start_loop: bool = True, desk: Desk | None = None) -> FastAPI:
    desk = desk or Desk(cfg)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.desk = desk
        if start_loop:
            desk.start()
        try:
            yield
        finally:
            if start_loop:
                desk.stop()

    app = FastAPI(title="GROK QUANT", version=VERSION, docs_url="/api/docs", redoc_url=None, lifespan=lifespan)
    app.state.desk = desk

    @app.get("/api/health")
    def health():
        return {
            "ok": True, "version": VERSION, "paper": True, "booted": desk.booted, "running": desk.running,
            "source": desk.market.source, "ts": iso(), "boot_error": desk.boot_error,
        }

    @app.get("/api/state")
    def state():
        try:
            return desk.state()
        except Exception as exc:  # pragma: no cover - salvaguarda de API
            return JSONResponse(status_code=500, content={"error": redact(f"{type(exc).__name__}: {exc}")})

    @app.get("/api/reports/{report_id}")
    def report(report_id: int):
        row = desk.report(report_id)
        if not row:
            raise HTTPException(status_code=404, detail="Informe no encontrado")
        return row

    @app.post("/api/reports/generate")
    def generate_report(body: ReportBody):
        kind = body.kind if body.kind in ("morning", "evening") else "evening"
        res = desk.chief.generate_report(kind)
        desk._state_cache = None
        return {"ok": True, "id": res["id"], "kind": res["kind"], "title": res["title"]}

    @app.post("/api/command")
    def command(body: CommandBody):
        if not body.command or len(body.command) > 40:
            raise HTTPException(status_code=400, detail="Comando inválido")
        res = desk.command(body.command, source="ui", reason=(body.reason or "")[:200])
        if not res.get("ok"):
            raise HTTPException(status_code=400, detail=res.get("message", "Comando no reconocido"))
        return res

    @app.post("/api/ask")
    def ask(body: AskBody):
        q = (body.question or "").strip()
        if not q or len(q) > 600:
            raise HTTPException(status_code=400, detail="Pregunta vacía o demasiado larga")
        return desk.ask(q, source="ui")

    @app.get("/api/market/{base}")
    def market_chart(base: str, limit: int = 180):
        limit = max(40, min(int(limit), 500))
        res = desk.market_chart(base, limit=limit)
        if res.get("error"):
            raise HTTPException(status_code=404, detail=res["error"])
        return res

    @app.get("/api/agents")
    def agents():
        return [desk.agents[k].snapshot() for k in ("chief", "intel", "research", "validator", "portfolio", "cro", "execution")]

    if UI_DIR.exists():
        assets = UI_DIR / "assets"
        if assets.exists():
            app.mount("/assets", StaticFiles(directory=str(assets)), name="assets")

        @app.get("/")
        def index():
            return FileResponse(str(UI_DIR / "index.html"), headers={"Cache-Control": "no-cache"})

        @app.get("/favicon.svg")
        def favicon():
            path = UI_DIR / "favicon.svg"
            if path.exists():
                return FileResponse(str(path), media_type="image/svg+xml")
            raise HTTPException(status_code=404, detail="not found")

        @app.get("/{path:path}")
        def spa_fallback(path: str):
            if path.startswith("api/"):
                raise HTTPException(status_code=404, detail="not found")
            return FileResponse(str(UI_DIR / "index.html"), headers={"Cache-Control": "no-cache"})

    return app
