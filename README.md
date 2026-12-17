<div align="center">
  <img src="ui/favicon.svg" width="72" height="72" alt="Logotipo de GROK QUANT">
  <h1>GROK QUANT</h1>
  <p><strong>Paper trading autónomo. Sin sorpresas.</strong><br>
  Mesa de siete agentes que investiga, valida, gestiona riesgo y ejecuta sobre 100 USDT simulados. Sin órdenes reales, sin claves de exchange y sin CDN.</p>
  <p>
    <a href="http://127.0.0.1:8010/"><img src="https://img.shields.io/badge/Panel_local-0B0C0E?style=for-the-badge&amp;labelColor=D98E5A" alt="Panel local"></a>
    <img src="https://img.shields.io/badge/Python-3.14-3776AB?style=for-the-badge&amp;labelColor=0B0C0E" alt="Python 3.14">
    <img src="https://img.shields.io/badge/FastAPI-0.168-009485?style=for-the-badge&amp;labelColor=0B0C0E" alt="FastAPI">
    <img src="https://img.shields.io/badge/Binance_USDM-En_vivo-F0B90B?style=for-the-badge&amp;labelColor=0B0C0E" alt="Binance USDM en vivo">
    <img src="https://img.shields.io/badge/Ollama-IA_local-7FD6B2?style=for-the-badge&amp;labelColor=0B0C0E" alt="Ollama local">
    <img src="https://img.shields.io/badge/Licencia-Propietaria-D98E5A?style=for-the-badge&amp;labelColor=0B0C0E" alt="Licencia propietaria">
  </p>
</div>

<table>
  <tr>
    <td width="72%" valign="top">
      <a href="http://127.0.0.1:8010/">
        <img src="docs/screenshots/desktop-home.png" alt="Panel de GROK QUANT en escritorio" width="100%">
      </a>
    </td>
    <td width="28%" valign="top">
      <a href="http://127.0.0.1:8010/">
        <img src="docs/screenshots/mobile-home.png" alt="Panel de GROK QUANT en móvil" width="100%">
      </a>
    </td>
  </tr>
</table>

## La mesa

**GROK QUANT** es un sistema de *paper trading* 24/7: observa Binance USDM, investiga 25 variantes de estrategia en seis familias, las somete a siete pruebas, reparte capital entre las aprobadas y ejecuta en papel con comisiones, slippage y funding. Todo se guarda en SQLite y se sirve en un panel oscuro propio, sin frameworks frontend ni peticiones a terceros.

Hoy, con datos reales, hay **25 variantes rechazadas y 0 aprobadas**: la mesa permanece en **NO TRADE**. No se relajan umbrales ni se inventan operaciones para maquillar el resultado.

## Qué incluye

- **Siete agentes numerados** del 00 al 06: Jefe de Gabinete, Inteligencia, Investigación, Validación, Cartera, Riesgo y Ejecución, cada uno con permisos acotados.
- **Investigación honesta**: 25 variantes en 6 familias, corte entrenamiento/OOS, sensibilidad de parámetros, Monte Carlo y Sharpe deflacionado.
- **Veto vinculante del CRO**: límites por operación, pérdida diaria, drawdown, exposición, correlación y liquidez; nadie puede anularlo.
- **Ejecución en papel**: stop, breakeven, take-profit, trailing ATR y time-stop, con costes realistas y capital simulado de 100 USDT.
- **Narrativa sin clave**: Ollama local (`qwen2.5-coder:3b-32k`) reescribe solo las respuestas de la consola; si no está, todo sigue en modo determinista.
- **Panel editorial oscuro**: equity y velas en Canvas, mapa de correlaciones, informes Markdown, consola `ask`, KILL con confirmación y fuentes vendorizadas.
- **Persistencia local**: SQLite con WAL, copia diaria, poda automática y `origin` para distinguir calentamiento de operaciones reales simuladas.
- **Dos comandos para arrancar**: entorno listo y servicio en segundo plano, sin build ni configuración previa.

## Stack

| Capa | Elección |
| --- | --- |
| Backend | Python 3.14, FastAPI y uvicorn |
| Datos | ccxt (Binance USDM) con fallback sintético determinista |
| Cálculo | pandas, numpy, backtests vectorizados y Monte Carlo |
| Persistencia | SQLite con WAL |
| IA | Ollama local compatible con OpenAI; Grok opcional con `XAI_API_KEY` |
| Interfaz | HTML, CSS y JavaScript vanilla; Canvas puro y fuentes locales |
| Control | `install.sh`, `start.sh` y `quant.sh` |
| Diseño | Sistema documentado en [`DESIGN.md`](DESIGN.md) |

## Estructura

