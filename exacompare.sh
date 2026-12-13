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

# Who listens on the port: "pid<TAB>cwd<TAB>command", from /proc (no ss/lsof needed; root sees every process).
listener() {
  local py=python3; [ -x "$PY" ] && py=$PY
  "$py" - "$PORT" <<'PYEOF' 2>/dev/null
import glob, os, sys
port = int(sys.argv[1])
inodes = set()
for f in ("/proc/net/tcp", "/proc/net/tcp6"):
    try:
        for line in open(f).read().splitlines()[1:]:
            p = line.split()
            if p[3] == "0A" and int(p[1].rsplit(":", 1)[1], 16) == port:   # 0A = LISTEN
                inodes.add(p[9])
    except OSError:
        pass
for fd in glob.glob("/proc/[0-9]*/fd/*"):
    try:
        link = os.readlink(fd)
    except OSError:
        continue
    if link.startswith("socket:[") and link[8:-1] in inodes:
        pid = fd.split("/")[2]
        try:
            cmd = open(f"/proc/{pid}/cmdline", "rb").read().replace(b"\0", b" ").decode(errors="replace").strip()
            cwd = os.readlink(f"/proc/{pid}/cwd")
        except OSError:
            cmd, cwd = "?", "?"
        print(f"{pid}\t{cwd}\t{cmd}")
        break
PYEOF
}

# ExaCompare answers /api/health with "exacompare" (or, before that field existed, is "python -m app" run from backend/)
is_exacompare() {   # is_exacompare <cwd> <command>
  case "$2" in *"-m app"*) ;; *) return 1 ;; esac
  [ "$1" = "$DIR/backend" ] && return 0
  for s in http https; do probe "$s" /api/health | grep -q '"version"' && return 0; done
  return 1
}

alive() { kill -0 "$1" 2>/dev/null && ! ps -o stat= -p "$1" 2>/dev/null | grep -q '^Z'; }   # zombies count as gone

PID=""
running() {   # sets PID; adopts an ExaCompare started without this script's PID file (e.g. after the file was lost)
  if [ -f "$PIDFILE" ] && alive "$(cat "$PIDFILE" 2>/dev/null)"; then PID=$(cat "$PIDFILE"); return 0; fi
  local l pid cwd cmd
  l=$(listener) || true
  [ -n "$l" ] || return 1
  IFS=$'\t' read -r pid cwd cmd <<< "$l"
  if is_exacompare "$cwd" "$cmd"; then
    PID=$pid; mkdir -p "$RUN"; echo "$PID" > "$PIDFILE"
    ADOPTED="(found listening on port $PORT; its PID file was missing)"
    return 0
  fi
  return 1
}
ADOPTED=""

probe() {   # probe <scheme> <path>: print the body; HTTPS uses a self-signed certificate, so no verification
  "$PY" -c "
import ssl, sys, urllib.error, urllib.request
try:
    # never through http_proxy/https_proxy: this is our own server on 127.0.0.1
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}),
                                         urllib.request.HTTPSHandler(context=ssl._create_unverified_context()))
    r = opener.open('$1://127.0.0.1:${PORT}$2', timeout=3)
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
  if running; then
    echo "ExaCompare is already running on port $PORT (pid $PID) $ADOPTED"
    echo "To restart it with new options: bash $0 restart $PORT ${EXTRA[*]:-}"; exit 0
  fi
  if port_busy; then
    local l; l=$(listener) || true
    echo "ERROR: port $PORT is already used by another program${l:+: pid ${l%%$'\t'*} (${l##*$'\t'})}."
    echo "Pick another port: bash $0 start <port>"; exit 1
  fi
  mkdir -p "$RUN"
  echo "=== $(date '+%Y-%m-%d %H:%M:%S') start: python -m app --host $HOST --port $PORT ${EXTRA[*]:-}" >> "$LOG"
  # Database passwords are never passed here: log in from the browser (or use --demo)
  rm -f "$PIDFILE"
  # exec: the background subshell becomes the server, so nothing else keeps the caller's terminal or pipe open
  ( cd "$DIR/backend" || exit 1
    exec nohup "$PY" -m app --host "$HOST" --port "$PORT" --pidfile "$PIDFILE" "${EXTRA[@]}" >> "$LOG" 2>&1 < /dev/null
  ) > /dev/null 2>&1 &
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
    echo "ERROR: ExaCompare did not answer on port $PORT within 15 s - last lines of $LOG:"
    tail -15 "$LOG"
    # do not leave a half-started server behind without its PID file
    if [ -f "$PIDFILE" ] && alive "$(cat "$PIDFILE")"; then kill -TERM "$(cat "$PIDFILE")" 2>/dev/null; echo "(stopped pid $(cat "$PIDFILE"))"; fi
    rm -f "$PIDFILE"
    exit 1
  fi
}

stop() {
  if ! running; then
    echo "ExaCompare is not running on port $PORT."; rm -f "$PIDFILE"
    local l; l=$(listener) || true
    [ -n "$l" ] && echo "(port $PORT is used by another program: pid ${l%%$'\t'*}, ${l##*$'\t'})"
    return 0
  fi
  local pid=$PID
  kill -TERM "$pid"
  for _ in $(seq 1 20); do alive "$pid" || break; sleep 0.5; done
  if alive "$pid"; then kill -KILL "$pid" 2>/dev/null; echo "ExaCompare (pid $pid) did not stop in 10 s - killed."
  else echo "ExaCompare stopped (pid $pid, port $PORT)."; fi
  echo "=== $(date '+%Y-%m-%d %H:%M:%S') stop" >> "$LOG"
  rm -f "$PIDFILE"
}

status() {
  if running; then
    local pid=$PID conn
    echo "ExaCompare: RUNNING on port $PORT (pid $pid, up $(ps -o etime= -p "$pid" | tr -d ' ')) $ADOPTED"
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
    local l; l=$(listener) || true
    [ -n "$l" ] && echo "Port $PORT is used by another program: pid ${l%%$'\t'*} (${l##*$'\t'})"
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
