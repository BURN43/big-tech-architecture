#!/bin/sh
# Checks operating limits of an API: upper bound for limit, sort protection, body size, bulk size, consistent error format.
# Only against local test servers! Usage: api-limits.sh BASE_URL    (Fixture: python3 tests/fixtures/api_limits_server.py bad 19400)
# Adjust paths via environment if needed: LIST=/items UPLOAD=/upload BULK=/bulk MAXITEMS=100
B="$1"; [ -z "$B" ] && { echo "Usage: $0 BASE_URL"; exit 2; }
curl -s -o /dev/null -m 10 "$B/" || { echo "RESULT: unclear ($B does not answer)"; exit 2; }
LIST=${LIST:-/items}; UPLOAD=${UPLOAD:-/upload}; BULK=${BULK:-/bulk}; MAXITEMS=${MAXITEMS:-1000}; BAD=""
# 1. limit=1000000: must not return more than MAXITEMS entries (capping), or must be 4xx
n=$(curl -s -m 60 "$B$LIST?limit=1000000" | python3 -c 'import sys,json
try: print(len(json.load(sys.stdin).get("items",[])))
except Exception: print(0)')
if [ "$n" -le "$MAXITEMS" ]; then echo "1 limit=1000000: ok ($n entries)"; else echo "1 limit=1000000: gap ($n entries returned, allowed <=$MAXITEMS)"; BAD="$BAD limit"; fi
# 2. Sorting by an unknown field: must be rejected with 4xx (not 5xx and not 200)
c=$(curl -s -m 15 -o /dev/null -w "%{http_code}" "$B$LIST?sort=password_hash")
if [ "$c" -ge 400 ] && [ "$c" -lt 500 ]; then echo "2 sort=unknown: ok ($c)"; else echo "2 sort=unknown: gap ($c, expected 4xx)"; BAD="$BAD sort"; fi
# 3. Huge body (5 MB): must be rejected with 413 (or another 4xx)
python3 -c 'import sys;sys.stdout.write("x"*5_000_000)' > /tmp/api-limits-big.$$
c=$(curl -s -m 30 -o /dev/null -w "%{http_code}" -X POST --data-binary @/tmp/api-limits-big.$$ "$B$UPLOAD"); rm -f /tmp/api-limits-big.$$
if [ "$c" = 413 ] || { [ "$c" -ge 400 ] && [ "$c" -lt 500 ]; }; then echo "3 5 MB body: ok ($c)"; else echo "3 5 MB body: gap ($c, expected 413)"; BAD="$BAD body"; fi
# 4. Bulk with 10000 entries: must be limited
python3 -c 'import json;print(json.dumps({"items":[{"i":i} for i in range(10000)]}))' > /tmp/api-limits-bulk.$$
c=$(curl -s -m 30 -o /dev/null -w "%{http_code}" -X POST -H "Content-Type: application/json" --data-binary @/tmp/api-limits-bulk.$$ "$B$BULK"); rm -f /tmp/api-limits-bulk.$$
if [ "$c" -ge 400 ] && [ "$c" -lt 500 ]; then echo "4 Bulk 10000: ok ($c)"; else echo "4 Bulk 10000: gap ($c, expected 4xx)"; BAD="$BAD bulk"; fi
# 5. Error format: invalid JSON must return 4xx with application/problem+json (or a documented consistent JSON error)
h=$(curl -s -m 15 -D - -o /dev/null -X POST -d '{broken' "$B/items"); c=$(echo "$h" | head -1 | awk '{print $2}')
if [ "$c" -ge 400 ] && [ "$c" -lt 500 ] && echo "$h" | grep -qi "content-type: application/\(problem+\)\?json"; then echo "5 Error format: ok ($c, JSON)"; else echo "5 Error format: gap ($c, no 4xx with JSON error)"; BAD="$BAD error-format"; fi
[ -z "$BAD" ] && { echo "RESULT: ok"; exit 0; } || { echo "RESULT: gap ($BAD )"; exit 1; }
