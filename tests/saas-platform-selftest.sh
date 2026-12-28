#!/bin/sh
# Selftest of the eight SaaS platform tests: per fixture bad (expects gap) and good (expects ok). Local only.
# Usage: sh tests/saas-platform-selftest.sh   (from the repo root)
D=$(cd "$(dirname "$0")" && pwd); P=19300; fail=0
run() { name=$1; fx=$2; test=$3
  for m in bad good; do P=$((P+1))
    python3 "$D/fixtures/$fx" $m $P & pid=$!; python3 "$D/wait_port.py" $P
    out=$(python3 "$D/$test" http://127.0.0.1:$P 2>&1); kill $pid 2>/dev/null; wait $pid 2>/dev/null
    res=$(echo "$out" | grep '^RESULT' | head -1)
    exp="gap"; [ $m = good ] && exp="ok"
    case "$res" in *"$exp"*) st="PASS";; *) st="FAIL"; fail=1;; esac
    echo "$st  $name/$m -> $res"
    echo "$out" | sed 's/^/        /'
  done; }
run cells cells_server.py saas-cells.py
run ledger ledger_server.py saas-ledger.py
run metering metering_server.py saas-metering.py
run quota quota_server.py saas-quota.py
run tenantdata tenantdata_server.py saas-tenantdata.py
run apiversion apiversion_server.py saas-apiversion.py
run customfields customfields_server.py saas-customfields.py
run failover failover_server.py saas-failover.py
exit $fail
