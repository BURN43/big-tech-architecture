#!/bin/bash
# Checks a webhook endpoint for forgery. Only local/your own test servers!
# Usage: tests/webhook-forgery.sh URL [TEST-SECRET] [STATS-URL]
# Environment variables: SIGHEADER = header name (default X-Signature, HMAC-SHA256 hex over the body).
#   SIGFORMAT=stripe = header Stripe-Signature with t=TIME,v1=HMAC over "TIME.BODY".
#   WAIT = seconds to wait for a delayed booking (default 5). After the first booking the test waits that long again for a second one.
# TEST-SECRET: secret of the local test environment (e.g. from .env.test), never a live secret. STATS-URL: optional, returns {"bookings":N}.
# Control check: the real signature must return 2xx. Without a secret there is none, then the best result is "unclear".
# Expected: forgeries -> 4xx/503; real signature -> 2xx; duplicate event -> 2xx without a second booking. Exit: 0 ok, 1 gap, 2 unclear.
[ $# -ge 1 ] || { sed -n 2,9p "$0"; exit 2; }
URL="$1"; SECRET="${2:-}"; STATS="${3:-}"; HDR="${SIGHEADER:-X-Signature}"; gap=0; unk=0; dup="double booking not measured"; N="$(date +%s)$$"
code(){ curl -s -o /dev/null -m 15 -w "%{http_code}" -X POST -H 'Content-Type: application/json' "$@" "$URL"; }
unclear(){ echo "  UNCLEAR: $1"; unk=1; }
fake(){ echo "$1: $2"; case $2 in 2*) echo "  GAP: accepted"; gap=1;; 000|404|405) unclear "endpoint not reached (server down or wrong path)";; 4*|503) ;; *) unclear "status $2 is not a clear rejection";; esac; }
booked(){ curl -s -m 15 "$STATS" | python3 -c 'import sys,json;print(int(json.load(sys.stdin)["bookings"]))' 2>/dev/null; }
WRONG=$(printf 'deadbeef%.0s' 1 2 3 4 5 6 7 8)   # right length, wrong value
fake "no header" "$(code -d "{\"id\":\"evt_forged_1_$N\"}")"
fake "wrong signature" "$(code -H "$HDR: $WRONG" -H "Stripe-Signature: t=$(date +%s),v1=$WRONG" -d "{\"id\":\"evt_forged_2_$N\"}")"
fake "empty header" "$(code -H "$HDR;" -H "Stripe-Signature;" -d "{\"id\":\"evt_forged_5_$N\"}")"
if [ -n "$SECRET" ]; then
  body="{\"id\":\"evt_replay_$N\"}"; hm(){ printf '%s' "$1" | openssl dgst -sha256 -hmac "$SECRET" | awk '{print $NF}'; }
  if [ "$SIGFORMAT" = stripe ]; then t=$(date +%s); H="Stripe-Signature: t=$t,v1=$(hm "$t.$body")"; else H="$HDR: $(hm "$body")"; fi
  case $H in *0) H1="${H%?}1";; *) H1="${H%?}0";; esac; fake "real signature, last character changed" "$(code -H "$H1" -d "$body")"
  g="{\"id\":\"evt_forged_3_$N\"}"; fake "real signature, but different content" "$(code -H "$H" -d "$g")"
  if [ "$SIGFORMAT" = stripe ]; then g="{\"id\":\"evt_forged_4_$N\"}"; o=$((t-3600)); fake "correctly signed, but one hour old" "$(code -H "Stripe-Signature: t=$o,v1=$(hm "$o.$g")" -d "$g")"; fi
  [ -n "$STATS" ] && b0=$(booked)
  c1=$(code -H "$H" -d "$body"); c2=$(code -H "$H" -d "$body"); echo "real signature: $c1 | repeat: $c2 (expected 2xx)"
  case $c1 in 2*) ;; *) unclear "real signature is not accepted (secret, header or format wrong), so the rejections above prove nothing";; esac
  case $c1$c2 in 2??2??) ;; 2*) unclear "repeat not answered with 2xx, the provider would keep sending";; esac
  if [ -n "$STATS" ]; then for ((i=0; i<${WAIT:-5}; i++)); do b1=$(booked); [ "${b1:-0}" -gt "${b0:-0}" ] && break; sleep 1; done
    # the second booking could still be in the queue: wait the full time once more
    for ((i=0; i<${WAIT:-5}; i++)); do [ $((${b1:-0}-${b0:-0})) -eq 1 ] || break; sleep 1; b1=$(booked); done
    echo "Bookings before: ${b0:-?} | after: ${b1:-?} (expected: +1)"
    if [ -z "$b0" ] || [ -z "$b1" ]; then unclear "STATS-URL returns no number \"bookings\""
    elif [ $((b1-b0)) -gt 1 ]; then echo "  GAP: repeat booked twice"; gap=1
    elif [ $((b1-b0)) -lt 1 ]; then unclear "real event booked nothing"
    else dup="repeat does not book twice"; fi
  else echo "  Note: without STATS-URL check the number of bookings yourself (database/log)"; fi
else unclear "without TEST-SECRET the control check with a real signature is missing"; fi
[ $gap = 1 ] && { echo "RESULT: gap"; exit 1; }
[ $unk = 1 ] && { echo "RESULT: unclear (not measured reliably)"; exit 2; }
echo "RESULT: ok (signature checked, $dup)"
