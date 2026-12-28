#!/bin/bash
# Checks Redis configuration and app behaviour during a Redis outage. ONLY local (starts its own redis-server on 19381-19383).
# Usage: redis-config.sh            (selftest: bad against good, needs redis-server, redis-cli, python3)
#         redis-config.sh check HOST PORT cache|queue   (reads CONFIG GET of your own instance; never live systems)
R=${REDIS_CLI:-redis-cli}; D="$(cd "$(dirname "$0")" && pwd)"
cfg(){ $R -h "$1" -p "$2" CONFIG GET "$3" | sed -n 2p; }
check(){ # HOST PORT ROLE -> sets variable F (number of gaps)
  local h=$1 p=$2 role=$3 mm pol aof; F=0
  mm=$(cfg $h $p maxmemory); pol=$(cfg $h $p maxmemory-policy); aof=$(cfg $h $p appendonly)
  echo "  maxmemory=$mm policy=$pol appendonly=$aof role=$role"
  if [ "$role" = cache ]; then
    [ "$mm" = 0 ] && { echo "  GAP: no maxmemory (cache grows until OOM)"; F=$((F+1)); }
    case "$pol" in allkeys-*) ;; *) echo "  GAP: policy $pol for a cache (full instance rejects writes)"; F=$((F+1));; esac
  else
    [ "$pol" = noeviction ] || { echo "  GAP: queue with policy $pol (jobs are silently deleted)"; F=$((F+1)); }
    [ "$aof" = yes ] || { echo "  GAP: queue without AOF (loss on restart)"; F=$((F+1)); }
  fi
}
if [ "$1" = check ]; then check $2 $3 $4; [ $F = 0 ] && echo "RESULT: ok" || echo "RESULT: gap"; exit $F; fi
command -v redis-server >/dev/null && command -v $R >/dev/null || { echo "RESULT: unclear (redis-server/redis-cli missing)"; exit 2; }
T=$(mktemp -d); PIDS=""; trap 'kill -CONT $PIDS 2>/dev/null; kill $PIDS 2>/dev/null; rm -rf $T' EXIT
start(){ redis-server --port $1 --save "" --dir $T --daemonize no ${@:2} >/dev/null 2>&1 & echo $! >$T/$1.pid; python3 "$D/wait_port.py" $1; PIDS="$PIDS $(cat $T/$1.pid)"; }
fail=0
echo "== 1. Configuration: cache instance bad (maxmemory 0, noeviction) against good (2mb, allkeys-lru)"
start 19381 ; start 19382 --maxmemory 2mb --maxmemory-policy allkeys-lru
echo "bad:";  check 127.0.0.1 19381 cache; [ $F -gt 0 ] || { echo "  ERROR in test: bad not detected"; fail=1; }
echo "good:"; check 127.0.0.1 19382 cache; [ $F = 0 ] || { echo "  ERROR in test: good wrongly reported as gap"; fail=1; }
echo "== 2. Behaviour with a full instance (2mb): noeviction vs allkeys-lru, 6000 writes of 1 KB each"
start 19383 --maxmemory 2mb --maxmemory-policy noeviction
v=$(head -c 1024 /dev/zero | tr '\0' x)
errs(){ for i in $(seq 1 6000); do echo "SET k$i $v"; done | $R -p $1 2>&1 | grep -c OOM; }
e1=$(errs 19383); e2=$(errs 19382)
echo "  noeviction: $e1 OOM errors; allkeys-lru: $e2 OOM errors"
[ "$e1" -gt 0 ] && [ "$e2" = 0 ] || { echo "  ERROR in test: difference not measurable"; fail=1; }
echo "== 3. App during a Redis outage (frozen via SIGSTOP = hangs like a network problem; stopped = connection refused)"
for m in bad good; do
  P=$((19390+$( [ $m = bad ] && echo 0 || echo 1 ))); python3 $D/fixtures/redis_app_server.py $m $P 19381 & AP=$!; PIDS="$PIDS $AP"; python3 "$D/wait_port.py" $P
  ok=$(curl -s -m 3 -o /dev/null -w '%{http_code}' http://127.0.0.1:$P/product)
  kill -STOP $(cat $T/19381.pid); fz=$(curl -s -m 3 -o /dev/null -w '%{http_code}' http://127.0.0.1:$P/product); kill -CONT $(cat $T/19381.pid)
  kill $(cat $T/19381.pid); sleep 0.5
  rf=$(curl -s -m 3 -o /dev/null -w '%{http_code}' http://127.0.0.1:$P/product)
  echo "  $m: Redis ok=$ok, frozen=$fz, stopped=$rf"; kill $AP; start 19381
  if [ $m = good ]; then [ "$fz" = 200 ] && [ "$rf" = 200 ] || fail=1; else [ "$fz" != 200 ] && [ "$rf" != 200 ] || { echo "  ERROR in test: bad not detected"; fail=1; }; fi
done
echo "  (000 = client timeout after 3 s)"
[ $fail = 0 ] && echo "RESULT: ok (selftest: bad detected, good passes)" || echo "RESULT: gap (selftest or fixture failed)"; exit $fail
