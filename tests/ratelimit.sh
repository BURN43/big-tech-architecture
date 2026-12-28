#!/bin/bash
# Does 429 with Retry-After arrive after many fast requests? Only local/your own test servers! For load: ratelimit.k6.js
# Usage: ratelimit.sh URL ['{"json":"body"}']   (COUNT=60 = number of requests, TOKEN=... = login)
# Control check: the first request must reach the endpoint and must not be blocked yet, otherwise nothing was measured.
# Then: does a forged X-Forwarded-For header lift the block? That means unclear, because a proxy in front can overwrite the header.
# Limit: one address, one account, a short time. A higher or slower limit needs COUNT or k6. Exit: 0 ok, 1 gap, 2 unclear.
[ $# -ge 1 ] || { sed -n 2,6p "$0"; exit 2; }
URL="$1"; BODY="$2"; [ -n "$BODY" ] || BODY='{}'; N="${COUNT:-60}"; A=(); [ -n "$TOKEN" ] && A=(-H "Authorization: Bearer $TOKEN")
unclear(){ echo "RESULT: unclear ($1)"; exit 2; }
req(){ curl -s -m 15 -D - -o /dev/null -w '\nSTATUS=%{http_code}' -X POST -H 'Content-Type: application/json' ${A[@]+"${A[@]}"} "$@" -d "$BODY" "$URL"; }
n=0; missing=0; first=0; errors=0
for ((i=1; i<=N; i++)); do o=$(req); s="${o##*STATUS=}"
  if [ $i = 1 ]; then echo "first request: HTTP $s"; case $s in 000|404|405) unclear "endpoint not reached: server down, wrong path or no POST";; 429) unclear "the first request is already blocked: wait for the time window and start again";; 5*) unclear "status $s already on the first request";; esac; fi
  case $s in 429) n=$((n+1)); [ $first = 0 ] && first=$i; printf '%s' "$o" | grep -qi '^retry-after: *[^[:space:]]' || missing=$((missing+1));; 000|5*) errors=$((errors+1));; esac; done
echo "429s: $n of $N requests (first at no. $first), of these without Retry-After: $missing, server errors: $errors"
if [ $n = 0 ]; then [ $errors -gt 0 ] && unclear "no 429, but $errors server errors"; echo "RESULT: gap (no limit in $N requests; if the limit is higher, set COUNT)"; exit 1; fi
[ $missing -gt 0 ] && { echo "RESULT: gap (429 without Retry-After)"; exit 1; }
passed=0; for i in 1 2 3; do o=$(req -H "X-Forwarded-For: 203.0.113.$i" -H "X-Real-IP: 203.0.113.$i"); [ "${o##*STATUS=}" = 429 ] || passed=$((passed+1)); done
o=$(req); after="${o##*STATUS=}"; echo "let through with a forged sender address: $passed of 3, afterwards without: HTTP $after"
if [ $passed -gt 0 ]; then [ "$after" = 429 ] && unclear "a self-set X-Forwarded-For header bypasses the limit. Does the proxy in front reliably overwrite the header? If not: gap"
  unclear "the time window expired during the check, bypass via X-Forwarded-For not measured"; fi
echo "RESULT: ok (limit applies from request $first, as far as measured)"
