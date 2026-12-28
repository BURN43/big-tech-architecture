#!/bin/bash
# Health/readiness/metrics test. Only against local test servers with a hook that simulates the DB outage! Usage: health-readiness.sh BASE_URL
# Environment: LIVE=/healthz READY=/readyz METRICS=/metrics DB_DOWN=/_test/db/down DB_UP=/_test/db/up (POST). Without a DB hook (DB_DOWN="") only the static part is measured.
# Expected: liveness stays 200 during a DB outage (otherwise restart loop), readiness turns 503, /metrics shows requests, errors, latency, saturation.
B="$1"; LIVE=${LIVE:-/healthz}; READY=${READY:-/readyz}; MET=${METRICS:-/metrics}; DOWN=${DB_DOWN-/_test/db/down}; UP=${DB_UP-/_test/db/up}; fail=0
curl -s -o /dev/null -m 10 "$B/" || { echo "RESULT: unclear ($B does not answer)"; exit 2; }
bad(){ echo "  GAP: $1"; fail=1; }
code(){ curl -s -o /dev/null -w '%{http_code}' "$@"; }
sleep 2.5   # wait for the warm-up phase
l=$(code "$B$LIVE"); r=$(code "$B$READY"); echo "1 healthy: live=$l ready=$r"; [ "$l" = 200 ] && [ "$r" = 200 ] || bad "healthy app does not report 200/200 (check warm-up time or paths)"
if [ -n "$DOWN" ]; then
  curl -s -o /dev/null -X POST "$B$DOWN"; l=$(code "$B$LIVE"); r=$(code "$B$READY"); echo "2 DB down: live=$l ready=$r"
  [ "$l" != 200 ] && bad "liveness depends on the database: the orchestrator restarts healthy processes (restart loop)"
  [ "$r" = 200 ] && bad "readiness does not notice the DB outage: traffic goes to broken instances"
  curl -s -o /dev/null -X POST "$B$UP"
else echo "2 DB hook missing: dynamic part skipped (UNCLEAR)"; fail=1; fi
code "$B/" >/dev/null; code "$B/boom" >/dev/null; m=$(curl -s "$B$MET"); echo "3 /metrics: $(echo "$m" | wc -l | tr -d ' ') lines"
echo "$m" | grep -qiE 'requests?_total|request_count' || bad "no request count (traffic)"
echo "$m" | grep -qiE 'error|5xx|status="5' || bad "no error count (errors)"
echo "$m" | grep -qiE 'duration|latency' || bad "no latency"
echo "$m" | grep -qiE 'in_flight|saturation|queue|pool|cpu|memory' || bad "no saturation"
[ $fail = 0 ] && echo "RESULT: ok (as far as measured)" || echo "RESULT: gap"; exit $fail
