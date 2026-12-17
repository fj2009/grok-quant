# GROK QUANT

> Una mesa de **paper trading autónoma**, abierta las 24 horas, con siete agentes que investigan, validan, gestionan riesgo y ejecutan sobre capital simulado de **100 USDT**. Sin órdenes reales. Sin claves de exchange. Sin CDN.

**Paper trading** · **IA local gratuita** · **Datos Binance USDM** · **Panel oscuro propio**

---

## Arranque en dos comandos

Tras clonar el repositorio:

```bash
./install.sh    # crea .venv, instala dependencias y prepara .env
./start.sh      # lanza la mesa en segundo plano
```

Abre **`http://127.0.0.1:8010`**. La API responde al instante y el panel muestra la pantalla de arranque mientras sincroniza el mercado y completa la investigación (~1 minuto la primera vez).

> No hace falta configurar nada. Para la narrativa se usa el modelo local `qwen2.5-coder:3b-32k` si Ollama está escuchando en `127.0.0.1:11434`; si no, los agentes responden en modo determinista. Nunca se solicita `XAI_API_KEY`.

---

## Estado verificado · 17/12/2026

| | |
|---|---|
| Versión | `1.0.0` |
| Fuente de datos | `live` (Binance USDM vía ccxt) |
| Equity simulada | `100,00 USDT` |
| Operaciones | `0` |
| Laboratorio | `25` variantes en `6` familias |
| Candidatas / aprobadas / rechazadas | `0 / 0 / 25` |
| Cartera | **NO TRADE** — sin estrategias aprobadas, no se abre riesgo |
| Control | `kill=false`, `paused=false` |
| Narrativa | IA local Ollama, sin clave |

La mejor variante quedó cerca, pero no superó las siete pruebas: **«Expansión · porcentual»** (score `+0,52`, PF `1,15`, DD `1,22%`) falló sensibilidad de parámetros y rentabilidad ajustada al riesgo. El sistema **no relaja umbrales para forzar operaciones**.

---

## Uso diario

```bash
./start.sh        # arrancar
./quant.sh stop   # detener
./quant.sh restart
./quant.sh status # proceso, salud y resumen
./quant.sh log    # seguir logs/desk.log
./quant.sh test   # 10 pruebas
./quant.sh reset --yes
```

Toda la configuración vive en `config/settings.yaml`. `.env` es opcional y solo lo lee `quant.sh`; admite `GQ_HOST`, `GQ_PORT`, `GQ_LLM_MODEL` y, si se cambia el proveedor a `xai`, `XAI_API_KEY`.

### Consola

Escribe en **«Pregunta al Jefe de Gabinete…»** o llama a `POST /api/ask`:

```bash
curl -s http://127.0.0.1:8010/api/ask \
  -H 'Content-Type: application/json' \
  -d '{"question":"¿Por qué no opera el sistema?"}'
```

La respuesta llega con cifras deterministas y narrativa del modelo local. El modelo **nunca** decide aprobaciones, pesos ni órdenes, y solo se consulta cuando preguntas: no hay llamadas periódicas que carguen la CPU.

---

## Cómo funciona

```text
Binance USDM (ccxt) ──┐
                      ▼
             MarketData 15m
        (cache + fallback sintético)
                      │
     ┌────────────────┼─────────────────┐
     ▼                ▼                 ▼
01 Intel        02 Research ──► 03 Validator
 (cada hora)   (02:00 UTC)    (tras investigar)
     │                │                 │
     │                ▼                 ▼
     │         Estrategias        04 Portfolio
     │         (25 variantes)    (correlación y pesos)
     │                                  │
     └──────────────┐                   ▼
                    ▼            06 Execution
             05 CRO ◄───────── señales aprobadas
          (veto vinculante)
                    │
                    ▼
            Paper Account · 100 USDT
                    │
                    ▼
          SQLite + FastAPI +-panel (00 Jefe de Gabinete)
```

