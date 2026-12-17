#!/usr/bin/env bash
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$DIR"

if ! command -v python3 >/dev/null 2>&1; then
  echo "Falta python3. Instálalo y vuelve a ejecutar ./install.sh" >&2
  exit 1
fi

if ! python3 -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)'; then
  echo "Se necesita Python 3.10 o superior (probado con 3.14)." >&2
  exit 1
fi

if [ ! -x "$DIR/.venv/bin/python" ]; then
  python3 -m venv .venv
fi

.venv/bin/pip install --disable-pip-version-check -q -r requirements.txt

if [ ! -f .env ]; then
  cp .env.example .env
fi

chmod +x quant.sh start.sh install.sh

.venv/bin/python -c 'import fastapi, uvicorn, ccxt, pandas, numpy, yaml, httpx, pytest'

echo "GROK QUANT listo. Arranca con: ./start.sh"
