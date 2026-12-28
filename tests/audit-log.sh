#!/bin/bash
# Audit log test. Only against local test servers! Usage: audit-log.sh BASE_URL USER_TOKEN ADMIN_TOKEN
# Paths via environment: ACTION=/api/settings AUDIT=/api/audit. Expected: entry with who/when/what, no secrets, entries cannot be deleted, rejected attempts are logged.
B="$1"; U="$2"; A="$3"; ACTION=${ACTION:-/api/settings}; AUDIT=${AUDIT:-/api/audit}; fail=0; M="Secret$RANDOM$RANDOM"
curl -s -o /dev/null -m 10 "$B/" || { echo "RESULT: unclear ($B does not answer)"; exit 2; }
bad(){ echo "  GAP: $1"; fail=1; }
curl -s -o /dev/null -X POST -H "Authorization: Bearer $U" -d "{\"email\":\"x@example.test\",\"password\":\"$M\"}" "$B$ACTION"
curl -s -o /dev/null -X POST -H "Authorization: Bearer wrong" -d '{}' "$B$ACTION"
log=$(curl -s -H "Authorization: Bearer $A" "$B$AUDIT"); echo "1 Audit log read: $(echo "$log" | wc -c) characters"
[ ${#log} -lt 5 ] && { echo "RESULT: unclear (log empty or not readable)"; exit 2; }
echo "$log" | grep -qiE 'actor|user' && echo "$log" | grep -qiE 'ts|time|at"' && echo "$log" | grep -qiE 'action|event' || bad "entry without who/when/what"
echo "$log" | grep -q "$M" && bad "password in plain text in the log"
echo "$log" | grep -qE "Bearer|$U" && bad "token in the log"
c=$(curl -s -o /dev/null -w '%{http_code}' -X DELETE -H "Authorization: Bearer $A" "$B$AUDIT/1"); echo "2 Delete entry as admin: $c"
case $c in 200|204) bad "log entries can be deleted (not immutable)";; esac
echo "$log" | grep -qiE 'denied|fail|reject|unauthor' || bad "rejected attempt (wrong token) not logged"
[ $fail = 0 ] && echo "RESULT: ok (as far as measured)" || echo "RESULT: gap"; exit $fail
