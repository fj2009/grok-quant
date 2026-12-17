#!/usr/bin/env bash
# GROK QUANT · control del servicio de paper trading
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$DIR"

PY="$DIR/.venv/bin/python"
DATA_DIR="${GQ_DATA_DIR:-$DIR/data}"
LOG_DIR="${GQ_LOG_DIR:-$DIR/logs}"
PID_FILE="$DATA_DIR/desk.pid"
LOG_FILE="$LOG_DIR/server.log"
HOST="${GQ_HOST:-127.0.0.1}"
PORT="${GQ_PORT:-8010}"
URL="http://$HOST:$PORT"

mkdir -p "$DATA_DIR" "$LOG_DIR"

cargar_env() {
  if [ -f "$DIR/.env" ]; then
    set -a
    # shellcheck disable=SC1091
    . "$DIR/.env"
    set +a
    HOST="${GQ_HOST:-$HOST}"
    PORT="${GQ_PORT:-$PORT}"
    URL="http://$HOST:$PORT"
  fi
}

pid_vivo() {
  if [ -f "$PID_FILE" ]; then
    local pid
    pid="$(cat "$PID_FILE" 2>/dev/null || true)"
    if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
      echo "$pid"
      return 0
    fi
  fi
  return 1
}

esperar_api() {
  local intentos="${1:-40}"
  for _ in $(seq 1 "$intentos"); do
    if curl -fsS --max-time 2 "$URL/api/health" >/dev/null 2>&1; then
      return 0
    fi
    sleep 0.5
  done
  return 1
}

cmd_start() {
  if [ ! -x "$PY" ]; then
    echo "No existe $PY. Crea el entorno: python3 -m venv .venv && .venv/bin/pip install -r requirements.txt" >&2
    exit 1
  fi
  cargar_env
  local pid
  if pid="$(pid_vivo)"; then
    echo "GROK QUANT ya está arrancado (PID $pid) en $URL"
    return 0
  fi
  rm -f "$PID_FILE"
  nohup "$PY" -m gq.server >> "$LOG_FILE" 2>&1 &
  pid=$!
  echo "$pid" > "$PID_FILE"
  if esperar_api 50; then
    echo "GROK QUANT arrancado (PID $pid) en $URL"
    echo "Nota: la sincronización inicial con el mercado y la investigación pueden tardar ~1 minuto; el panel muestra el progreso."
  else
    echo "El proceso $pid no respondió en $URL. Últimas líneas de $LOG_FILE:" >&2
    tail -n 20 "$LOG_FILE" >&2 || true
    exit 1
  fi
}

cmd_stop() {
  local pid
  if ! pid="$(pid_vivo)"; then
    rm -f "$PID_FILE"
    echo "GROK QUANT no está en ejecución."
    return 0
  fi
  kill "$pid" 2>/dev/null || true
  for _ in $(seq 1 30); do
    if ! kill -0 "$pid" 2>/dev/null; then
      break
    fi
    sleep 0.5
  done
  if kill -0 "$pid" 2>/dev/null; then
    kill -9 "$pid" 2>/dev/null || true
  fi
  rm -f "$PID_FILE"
  echo "GROK QUANT detenido (PID $pid)."
}

cmd_status() {
  cargar_env
  local pid
  if pid="$(pid_vivo)"; then
    echo "Proceso: PID $pid en ejecución"
  else
    echo "Proceso: detenido"
  fi
  "$PY" - "$URL" <<'PY'
import json
import sys
import urllib.request

base = sys.argv[1]


def get(path):
    with urllib.request.urlopen(base + path, timeout=5) as resp:
        return json.load(resp)


try:
    health = get("/api/health")
except Exception:
    print(f"API: sin respuesta en {base}")
    raise SystemExit(0)

print("API:", "ok" if health.get("ok") else "error", "| versión", health.get("version"),
      "| booted", health.get("booted"), "| datos", health.get("source"), "| paper", health.get("paper"))
if not health.get("booted"):
    print("Arrancando: la sincronización inicial y la investigación tardan ~1 minuto.")
    raise SystemExit(0)

d = get("/api/state")
a = d.get("account", {})
c = d.get("control", {})
k = d.get("counts", {})
r = d.get("research", {})
v = d.get("validation", {})
p = d.get("portfolio", {})
print(f"Cuenta: equity {float(a.get('equity', 0)):.2f} USDT · ops {k.get('trades', 0)} · "
      f"control kill={c.get('kill')} paused={c.get('paused')}")
print(f"Estrategias: {k.get('strategies', 0)} · aprobadas {k.get('approved', 0)} · "
      f"candidatas {k.get('candidates', 0)} · rechazadas {k.get('rejected', 0)}")
print(f"Investigación: {r.get('trials', 0)} variantes · fuente {r.get('source', '—')} · "
      f"validación {v.get('approved', 0)}/{v.get('tested', 0)}")
print(f"Cartera: {p.get('note') or ('en NO TRADE' if not p.get('allocations') else 'con estrategias activas')}")
PY
}

cmd_reset() {
  if [ "${1:-}" != "--yes" ]; then
    echo "Esto detiene el servicio y archiva la base de datos actual en data/archive-<fecha>/." >&2
    echo "Repite con: ./quant.sh reset --yes" >&2
    exit 1
  fi
  cmd_stop
  local stamp
  stamp="$(date -u +%Y%m%dT%H%M%SZ)"
  mkdir -p "$DATA_DIR/archive-$stamp"
  shopt -s nullglob
  local files=("$DATA_DIR"/grokquant.db*)
  if [ "${#files[@]}" -gt 0 ]; then
    mv "${files[@]}" "$DATA_DIR/archive-$stamp/"
    echo "Base de datos archivada en $DATA_DIR/archive-$stamp/"
  else
    echo "No había base de datos que archivar."
  fi
  rmdir "$DATA_DIR/archive-$stamp" 2>/dev/null || true
}

cmd_log() {
  cargar_env
  touch "$LOG_FILE"
  echo "--- $LOG_FILE (Ctrl+C para salir) ---"
  tail -n 60 -f "$LOG_FILE"
}

case "${1:-}" in
  start)   cmd_start ;;
  stop)    cmd_stop ;;
  restart) cmd_stop; cmd_start ;;
  status)  cmd_status ;;
  log|logs) cmd_log ;;
  reset)   shift; cmd_reset "${1:-}" ;;
  test)    "$PY" -m pytest -q "${@:2}" ;;
  *)
    echo "Uso: ./quant.sh {start|stop|restart|status|log|test|reset [--yes]}"
    exit 2
    ;;
esac
