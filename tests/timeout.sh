#!/bin/bash
# Timeout test. Usage: timeout.sh URL_THAT_CALLS_A_HANGING_DEPENDENCY [MAX_SEC=3]
# For real projects: slow the dependency down with toxiproxy (toxic latency 10000), then measure this URL.
# The test cannot see whether the dependency really hangs. Exit: 0 ok, 1 gap, 2 unclear.
[ $# -ge 1 ] || { sed -n 2,4p "$0"; exit 2; }
U="$1"; M="${2:-3}"; L=$(awk -v m="$M" 'BEGIN{print (m+5>15)?m+5:15}')
t=$(curl -s -o /dev/null -m "$L" -w '%{time_connect} %{time_total} %{http_code}' "$U"); rc=$?; read -r v s c <<<"$t"; echo "Response time/status: $s $c"
awk -v v="$v" 'BEGIN{exit !(v==0)}' && { echo "RESULT: unclear (no connection, nothing measured)"; exit 2; }
[ $rc = 28 ] && { echo "RESULT: gap (still no response after ${L}s)"; exit 1; }
# Time first: a late error or abort also means that no timeout applied.
awk -v s="$s" -v m="$M" 'BEGIN{exit !(s>m)}' && { echo "RESULT: gap (no timeout within ${M}s)"; exit 1; }
[ $c = 000 ] && { echo "RESULT: unclear (connection closed without a response)"; exit 2; }
case $c in 2*|502|503|504) ;; *) echo "RESULT: unclear (status $c: the path to the dependency was probably not reached)"; exit 2;; esac
echo "RESULT: ok (only valid if the dependency really hung during the test)"
