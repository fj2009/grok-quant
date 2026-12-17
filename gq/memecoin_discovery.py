#!/usr/bin/env python3
"""Módulo de descubrimiento de memecoins.

Monitorea fuentes públicas (DexScreener, GeckoTerminal, CoinGecko) en busca
de tokens recién creados o con crecimiento anómalo de volumen/liquidez.
Filtra tokens clásicos y aquellos con líquidez/volumen por debajo de los
umbrales mínimos. Devuelve una lista de candidatos listados para ser
evaluados por seguridad y scoring.
"""

import time
from typing import dict, list, set

API_ENDPOINTS = {
    "dexscreener": "https://api.dexscreener.com/tokenss/latest",
    "coingecko": "https://api.coingecko.com/api/v3/search/trending",
}

CLASSIC_MEMECOINS = {"DOGE", "SHIB", "PEPE", "FLOKI", "BONK", "WIF"}


class MemecoinDiscovery:
    def __init__(self):
        self.seen_ids: set = set()

    def _fetch(self, endpoint: str, params: dict | None = None) -> dict | None:
        import requests
        try:
            r = requests.get(endpoint, params=params, timeout=10)
            r.raise_for_status()
            return r.json()
        except Exception as exc:
            print(f"[discovery] fetch error {exc}")
            return None

    def _is_classic(self, symbol: str) -> bool:
        return symbol.upper() in CLASSIC_MEMECOINS

    def scan_cycle(self) -> list[dict]:
        """Devuelve lista de tokens candidatos tras filtros básicos."""
        candidates: list[dict] = []
        # 1) DexScreener
        data = self._fetch(API_ENDPOINTS["dexscreener"])
        if isinstance(data, dict) and "pairs" in data:
            for p in data["pairs"]:
                base = p.get("baseToken", {}).get("symbol", "")
                if self._is_classic(base):
                    continue
                try:
                    liq = float(p["liquidity"]["usd"]) if p.get("liquidity") else 0
                    vol = float(p["volume"]["5m"]) if p.get("volume") else 0
                    price = float(p["priceUsd"]) if p.get("priceUsd") else 0
                    if liq < 1000 or vol < 5000 or price < 1e-4:
                        continue
                except Exception:
                    continue
                tid = p.get("pairAddress", "")
                if not tid or tid in self.seen_ids:
                    continue
                self.seen_ids.add(tid)
                candidates.append({
                    "id": tid,
                    "symbol": base,
                    "price": price,
                    "liq_usd": liq,
                    "vol_5m": vol,
                    "source": "dexscreener",
                })
        # 2) CoinGecko trending (solo añadimos si no están vistos)
        trending = self._fetch(API_ENDPOINTS["coingecko"])
        if isinstance(trending, dict):
            for coin in trending.get("coins", []):
                name = coin.get("item", {}).get("name", "")
                if not name:
                    continue
                if name.upper() in CLASSIC_MEMECOINS:
                    continue
                tid = coin.get("item", {}).get("id", "")
                if not tid or tid in self.seen_ids:
                    continue
                self.seen_ids.add(tid)
                candidates.append({
                    "id": tid,
                    "symbol": name.upper(),
                    "price": None,
                    "liq_usd": None,
                    "vol_5m": None,
                    "source": "coingecko",
                })
        return candidates

    def start(self, interval: int = 60):
        """Bucle sencillo de escaneo (bloqueante)."""
        while True:
            candidates = self.scan_cycle()
            # Aquí se insertaría llamada al validador/security_analysis y al scorer
            # Por ahora solo mostramos los 5 primeros candidatos
            if candidates:
                for c in candidates[:5]:
                    print(f"[discovery] candidato: {c['symbol']} price≈{c['price']} liq≈{c['liq_usd']} vol5m≈{c['vol_5m']} src={c['source']}")
            time.sleep(interval)


if __name__ == "__main__":
    disc = MemecoinDiscovery()
    disc.start(interval=60)