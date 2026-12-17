from __future__ import annotations

AGENT_DEFS = {
    "chief": {
        "code": "00", "name": "Jefe de Gabinete",
        "role": "Coordina al equipo, supervisa el sistema, genera los dos informes diarios y ejecuta el comando KILL.",
        "cadence": "Continua · informes 08:00 y 20:00 UTC",
        "permissions": "Coordinar, informar y detener. No ejecuta órdenes ni puede anular el veto de riesgos.",
    },
    "intel": {
        "code": "01", "name": "Explorador de Mercados",
        "role": "Analiza tendencia, volatilidad, Hurst, RSI, MACD, ATR, ADX, volumen, correlaciones, funding y liquidez.",
        "cadence": "Cada hora",
        "permissions": "Solo lectura de mercado y publicación de informes. Nunca recomienda ni ejecuta operaciones.",
    },
    "research": {
        "code": "02", "name": "Investigador de Estrategias",
        "role": "Seis subagentes independientes descubren estrategias, las ajustan y las someten a siete pruebas.",
        "cadence": "Cada noche · 02:00 UTC",
        "permissions": "Investigar y proponer. No aprueba sus propias estrategias ni toca límites de riesgo.",
    },
    "validator": {
        "code": "03", "name": "Validador Independiente",
        "role": "Audita las candidatas con datos no vistos, costes ×1,5, deflated Sharpe y Monte Carlo.",
        "cadence": "Tras cada investigación",
        "permissions": "Solo APPROVED o REJECTED. No puede modificar estrategias ni parámetros.",
    },
    "portfolio": {
        "code": "04", "name": "Gestor de Cartera",
        "role": "Elimina exposiciones redundantes, mide correlaciones y reparte capital con volatilidad objetivo.",
        "cadence": "Cada 15 minutos",
        "permissions": "Asignar pesos entre estrategias aprobadas. No ejecuta órdenes ni modifica riesgos.",
    },
    "cro": {
        "code": "05", "name": "Responsable de Riesgos",
        "role": "Controla riesgo por operación, pérdida diaria, drawdown, exposición, correlación y liquidez.",
        "cadence": "En cada señal y en cada ciclo",
        "permissions": "Veto definitivo y parada automática. Ningún agente puede anular sus decisiones.",
    },
    "execution": {
        "code": "06", "name": "Trader de Ejecución",
        "role": "Ejecuta en papel únicamente las órdenes aprobadas y registra precio, comisiones, funding y slippage.",
        "cadence": "En cada vela de 15m",
        "permissions": "Ejecutar órdenes aprobadas. No cambia parámetros de riesgo ni decide estrategias.",
    },
}

AGENT_ORDER = ["chief", "intel", "research", "validator", "portfolio", "cro", "execution"]