**Ciclo de mesa:** 30 s · **Inteligencia:** 60 min · **Cartera:** 15 min · **Investigación:** una pasada diaria · **Informes:** 08:00 y 20:00 UTC.

### Los siete agentes

| # | Agente | Responsabilidad | Permisos |
|---|---|---|---|
| 00 | Jefe de Gabinete | Coordina, redacta informes, atiende la consola y ejecuta KILL | No opera ni anula vetos |
| 01 | Explorador de Mercados | Régimen, volatilidad, RSI/MACD/ATR/ADX, funding y liquidez | Solo lectura y publicación |
| 02 | Investigador de Estrategias | Seis subagentes proponen 25 variantes y aplican siete pruebas | No aprueba ni toca riesgo |
| 03 | Validador Independiente | OOS, costes ×1,5, Sharpe deflacionado y Monte Carlo | Aprueba o rechaza |
| 04 | Gestor de Cartera | Correlaciones y volatilidad objetivo | Asigna pesos, no ejecuta |
| 05 | Responsable de Riesgos | Límites, exposición, drawdown y veto | Veto definitivo |
| 06 | Trader de Ejecución | Ejecuta en papel con comisiones, slippage y funding | No cambia parámetros |

---

## Metodología, en pocas líneas

- **Universo:** BTC, ETH, AAVE, ARB y TIA · velas cerradas de 15 min · 60 días de histórico.
- **Siete pruebas:** PnL neto, drawdown, estabilidad, fuera de muestra, sensibilidad, Monte Carlo y rentabilidad ajustada al riesgo. Solo pasan las que cumplen todas.
- **Validador:** tramo no visto, costes ×1,5, deflated Sharpe ≥ 0,90.
- **Riesgo:** 0,5% por operación, 1,5% pérdida diaria, 3 posiciones, DD máx. 10%, cooldown de 120 min tras 3 pérdidas.
- **Ejecución:** stop 1,5%, breakeven +0,75%, RR 2,0, trailing ATR ×2, máximo 96 velas.
- **Calentamiento:** 14 días de replay solo si hay estrategias aprobadas; no es validación OOS.

---

## API

| Método | Ruta | Uso |
|---|---|---|
| `GET` | `/api/health` | Salud, versión, `booted`, fuente y error de arranque |
| `GET` | `/api/state` | Estado completo del panel |
| `GET` | `/api/reports/{id}` | Informe Markdown |
| `POST` | `/api/reports/generate` | `morning` / `evening` |
| `POST` | `/api/command` | `KILL`, `PAUSE`, `RESUME` |
| `POST` | `/api/ask` | Pregunta a la consola |
| `GET` | `/api/market/{base}` | Velas y métricas del activo |
| `GET` | `/api/agents` | Snapshot de los siete agentes |

Documentación interactiva: `http://127.0.0.1:8010/api/docs`.

> La UI y la API escuchan solo en `127.0.0.1:8010` y no tienen autenticación: no exponerlas a una red sin añadir una capa de acceso.

---

## Estructura

```text
install.sh              Instalación en un comando
start.sh                Arranque en un comando
quant.sh                start | stop | restart | status | log | test | reset
config/settings.yaml    Toda la configuración
gq/                     Mesa, agentes, backtest, métricas, mercado y LLM
ui/                     Panel SPA sin build ni CDN
tests/                  10 pruebas pytest
LICENSE                 Licencia propietaria estricta
```

---

## Licencia

**Todos los derechos reservados.** Este proyecto se publica como copia de referencia del autor. Quedan prohibidas la redistribución, la copia, la apropiación, la modificación y la creación de obras derivadas sin autorización escrita. Consulta [`LICENSE`](LICENSE).

Diseño de interfaz: [`DESIGN.md`](DESIGN.md) · Guía para agentes: [`AGENTS.md`](AGENTS.md)