```text
.
├── install.sh              # Instalación en un comando
├── start.sh                # Arranque en un comando
├── quant.sh                # start | stop | restart | status | log | test | reset
├── config/settings.yaml    # Toda la configuración
├── gq/                     # Mesa, agentes, backtest, métricas, mercado y LLM
├── ui/                     # Panel SPA, estilos, fuentes y favicon
├── tests/                  # 10 pruebas pytest
├── docs/screenshots/       # Capturas de escritorio y móvil
├── AGENTS.md               # Guía para agentes
├── DESIGN.md               # Dirección visual
├── LICENSE                 # Licencia propietaria estricta
└── README.md
```

## Puesta en marcha

Tras clonar el repositorio:

```bash
./install.sh   # crea .venv, instala dependencias y prepara .env
./start.sh     # lanza la mesa en segundo plano
```

Abrir [http://127.0.0.1:8010](http://127.0.0.1:8010). La API responde desde el primer momento y el panel muestra el progreso mientras sincroniza mercado e investigación (~1 minuto la primera vez).

```bash
git clone https://github.com/fj2009/grok-quant.git
cd grok-quant
./install.sh
./start.sh
```

## Uso diario

```bash
./quant.sh status   # proceso, salud y resumen
./quant.sh log      # seguir el registro
./quant.sh restart
./quant.sh stop
./quant.sh test     # 10 pruebas, ~13 s
./quant.sh reset --yes
```

**Consola:** escribe en «Pregunta al Jefe de Gabinete…» o usa `POST /api/ask`:

```bash
curl -s http://127.0.0.1:8010/api/ask \
  -H 'Content-Type: application/json' \
  -d '{"question":"¿Por qué no opera el sistema?"}'
```

**API:** `/api/health`, `/api/state`, `/api/agents`, `/api/market/{base}`, `/api/reports/{id}`, `/api/reports/generate`, `/api/command`. Documentación interactiva en [`/api/docs`](http://127.0.0.1:8010/api/docs).

## Calidad aplicada

- **Diez pruebas automáticas** con datos sintéticos deterministas: indicadores, estrategias, backtests, métricas, API y flujo investigación → validación → cartera.
- **Modo dado honesto**: la fuente efectiva (`live`, `synthetic` o `mixed`) se etiqueta siempre en el panel y en la API.
- **Sin red en la interfaz**: cero CDN, tipografías locales, Canvas sin librerías y Markdown escapado antes de pintarse.
- **Bajo consumo**: modelo local de 3B solo bajo demanda, contexto limitado y ciclo de mesa de 30 s.
- **Accesibilidad**: foco visible, botones etiquetados, `aria-label` en gráficos y respeto a `prefers-reduced-motion`.
- **Seguridad local**: escucha en `127.0.0.1:8010`, sin autenticación; no exponer a una red sin añadir una capa de acceso.

## Estado verificado · 17/12/2026

| Campo | Dato |
| --- | --- |
| Versión | `1.0.0` |
| Fuente | Binance USDM en vivo (`ccxt`) |
| Equity simulada | `100,00 USDT` |
| Operaciones | `0` |
| Variantes | `25` en `6` familias |
| Candidatas / aprobadas / rechazadas | `0 / 0 / 25` |
| Cartera | **NO TRADE** — sin estrategias aprobadas |
| Narrativa | Ollama local, sin clave |
| Control | `kill=false`, `paused=false` |

## Licencia

**Propietaria y estricta.** El código, el diseño, las estrategias, la documentación y los recursos originales son © 2026 **fj2009 (ItoxCard)**. Se publican como copia de referencia: no se autoriza su redistribución, copia, apropiación, modificación ni uso en proyectos de terceros sin permiso escrito del autor. La publicación del repositorio no concede derechos de uso. Condiciones completas en [`LICENSE`](LICENSE).

Las dependencias de terceros y las fuentes tipográficas conservan sus propias licencias.

## Notas

- La narrativa con IA local necesita Ollama en `127.0.0.1:11434` con `qwen2.5-coder:3b-32k`; sin él, la consola responde de forma determinista.
- El resultado actual de **NO TRADE** es intencionado: las 25 variantes no superan los filtros de robustez con 60 días de histórico.
- El panel no tiene autenticación: está pensado para uso local en `127.0.0.1`.

## Créditos

- Diseño y desarrollo: **fj2009 (ItoxCard)**.
- Tipografías: Instrument Serif, Sora y JetBrains Mono, vendorizadas en `ui/assets/fonts/`.
- Datos de mercado: Binance USDM vía `ccxt`.
- Narrativa local: Ollama con `qwen2.5-coder:3b-32k`.

---

<div align="center">
  <sub>© 2026 GROK QUANT · Paper trading 100% simulado.<br>Código y diseño © 2026 fj2009 (ItoxCard) · Licencia propietaria estricta.</sub>
</div>
