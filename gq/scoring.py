#!/usr/bin/env python3
"""Sistema de puntuación cuantitativa de oportunidades.

Cada token recibe una evaluación de 0 a 100 basada en varios factores.
Los riesgos de seguridad actúan como filtros excluyentes: si safe es False,
el score es 0 independientemente de los demás factores.

Los pesos pueden ajustarse en config/settings.yaml.
"""

from typing import dict, any

WEIGHTS = {
    "liquidity": 0.15,
    "volume_growth": 0.20,
    "buyer_activity": 0.15,
    "holder_growth": 0.15,
    "volatility": -0.10,   # negativo: más volatilidad = menos score
    "momentum": 0.10,
    "contract_security": 0.25,  # si falla seguridad, score → 0 automáticamente
}


def compute_score(candidate: dict, sec_result: dict) -> int:
    """Devuelve entero 0‑100.

    Si sec_result["safe"] es False, retorna 0 de inmediato.
    Los valores numéricos del candidato se esperan normalizados o
    con claves habituales (liq_usd, vol_5m, etc.).
    """
    if not sec_result.get("safe", False):
        return 0

    # extraer valores numéricos del candidato (asumimos que vienen normalizados)
    liq = candidate.get("liq_usd", 0) or 0
    vol = candidate.get("vol_5m", 0) or 0
    # valores sintéticos para demo; en producción vienen de análisis on‑chain
    buyers = vol / (liq + 1e-6) * 100  # ratio buyers‑approx
    holders = liq / 1000  # mera prox‑proxy
    vol_growth = candidate.get("vol_growth_pct", 0) or 0
    holder_growth = candidate.get("holder_growth_pct", 0) or 0
    vola = candidate.get("volatility_30d", 5) or 5  # %

    # normalizaciones simples (0‑1) y combinación
    norm_liq = min(liq / 50000, 1)           # 50k$ como tope “bueno”
    norm_vol = min(vol / 20000, 1)
    norm_buyers = min(buyers / 200, 1)
    norm_holders = min(holders / 50, 1)
    norm_momentum = min(abs(vol_growth) / 200, 1)
    norm_vola = min(vola / 150, 1)   # volatilidad alta penaliza

    score = (
        WEIGHTS["liquidity"] * norm_liq +
        WEIGHTS["volume_growth"] * norm_vol +
        WEIGHTS["buyer_activity"] * norm_buyers +
        WEIGHTS["holder_growth"] * norm_holders +
        WEIGHTS["momentum"] * norm_momentum +
        WEIGHTS["volatility"] * norm_vola
    ) * 100

    return max(0, min(100, int(round(score))))