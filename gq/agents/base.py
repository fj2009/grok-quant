from __future__ import annotations

from ..util import iso

from . import AGENT_DEFS


class BaseAgent:
    key = ""

    def __init__(self, desk):
        self.desk = desk
        self.cfg = desk.cfg
        self.db = desk.db
        self.market = desk.market
        meta = AGENT_DEFS[self.key]
        self.code = meta["code"]
        self.name = meta["name"]
        self.role = meta["role"]
        self.cadence = meta["cadence"]
        self.permissions = meta["permissions"]
        self.db.register_agent(self.key, self.name, self.role, self.cadence, self.permissions)

    def report(self, status: str, summary: str, meta: dict | None = None) -> None:
        self.db.set_agent(self.key, status, summary, meta)

    def event(self, level: str, message: str, payload: dict | None = None) -> None:
        self.db.event(self.key, level, message, payload)

    def snapshot(self) -> dict:
        row = self.db.one("SELECT * FROM agent_state WHERE agent=?", (self.key,)) or {}
        return {
            "key": self.key, "code": self.code, "name": self.name, "role": self.role,
            "cadence": self.cadence, "permissions": self.permissions,
            "status": row.get("status", "idle"), "summary": row.get("summary", ""),
            "last_run": row.get("last_run"), "meta": row.get("meta"),
        }

    def run(self):  # pragma: no cover - interfaz
        raise NotImplementedError
