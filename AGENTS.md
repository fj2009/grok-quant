# AGENTS.md · GROK QUANT

Guía para agentes que trabajen en `/home/cardi/Proyectos/grok-quant` (no es repo git). Documentación de producto en `README.md`; sistema visual en `DESIGN.md`.

## Qué es

Paper trading autónomo 24/7: 7 agentes (`gq/agents/`), 25 variantes de estrategia en 6 familias (`gq/strategy.py`), capital simulado 100 USDT, datos Binance USDM vía ccxt con fallback sintético, SQLite (`data/grokquant.db`), FastAPI + SPA propia (`ui/`, sin CDN ni build). Servidor en `127.0.0.1:8010` por defecto.

## Comandos

```bash
./quant.sh start | stop | restart | status | log | test | reset [--yes]
.venv/bin/python -m pytest -q          # 10 pruebas, ~13 s
bash -n quant.sh                       # validar lanzador
node --check ui/assets/app.js          # validar JS (hay node en el sistema)
.venv/bin/python -m py_compile gq/*.py gq/agents/*.py
```

- El servidor tarda ~53 s en bootear con datos live (investigación ~40 s); la API responde antes con `booted: false`. `./quant.sh status` espera y resume el estado.
- Estado real actual: 25 variantes, 0 candidatas, 0 aprobadas, NO TRADE. Es el resultado honesto; **no forzar aprobaciones ni relajar umbrales** para "hacer que opere".
- Narrativa sin clave: `provider: "ollama"` en `config/settings.yaml` apunta a `http://127.0.0.1:11434/v1` con `qwen2.5-coder:3b-32k`; el modelo solo se consulta desde `ask` (bajo demanda) y `llm.py` cae al modo determinista si Ollama no responde. `GrokClient.available()` ya no exige clave cuando `provider` es `ollama`/`local`; `needs_key` solo es true para `xai`. `GQ_LLM_MODEL` overridea el modelo sin tocar el YAML. `XAI_API_KEY` sigue siendo opcional y nunca se loguea. `.env` solo lo carga `quant.sh`.

## Convenciones

- Idioma: docstrings, comentarios, UI, informes y mensajes en **castellano**; código/identificadores en inglés o castellano según el módulo existente. Tono de la UI: sobrio, editorial, sin emojis.
- No añadir dependencias ni CDNs a la UI. Fuentes locales en `ui/assets/fonts/` declaradas en `ui/assets/app.css`.
- Tras editar `ui/assets/app.css` o `app.js`, **subir el cache-buster** `?v=N` en `ui/index.html` (actualmente `v=5`).
- Reiniciar el servicio (`./quant.sh restart`) para que cambios de Python surtan efecto; los estáticos se sirven desde disco pero el navegador cachea por URL.
- Mantener la API en español y estable: `gq/api.py` expone `/api/health`, `/api/state`, `/api/reports/{id}`, `/api/reports/generate`, `/api/command`, `/api/ask`, `/api/market/{base}`, `/api/agents`.

## Arquitectura y trampas conocidas

- `gq/desk.py`: bucle de 20 s. Orden del ciclo: refresh tickers → `execution` → `cro` → snapshot equity → `intel` (60 min) → `portfolio` (15 min) → investigación diaria (≥02:00 UTC, `last_research_date`) → `chief` (informes) → backup diario + poda → invalidar `_state_cache`. Usa `_boot_lock = threading.RLock()` (no volver a `Lock`: se reentra en `boot()`/`run_research_cycle()` vía `_safe`).
- `_cached_prices` evita red durante boot: `if not self.tickers and (self.booted or not self.running)`. No romper esa guarda o el boot se cuelga esperando tickers.
- `gq/config.py`: `DotDict` envuelve dicts anidados in-place y en `__setattr__`; imprescindible para que `cfg.data.mode = ...` persista.
- `gq/metrics.py::monte_carlo`: la semilla puede ser string (`stable_id`); se convierte a int con sha1. No pasar strings a `np.random.default_rng`.
- `gq/marketdata.py::_build_synthetic`: `opens[0] = closes[0]/exp(rets[0])`, `opens[1:] = closes[:-1]`. Mantener OHLC coherente.
- `gq/agents/chief.py`: `command()` refresca el snapshot del CRO con `self.desk._safe(self.desk.cro.run, "cro")` tras KILL/PAUSE/RESUME. `ask()` tiene matching de intenciones en español; si añades una intención, pruébala con `POST /api/ask` (el test cubre «¿Por qué no opera el sistema?» → debe contener `NO TRADE`). En BD los estados son `CANDIDATE`, `APPROVED`, `REJECTED_RESEARCH`, `REJECTED_VALIDATION`; la columna `strategies.reason` puede empezar en mayúscula (se pasa a minúscula al insertarla en una frase).
- `gq/agents/research.py`: 7 checks con etiquetas en `CHECK_LABELS`; `validator.py`: 7 checks de validación. No dupliques lógica de métricas: usar `compute_metrics`, `monte_carlo`, `deflated_sharpe_ratio` y `trim_metrics`.
- `gq/api.py`: UI montada solo si existe `ui/`; `create_app(cfg=None, start_loop=True, desk=None)` permite tests sin hilo. `/api/market/{base}` limita `limit` a 40–500. `POST /api/reports/generate` acepta `morning`/`evening` (cualquier otro valor cae a `evening`).
- La hora UTC importa: al arrancar después de las 08:00 UTC `chief.run()` ya genera el informe de mañana durante el boot, por lo que un arranque limpio puede tener 1 informe inicial, no 2. No escribir tests que asuman 2 (ya corregido en `tests/test_api_research.py`).
- SQLite con WAL; `.db-wal`/`.db-shm` existen en caliente. `./quant.sh reset --yes` archiva la BD y `backups` guarda 7 copias diarias; la poda borra equity no-warmup >45 días, eventos >60 días, señales >30 días.
- La UI usa Canvas puro (equity, velas, heatmap) sin librerías; `app.js` escapa todo texto del Markdown de informes antes de pintar HTML. Mantener esa higiene (no usar `innerHTML` con texto sin `esc()`).
- `ui/index.html` carga `/assets/app.css?v=N` y `/assets/app.js?v=N`; `app.js` hace scroll a `location.hash` en el primer render.

## Pruebas

- `tests/conftest.py` fija `GQ_DATA_DIR`/`GQ_LOG_DIR` a `tmp_path`, `synthetic`, `history_days=12`, sin warmup, sin research y `llm.enabled="false"`.
- `tests/test_api_research.py::test_research_validation_portfolio_flow` hace monkeypatch de `gq.agents.research.default_variants` a 2 variantes para que el flujo research→validator→portfolio sea rápido; si cambias firmas de agentes, actualiza ese test.
- Al terminar cambios: `./quant.sh test` y, si el servicio está arrancado, `./quant.sh restart && ./quant.sh status`.

## Verificación visual

- Chromium headless: `/usr/bin/chromium`; PIL 12.3 en el `python3` del sistema; `convert`/`magick` también presentes.
- Captura de página completa: `chromium --headless=new --no-sandbox --disable-gpu --hide-scrollbars --window-size=1440,9000 --virtual-time-budget=7000 --screenshot=/tmp/gq_full.png http://127.0.0.1:8010/` y recortar con PIL (los `#hash` en headless dejan artefactos de cabecera sticky).
- Para interacciones (modales, expandir estrategia, ask, KILL) se puede usar CDP con el paquete `websockets` del venv (`/tmp/cdp_check.py` fue un script temporal de ejemplo).
- El botón KILL pide confirmación en modal; no lo dejes pulsado en producción sin querer.
