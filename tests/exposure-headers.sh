#!/bin/bash
# Exposed files and security headers. Usage: exposure-headers.sh BASE_URL (local or your own test server)
B="$1"; fail=0
curl -s -o /dev/null -m 10 "$B/" || { echo "RESULT: unclear ($B does not answer)"; exit 2; }
for p in /.env /.git/config /server-status /debug /admin; do c=$(curl -s -o /dev/null -w '%{http_code}' "$B$p"); echo "$p: $c"; [ "$c" = 200 ] && { echo "  GAP: $p exposed"; fail=1; }; done
h=$(curl -sI "$B/"); for n in Strict-Transport-Security Content-Security-Policy X-Content-Type-Options; do echo "$h" | grep -qi "^$n" && echo "$n: present" || { echo "$n: missing"; fail=1; }; done
[ $fail = 0 ] && echo "RESULT: ok (as far as measured)" || echo "RESULT: gap"; exit $fail
