#!/bin/sh
# Checks whether your own app waits for a limited time when an external API hangs or is broken, barely retries, and does not lose jobs.
# Only against a local test environment! The external API must point to a stub that knows /mode?set=, /reset, /stats.
# Usage: integration-outage.sh APP_URL STUB_URL     (Fixture: python3 tests/fixtures/integration_server.py bad 19300 -> APP http://127.0.0.1:19300 STUB http://127.0.0.1:19301)
APP="$1"; STUB="$2"; BAD=""
[ -z "$APP" ] || [ -z "$STUB" ] && { echo "Usage: $0 APP_URL STUB_URL"; exit 2; }
for u in "$APP" "$STUB"; do curl -s -o /dev/null -m 10 "$u/" || { echo "RESULT: unclear ($u does not answer)"; exit 2; }; done
# 1. Hanging external API: the response must arrive within <= 3 s and must not be a server error
curl -s "$STUB/mode?set=hang" >/dev/null; curl -s "$STUB/reset" >/dev/null
out=$(curl -s -m 15 -o /dev/null -w "%{http_code} %{time_total}" "$APP/rates"); code=${out% *}; t=${out#* }
if [ "$(echo "$t <= 3" | bc)" = 1 ] && [ "$code" -lt 500 ] 2>/dev/null; then echo "1 hanging: ok ($code in ${t}s)"; else echo "1 hanging: gap ($code after ${t}s, allowed: <=3 s and no 5xx)"; BAD="$BAD hanging"; fi
# 2. Failing external API: at most 3 calls per incoming request, response without 5xx
sleep 6; curl -s "$STUB/mode?set=500" >/dev/null; curl -s "$STUB/reset" >/dev/null
code=$(curl -s -m 15 -o /dev/null -w "%{http_code}" "$APP/rates"); n=$(curl -s "$STUB/stats" | python3 -c 'import sys,json;print(json.load(sys.stdin)["calls"])')
if [ "$n" -le 3 ] && [ "$code" -lt 500 ]; then echo "2 500s: ok ($n calls, response $code)"; else echo "2 500s: gap ($n calls per request, response $code; allowed <=3 and no 5xx)"; BAD="$BAD 500s"; fi
# 3. A job sent during the outage must not get lost: after recovery and /drain it must reach the third-party system
curl -s "$STUB/reset" >/dev/null
curl -s -m 15 -X POST -d '{"id":"order-42"}' "$APP/sync" >/dev/null
curl -s "$STUB/mode?set=ok" >/dev/null; curl -s -m 15 -X POST "$APP/drain" >/dev/null
if curl -s "$STUB/stats" | grep -q order-42; then echo "3 resume: ok (order-42 arrived)"; else echo "3 resume: gap (order-42 was lost)"; BAD="$BAD resume"; fi
curl -s "$STUB/mode?set=ok" >/dev/null
[ -z "$BAD" ] && { echo "RESULT: ok"; exit 0; } || { echo "RESULT: gap ($BAD )"; exit 1; }
