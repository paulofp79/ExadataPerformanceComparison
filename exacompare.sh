#!/usr/bin/env bash
# =====================================================================================================
# exacompare.sh - start / stop / status / restart the ExaCompare web app in the background
# =====================================================================================================
#   bash exacompare.sh start   [port] [extra options]   e.g.  bash exacompare.sh start 8060 --demo
#   bash exacompare.sh status  [port]
#   bash exacompare.sh stop    [port]
#   bash exacompare.sh restart [port] [extra options]
#   bash exacompare.sh log     [port]                    follow the log (Ctrl+C to quit)
#
# Default port 8050 (or EXACOMPARE_PORT). Listens on 127.0.0.1 only (EXACOMPARE_HOST to change it).
# Extra options go straight to "python -m app", e.g.:
#   bash exacompare.sh start 8050 --timeout 900
#   bash exacompare.sh start 8050 --thick --lib-dir /opt/oracle/instantclient_23_5
# Each port is a separate instance: its PID file and log are run/exacompare_<port>.pid / .log
# =====================================================================================================

set -u
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CMD="${1:-help}"
PORT="${2:-${EXACOMPARE_PORT:-8050}}"
shift $(( $# >= 2 ? 2 : $# ))
EXTRA=("$@")
HOST="${EXACOMPARE_HOST:-127.0.0.1}"
PY="$DIR/.venv/bin/python"
RUN="$DIR/run"
PIDFILE="$RUN/exacompare_${PORT}.pid"
LOG="$RUN/exacompare_${PORT}.log"

case "$PORT" in ''|*[!0-9]*) echo "ERROR: port must be a number, e.g.: bash $0 $CMD 8060" >&2; exit 1 ;; esac

running() { [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE" 2>/dev/null)" 2>/dev/null; }

probe() {   # probe <scheme> <path>: print the body; HTTPS uses a self-signed certificate, so no verification
  "$PY" -c "
import ssl, sys, urllib.error, urllib.request
try:
    r = urllib.request.urlopen('$1://127.0.0.1:${PORT}$2', timeout=3, context=ssl._create_unverified_context())
except urllib.error.HTTPError as e:   # e.g. 401 when login is on: the server answers, print its body
    sys.stdout.write(e.read().decode()); sys.exit(0 if '$2' != '/api/health' else 1)
sys.stdout.write(r.read().decode())" 2>/dev/null
}

SCHEME=""
http_ok() {   # the app answers on its port (HTTPS when it listens on the network, else HTTP)
  for s in http https; do
    if probe "$s" /api/health >/dev/null; then SCHEME=$s; return 0; fi
  done
  return 1
}

port_busy() {
  "$PY" - "$PORT" <<'PYEOF' 2>/dev/null
import socket, sys
s = socket.socket(); s.settimeout(1)
sys.exit(0 if s.connect_ex(("127.0.0.1", int(sys.argv[1]))) == 0 else 1)
PYEOF
}

start() {
  [ -x "$PY" ] || { echo "ERROR: $PY not found - create the virtualenv first:"; echo "  cd $DIR && make venv"; exit 1; }
  if running; then echo "ExaCompare is already running on port $PORT (pid $(cat "$PIDFILE"))."; exit 0; fi
  if port_busy; then echo "ERROR: port $PORT is already used by another program. Pick another port: bash $0 start <port>"; exit 1; fi
  mkdir -p "$RUN"
  echo "=== $(date '+%Y-%m-%d %H:%M:%S') start: python -m app --host $HOST --port $PORT ${EXTRA[*]:-}" >> "$LOG"
  # Database passwords are never passed here: log in from the browser (or use --demo)
  rm -f "$PIDFILE"
  ( cd "$DIR/backend" && nohup "$PY" -m app --host "$HOST" --port "$PORT" --pidfile "$PIDFILE" "${EXTRA[@]}" \
      >> "$LOG" 2>&1 < /dev/null & ) 2>/dev/null
  for _ in $(seq 1 30); do
    running && http_ok && break
    sleep 0.5
  done
  if running && http_ok; then
    echo "ExaCompare started on port $PORT (pid $(cat "$PIDFILE"))."
    if [ "$HOST" = "127.0.0.1" ]; then
      echo "Open: http://127.0.0.1:$PORT/   (from another machine: ssh -N -L $PORT:127.0.0.1:$PORT $(whoami)@$(hostname))"
    else
      echo "Open: $SCHEME://$(hostname):$PORT/   (login required; create one with: .venv/bin/python -m app set-login)"
    fi
    echo "Log : $LOG"
  else
    echo "ERROR: ExaCompare did not start - last lines of $LOG:"
    tail -15 "$LOG"
    rm -f "$PIDFILE"
    exit 1
  fi
}

stop() {
  if ! running; then echo "ExaCompare is not running on port $PORT."; rm -f "$PIDFILE"; return 0; fi
  local pid; pid=$(cat "$PIDFILE")
  kill -TERM "$pid"
  for _ in $(seq 1 20); do kill -0 "$pid" 2>/dev/null || break; sleep 0.5; done
  if kill -0 "$pid" 2>/dev/null; then kill -KILL "$pid" 2>/dev/null; echo "ExaCompare (pid $pid) did not stop in 10 s - killed."
  else echo "ExaCompare stopped (pid $pid, port $PORT)."; fi
  echo "=== $(date '+%Y-%m-%d %H:%M:%S') stop" >> "$LOG"
  rm -f "$PIDFILE"
}

status() {
  if running; then
    local pid conn; pid=$(cat "$PIDFILE")
    echo "ExaCompare: RUNNING on port $PORT (pid $pid, up $(ps -o etime= -p "$pid" | tr -d ' '))"
    if http_ok; then
      conn=$(probe "$SCHEME" /api/status | "$PY" -c "import json,sys; d=json.load(sys.stdin)
if 'targets' not in d: print('(login required to see them)'); sys.exit()
out=[]
for t,v in d['targets'].items():
    i=v.get('info')
    out.append('%s %s' % (t.upper(), '%s@%s (%s %s, %s)' % (i['user'], i['dsn'], i['db_name'], i['version'], i['mode']) if i else 'not connected'))
print('; '.join(out))" 2>/dev/null)
      echo "Web       : answering on $SCHEME://127.0.0.1:$PORT/"
      echo "Targets   : ${conn:-?}"
    else
      echo "Web       : NOT answering on port $PORT - see $LOG"
    fi
    echo "Log       : $LOG"
  else
    echo "ExaCompare: STOPPED (port $PORT)"
    rm -f "$PIDFILE"
    ls "$RUN"/exacompare_*.pid >/dev/null 2>&1 && { echo "Other instances:"; for f in "$RUN"/exacompare_*.pid; do
      p=$(basename "$f" .pid); p=${p#exacompare_}; kill -0 "$(cat "$f")" 2>/dev/null && echo "  port $p (pid $(cat "$f"))"; done; }
    return 3
  fi
}

case "$CMD" in
  start)   start ;;
  stop)    stop ;;
  status)  status ;;
  restart) stop; start ;;
  log)     [ -f "$LOG" ] && tail -f "$LOG" || echo "No log for port $PORT yet." ;;
  *)       sed -n '5,15p' "$0" | sed 's/^# \{0,1\}//' ;;
esac
