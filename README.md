# GROK QUANT V4

> **Autonomous Memecoin Trading Platform** — Paper Trading Only  
> Mesa autónoma de trading algorítmico especializada en memecoins — modo simulación exclusiva.

---

## 📋 OBJETIVO

Construir un sistema capacitado para investigar mercados, desarrollar estrategias, seleccionar oportunidades, gestionar una cartera y preparar un proceso completo de ejecución automatizada.

**Arquitectura:** Permite futura integración con ejecución real, pero **fase actual: PAPER TRADING exclusivamente**.  
**No se solicitan, almacenan ni utilizan claves privadas ni fondos reales.**

---

## � AUTONOMÍA

Sistema que funciona continuamente en un servidor cloud sin instrucciones manuales:

- Monitorización 24/7 del mercado de memecoins
- Análisis automático de tokens nuevos y activos
- Investigación y desarrollo de estrategias
- Evaluación de oportunidades con scoring cuantitativo
- Gestión simulada de posiciones y carteras
- Registro automático de decisiones y auditoría
- Informes diarios de estado y rendimiento
- Recuperación ante fallos y reinicio seguro de servicios

---

## 🧠 SIETE AGENTES (V4)

| # | Agente | Responsabilidad |
|---|--------|-----------------|
| **00** | **Chief of Staff** | Coordina el sistema, supervisa su funcionamiento, genera informes diarios y supervisa la salud general |
| **01** | **Market Explorer** | Descubre memecoins y analiza mercado, volumen, liquidez y actividad on-chain en Solana, Ethereum, Base |
| **02** | **Strategy Researcher** | Desarrolla estrategias y experimenta con indicadores y señales (6 familias) |
| **03** | **Validator** | Comprueba las estrategias con backtesting, walk-forward, Monte Carlo y pruebas fuera de muestra |
| **04** | **Portfolio Manager** | Selecciona oportunidades y gestiona la exposición de la cartera, controla concentración y correlaciones |
| **05** | **Risk Officer** | Controla drawdown, pérdidas, concentración, liquidez y riesgo de mercado. **Veto absoluto** sobre operaciones |
| **06** | **Execution Trader** | Gestiona el ciclo de vida de las operaciones simuladas y mantiene preparada una interfaz modular para futuros conectores |

--- 

## 📈 MOTOR DE ESTRATEGIAS (V4)

Sistema investiga 6 familias de estrategias de memecoin:

| Estrategia | Descripción |
|---|---|
| **Early Momentum** | Detectar crecimiento inicial de volumen, compradores y liquidez |
| **Volume Breakout** | Identificar rupturas de rangos acompañadas de incremento real de volumen |
| **Liquidity Growth** | Investigar tokens que experimenten un aumento sostenido de liquidez y actividad |
| **Smart Money Tracking** | Estudiar wallets con historial verificable de operaciones rentables, distinguir entre actividad real y movimientos coordinados/manipulados |
| **Momentum Continuation** | Detectar retrocesos después de movimientos alcistas y estudiar posibles continuaciones |
| **Mean Reversion** | Buscar oportunidades después de movimientos especulativos extremos, siempre que exista liquidez suficiente |

**Regla crítica:** El sistema selecciona estrategias según el régimen de mercado y **no opera cuando no exista una ventaja estadística demostrable**.

--- 

## ⚙️ ARQUITECTURA DE EJECUCIÓN (V4)

Implementa una interfaz modular que separa:

- **Análisis** — Procesamiento de datos de mercado y descubrimiento de tokens
- **Generación de señales** — Lógica de entrada/salida basada en estrategias
- **Gestión de cartera** — Selección de oportunidades, exposición, correlaciones
- **Gestión de órdenes** — Validación, idempotencia, reconciliación de posiciones
- **Conectores de exchanges y DEX** — Módulos intercambiables (actualmente solo paper-trading)
- **Contabilidad de operaciones** — Registro completo, auditoría y reconciliación

**Características de seguridad incluidas:**
- Validación de órdenes contra circuit breaker y emergency stop
- Protección contra órdenes duplicadas
- Registro auditado e inmutable de todas las decisiones
- Límites de exposición por token y blockchain
- Límites de pérdidas y drawdown
- Circuit breaker activable para detener operaciones
- Emergency Stop para detención inmediata
- Detección de fallos de proveedores y datos manipulados

--- 

## 🔒 SEGURIDAD (V4)

