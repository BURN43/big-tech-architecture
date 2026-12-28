#!/bin/bash
# Checks edge caching headers and leaks. Only local/your own test server. Usage: cdn-cache.sh EDGE_URL [PRIVATE_PATH ...]
# Default paths of the fixture: /account and /account/x.css. Cookies sid=A / sid=B simulate two users.
# Without argument: selftest (starts tests/fixtures/cdn_server.py bad on 19401 and good on 19411).
D="$(cd "$(dirname "$0")" && pwd)"
run(){ # BASE PATH...  -> F = gaps
  local B=$1; shift; F=0
  for p in "$@"; do
    h=$(curl -s -D- -o /dev/null -H "Cookie: sid=A" "$B$p?$RANDOM"); cc=$(echo "$h" | grep -i '^cache-control' | tr -d '\r')
    if echo "$h" | head -1 | grep -q ' 404'; then echo "  $p: ok (404, not served)"; continue
    elif echo "$cc" | grep -qiE 'no-store|private' && ! echo "$cc" | grep -qiE 'public|s-maxage'; then echo "  $p: ok ($cc)"
    else echo "  GAP: $p private, but Cache-Control='${cc:-missing}'"; F=$((F+1)); fi
    curl -s -H "Cookie: sid=A" "$B$p" >/dev/null; b=$(curl -s -H "Cookie: sid=B" "$B$p")
    echo "$b" | grep -q 'account-of-A' && { echo "  GAP: $p: user B sees data of user A (cache leak)"; F=$((F+1)); }
  done
  b1=$(curl -s -H "X-Forwarded-Host: evil.example" "$B/home"); b2=$(curl -s "$B/home")
  echo "$b2" | grep -q evil.example && { echo "  GAP: /home: unkeyed header (X-Forwarded-Host) ends up in the cached body (poisoning)"; F=$((F+1)); } || echo "  /home: no poisoning via X-Forwarded-Host"
  c=$(curl -s -D- -o /dev/null "$B/static/app.css" | grep -i '^cache-control' | tr -d '\r'); echo "  /static/app.css: ${c:-no Cache-Control} (static content may be public)"
}
if [ -n "$1" ]; then B=$1; shift; run "$B" ${@:-/account /account/x.css}; [ $F = 0 ] && echo "RESULT: ok" || echo "RESULT: gap"; exit $F; fi
python3 $D/fixtures/cdn_server.py bad 19401 & P1=$!; python3 $D/fixtures/cdn_server.py good 19411 & P2=$!; trap 'kill $P1 $P2 2>/dev/null' EXIT; python3 "$D/wait_port.py" 19401 19411 || { echo "RESULT: unclear"; exit 2; }; fail=0
echo "bad:";  run http://127.0.0.1:19401 /account /account/x.css; [ $F -gt 0 ] || { echo "  ERROR in test: bad not detected"; fail=1; }
echo "good:"; run http://127.0.0.1:19411 /account /account/x.css; [ $F = 0 ] || { echo "  ERROR in test: good wrongly reported as gap"; fail=1; }
[ $fail = 0 ] && echo "RESULT: ok (selftest: bad detected, good passes)" || echo "RESULT: gap (selftest failed)"; exit $fail
