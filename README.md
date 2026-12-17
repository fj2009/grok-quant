# GROK QUANT

> Una mesa de **paper trading 24/7** con siete agentes especializados, datos de mercado de Binance USDM, capital simulado de **100 USDT**, base SQLite local y un panel web oscuro propio (sin CDN ni paso de build).

**Solo simulación.** No se envían órdenes reales ni se necesitan claves de exchange.

## Estado actual (verificado 17/12/2026)

| Métrica | Valor |
|---|---|
| Versión | `1.0.0` |
| Fuente de datos | `live` (Binance USDM vía ccxt) |
| Equity simulada | `100,00 USDT` |
| Operaciones | `0` |
| Estrategias evaluadas | `25` variantes en `6` familias |
| Candidatas / aprobadas / rechazadas | `0 / 0 / 25` |
| Validación fuera de muestra | `0 / 0` |
| Cartera | **NO TRADE** — el sistema permanece en NO TRADE por ausencia de estrategias aprobadas |
| Control | `kill=false`, `paused=false` |

La mejor variante quedó cerca pero no pasó las siete pruebas: **«Expansión · porcentual»** (score `+0.52`, 93 operaciones, PnL `+0.67 USDT`, Sharpe `1.66`, PF `1.15`, DD máx. `1.22%`, acierto `40.9%`) falla *Resistencia a cambios de parámetros* (3/6 = 50% < 60%) y *Rentabilidad ajustada al riesgo* (PF < 1,15). La segunda, **«Reversión · Bandas estrechas»** (score `+0.27`), solo falla *Rentabilidad ajustada al riesgo* (PF `1.11`). El sistema no fuerza aprobaciones: sin estrategia validada, no opera.

## Arranque rápido

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env      # opcional: XAI_API_KEY, GQ_HOST, GQ_PORT
./quant.sh start          # arranca en http://127.0.0.1:8010
```

El primer arranque tarda ~1 minuto: sincroniza el mercado y lanza la investigación (~40 s en vivo). El panel muestra la pantalla de carga y la API responde desde el inicio (`booted: false`).

```bash
./quant.sh status         # proceso, health y resumen de estado
./quant.sh log            # tail -f de logs/server.log
./quant.sh restart
./quant.sh stop
./quant.sh test           # pytest (10 pruebas)
./quant.sh reset --yes    # detiene y archiva data/grokquant.db en data/archive-<ts>/
```

Abrir `http://127.0.0.1:8010`. El puerto y host se cambian con `GQ_HOST` / `GQ_PORT` en `.env` o en `config/settings.yaml`. Documentación interactiva de la API: `http://127.0.0.1:8010/api/docs`.

## Arquitectura

```
Binance USDM (ccxt)  ──┐
                       ▼
               MarketData (15m, fallback sintético etiquetado)
               │
     ┌───────────────┼─────────────────┐
     ▼               ▼                 ▼
  01 Intel       02 Research ──► 03 Validator
  (cada hora)   (02:00 UTC/día)  (tras investigación)
     │                │                 │
     │                ▼                 ▼
     │         Estrategias        04 Portfolio (15 min)
     │         (25 variantes)     (correlación, vol objetivo, pesos)
     │                                  │
     └──────────────┐                   ▼
                    ▼            06 Execution (velas 15m)
               05 CRO ◄───────── señales aprobadas / cartera
          (veto vinculante,
           kill switch, límites)
                    │
                    ▼
           Paper Account (100 USDT)
                    │
                    ▼
          SQLite + FastAPI + UI (00 Jefe de Gabinete: informes y consola)
```

- **Ciclo principal (`gq/desk.py`):** cada 30 s refresca tickers, actualiza la cuenta en papel (stops, trailing, breakeven, time‑stop, TP), ejecuta al agente `execution`, reevalúa `cro`, registra equity y decide tareas programadas.
- **Persistencia:** `data/grokquant.db` (SQLite, WAL) con estrategias, operaciones, señales, equity, eventos e informes y pares clave‑valor de cada agente. Copia diaria en `data/backups/` (se conservan 7); poda: equity no‑warmup >45 días, eventos >60 días, señales >30 días.
- **Interfaz:** `ui/` servido como estáticos por FastAPI en el mismo puerto. Sin frameworks frontend ni CDN; ver `DESIGN.md`.
- **Los siete agentes** (tabla arriba): 00 Jefe de Gabinete, 01 Explorador de Mercados, 02 Investigador de Estrategias, 03 Validador Independiente, 04 Gestor de Cartera, 05 Responsable de Riesgos, 06 Trader de Ejecución.