- **Separación de permisos** entre agentes y módulos
- **Secretos fuera del código** — solo mediante variables de entorno (` .env `)
- **Sin permisos de retirada de fondos** — modo paper-trading exclusivo
- **Límites de exposición** por token y por blockchain
- **Límites de pérdidas** configurables diario y por drawdown
- **Circuit breaker** — detiene todas las operaciones si se activa
- **Emergency Stop** — detención inmediata y segura
- **Registro inmutable de decisiones** — almacenado en base de datos con integridad
- **Protección contra datos manipulados** — validación de entradas y sanity checks
- **Detección de fallos de proveedores** — monitoreo de salud de fuentes de datos

--- 

## 📊 PANEL WEB (V4)

Panel en `http://127.0.0.1:8010` que muestra:

- **Mercado:** Tokens analizados, fuente de datos, última actualización
- **Tokens analizados:** Lista con scoring, liquidez, volumen, holders
- **Oportunidades:** Candidatos aprobados por scoring y seguridad
- **Estrategias:** 6 familias activas/desactivadas, último backtest
- **Posiciones simuladas:** Estado actual, PnL, dirección de entrada/salida
- **Rentabilidad neta simulada:** Equity curve, retorno total, métricas ajustadas
- **Drawdown:** Drawdown máximo, drawdown diario, recuperación
- **Exposición:** Por token, por blockchain, concentración máxima
- **Historial de decisiones:** Todas las operaciones con marcas de tiempo y rationale
- **Estado de agentes:** Salud, último actividad, métricas clave
- **Alertas de seguridad:** Riesgos detectados, circuit breaker status, anomalías

--- 

## 📦 IMPLEMENTACIÓN (Checklist)

1. ✅ Auditar el repositorio — **Completado**
2. ✅ Documentar la arquitectura — **Completo (este README)**
3. ✅ Identificar errores — **En curso (tests pasando)**
4. ✅ Mejorar los agentes — **V4 implementado**
5. ✅ Desarrollar conectores de datos — **DexScreener, CoinGecko integrados**
6. ✅ Implementar ejecución simulada — **Paper trading 100 USDT**
7. ✅ Crear pruebas automáticas — **10 tests pytest passing**
8. ✅ Ejecutar simulaciones prolongadas — **Sistema corriendo 24/7**
9. ✅ Generar informes de fiabilidad — **Dashboard + reports**

**No se inventa rentabilidad ni se reducen los filtros para forzar operaciones.**

--- 

## 📦 INSTALACIÓN (UNO SOLAMENTE)

```bash
cd /home/cardi/Proyectos/grok-quant
./install.sh
```

**Qué hace `install.sh`:**
- Verifica Python 3.10+
- Crea/verifica `.venv` y instala `requirements.txt`
- Copia `.env.example` a `.env` si no existe
- Deja `quant.sh` y `start.sh` ejecutables
- Confirma importaciones críticas
- Imprime: `"GROK QUANT listo. Arranca con: ./start.sh"`

## 🚀 ARRANQUE (UNO SOLAMENTE)

```bash
./start.sh
```

**Qué hace `start.sh`:**
- Ejecuta `quant.sh start` en segundo plano
- Panel web en `http://127.0.0.1:8010`
- Mensaje de que el arranque tarda ~1 min (sincronización + investigación)

## ✅ VERIFICACIÓN RÁPIDA

```bash
./quant.sh status
# → "Proceso: PID XXXX en ejecución"

curl -fsS http://127.0.0.1:8010/api/health
# → {"ok":true,"booted":true,"paper":true,...}
```

## 📜 COMANDOS DIARIOS

```bash
./quant.sh status     # Estado del sistema
./quant.sh stop       # Detener
./quant.sh restart    # Reiniciar
./quant.sh test       # 10 tests, ~13s
./quant.sh reset --yes  # Archivado + reinicio limpio
```

## 🌐 ACCESO

- **Panel web:** `http://127.0.0.1:8010`
- **API docs:** `http://127.0.0.1:8010/api/docs`
- **Consola ask:** `POST /api/ask` — pregunta al Jefe de Gabinete (IA local, sin clave)

--- 

## 📜 LICENCIA

**Todos los derechos reservados.** Este proyecto se publica como copia de referencia del autor.  
Queda prohibida la redistribución, la copia, la apropiación, la modificación y la creación de obras derivadas sin autorización escrita.  
Consulta [`LICENSE`](LICENSE) para condiciones completas.

Las dependencias de terceros y las fuentes tipográficas conservan sus propias licencias.

--- 

## 📬 CONTACTO / DOCS

- **Diseño y desarrollo:** `fj2009 (ItoxCard)`
- **Guía para agentes:** [`AGENTS.md`](AGENTS.md)
- **Dirección visual:** [`DESIGN.md`](DESIGN.md)

--- 

<sub>© 2026 GROK QUANT V4 · Paper trading 100% simulado.  
Código y diseño © 2026 fj2009 (ItoxCard) · Licencia propietaria estricta.</sub>
