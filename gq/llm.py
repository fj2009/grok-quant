from __future__ import annotations

import os

import httpx

from .util import redact


class GrokClient:
    """Cliente LLM opcional: xAI con clave o modelo local compatible (Ollama). Nunca registra la clave."""

    def __init__(self, cfg):
        self.cfg = cfg.llm
        self.provider = str(getattr(self.cfg, "provider", "xai") or "xai").lower()
        api_key_env = str(getattr(self.cfg, "api_key_env", "XAI_API_KEY") or "XAI_API_KEY")
        self.needs_key = self.provider not in ("ollama", "local") and bool(api_key_env)
        self.key = os.environ.get(api_key_env, "").strip() if self.needs_key else ""
        model_env = os.environ.get("GQ_LLM_MODEL") or (os.environ.get("XAI_MODEL") if self.provider == "xai" else None)
        self.model = model_env or str(self.cfg.model)
        self.base_url = str(self.cfg.base_url).rstrip("/")
        self.enabled_setting = str(self.cfg.enabled).lower()
        self.last_error: str | None = None

    def available(self) -> bool:
        if self.enabled_setting in ("false", "0", "no", "off"):
            return False
        return bool(self.key) or not self.needs_key

    def enabled_but_missing_key(self) -> bool:
        return self.needs_key and self.enabled_setting in ("true", "1", "yes", "on") and not self.key

    def chat(self, system: str, user: str, max_tokens: int = 700, temperature: float = 0.2) -> str | None:
        if not self.available():
            return None
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": False,
        }
        if not self.needs_key:
            payload["options"] = {"num_ctx": 1024, "num_predict": max_tokens}
        headers = {"Content-Type": "application/json"}
        if self.key:
            headers["Authorization"] = f"Bearer {self.key}"
        try:
            with httpx.Client(timeout=float(self.cfg.timeout_seconds)) as client:
                resp = client.post(
                    f"{self.base_url}/chat/completions",
                    headers=headers,
                    json=payload,
                )
            if resp.status_code != 200:
                self.last_error = redact(f"HTTP {resp.status_code}: {resp.text[:200]}")
                return None
            data = resp.json()
            choices = data.get("choices") or []
            if not choices:
                self.last_error = "respuesta sin choices"
                return None
            content = (choices[0].get("message") or {}).get("content")
            self.last_error = None
            return str(content).strip() if content else None
        except Exception as exc:
            self.last_error = redact(f"{type(exc).__name__}: {exc}")
            return None

    def answer(self, question: str, context: str) -> str | None:
        system = (
            "Eres el Jefe de Gabinete de GROK QUANT, un sistema de paper trading con 7 agentes. "
            "Responde en español, de forma breve y directa. Usa únicamente los datos del contexto; "
            "si algo no aparece, dilo. Nunca inventes cifras ni prometas rentabilidad. "
            "No des consejos de inversión con dinero real. Puedes recordar los comandos KILL, PAUSE y RESUME."
        )
        user = f"Contexto verificado del sistema:\n{context}\n\nPregunta del operador: {question}"
        return self.chat(system, user, max_tokens=500, temperature=0.15)