## Metodología

- **Universo y datos:** `BTC/USDT:USDT`, `ETH/USDT:USDT`, `AAVE/USDT:USDT`, `ARB/USDT:USDT`, `TIA/USDT:USDT`. Velas cerradas de 15 min; `history_days: 60`; caché de mercado 45 s y de funding 300 s.
- **Investigación:** 25 variantes en 6 familias (`momentum_breakout` 5, `trend_following` 4, `mean_reversion` 4, `pullback_continuation` 4, `volatility_expansion` 4, `adaptive_mix` 4). Cada variante se parametriza sobre indicadores (EMA, RSI, MACD, ATR, ADX, Bandas de Bollinger, Donchian, volumen) y se puntúa con una fórmula compuesta por Sharpe, PnL neto, PF, consistencia, drawdown y actividad.
- **Siete pruebas de investigación** (`research.py`, corte train/OOS interno 70/30): rentabilidad neta tras costes, drawdown máximo ≤ 12 %, estabilidad entre mercados y periodos, validación OOS interna, resistencia a cambios de parámetros (≥ 60 % vecinos positivos), simulación Monte Carlo (500 runs; P5 ≥ −6 %, prob. beneficio ≥ 55 %) y rentabilidad ajustada al riesgo (Sharpe ≥ 0.55, PF ≥ 1.15, ≥ 16 ops).
- **Sólo** las que pasan las 7 se convierten en `CANDIDATE`.
- **Validador independiente** (`validator.py`, 7 comprobaciones): muestra suficiente, rentabilidad OOS, profit factor, Sharpe OOS, drawdown OOS, estabilidad OOS y deflated Sharpe ≥ 0.90; aplica costes × 1.5 y exige ventana OOS no vista. Resultado persistido: `APPROVED` o `REJECTED_VALIDATION`.

## Configuración y seguridad

- Todo en `config/settings.yaml` (riesgo, investigación, cartera, datos, informes, LLM, servidor). `gq/config.py` expone un `DotDict` mutable con validación de entorno.
- `.env` (no versionado) se carga solo desde `quant.sh`: `XAI_API_KEY`, `XAI_MODEL`, `GQ_HOST`, `GQ_PORT`. `GQ_DATA_DIR`/`GQ_LOG_DIR`/`GQ_LOG_LEVEL` también se respetan.
- La UI y la API escuchan por defecto en `127.0.0.1:8010`. **No hay autenticación**: no exponer fuera de localhost sin añadir capa de acceso.
- Solo *paper trading*: no existen claves de exchange ni envío de órdenes reales.
- La clave de xAI nunca se escribe en logs, base de datos, informes ni respuestas; `redact()` limpia patrones sensibles en eventos de error.

## API

| Método | Ruta | Descripción |
|---|---|---|
| `GET` | `/api/health` | `{ok, version, paper, booted, running, source, ts, boot_error}` |
| `GET` | `/api/state` | Estado completo para el panel |
| `GET` | `/api/reports/{report_id}` | Informe completo (`id`, `ts`, `kind`, `title`, `body` Markdown). 404 si no existe. |
| `POST` | `/api/reports/generate` | `{"kind":"morning"\|"evening"}` → `{ok, id, kind, title}`. |
| `POST` | `/api/command` | `{"command":"KILL"\|"PAUSE"\|"RESUME", "reason":"…"}`. |
| `POST` | `/api/ask` | `{"question":"…"}` (máx. 600 caracteres) → `{answer}`. Preguntas directas de control (`kill`, `pausa`, `resume`…) ejecutan el comando. |
| `GET` | `/api/market/{base}?limit=180` | Velas y métricas del activo (`base` p. ej. `BTC`; `limit` 40–500). |
| `GET` | `/api/agents` | Snapshot de los siete agentes. |
| `GET` | `/api/docs` | Swagger UI (generado por FastAPI). |

La consola `ask` reconoce intenciones en español: estado, riesgo (drawdown, exposición, límites, bloqueos), posiciones, operaciones/señales, mercado/régimen, estrategias/cartera, investigación y rechazos, «por qué no opera», ayuda y órdenes directas.

## Licencia

**Todos los derechos reservados.** Este proyecto se publica como copia de referencia del autor. Queda prohibida la redistribución, la copia, la apropiación, la modificación y la creación de obras derivadas sin autorización escrita. Consulta [`LICENSE`](LICENSE).

Diseño de la interfaz: ver `DESIGN.md`. Guía para agentes que trabajen en este repositorio: ver `AGENTS.md`.
