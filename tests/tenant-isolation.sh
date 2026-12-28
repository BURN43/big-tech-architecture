#!/bin/bash
# Tenant/IDOR test. Only a local test environment with two test tenants.
# Usage: tenant-isolation.sh <object-url> TOKEN_A ID_OF_B TOKEN_B ID_OF_A
# Short form with only one token: OWN_ID=ID_OF_A tenant-isolation.sh <object-url> TOKEN_A ID_OF_B   ("unclear" at best: without TOKEN_B it is not proven that ID_OF_B exists)
# Control check first: your own object must be readable with your own token (2xx), otherwise nothing was measured.
# Expected: foreign ID with your own token = 403/404, without token = 401/403/404. Exit: 0 ok, 1 gap, 2 unclear.
# Limit: only reading single objects. Check changing, deleting and listing (PATCH, DELETE, GET without ID) separately.
[ $# -ge 3 ] || { sed -n 2,7p "$0"; exit 2; }
B="$1"; OWN="${5:-${OWN_ID:-}}"; gap=0; unk=0
code(){ curl -s -o /dev/null -m 15 -w '%{http_code}' "$@"; }
unclear(){ echo "  UNCLEAR: $1"; unk=1; }
own(){ # name, token, own ID
  [ -n "$3" ] || { unclear "$1: no own ID given, control check missing"; return; }
  c=$(code -H "Authorization: Bearer $2" "$B/$3"); echo "$1 reads own object: $c (expected 2xx)"
  case $c in 2*) ;; *) unclear "own object not readable (server down, or token, path or ID wrong)";; esac; }
body(){ curl -s -m 15 "$@"; }
# Status 200 alone proves nothing (error text, login page). Is it really the foreign object? Compared with the response to the owner, otherwise via the ID.
# If every ID gets the same response (HTML shell of a web app, {"ok":true}), it proves nothing: E = response for another object of your own.
is_object(){ G="$1" R="$2" ID="$3" E="$4" python3 -c 'import json,os,sys
g,r,i,e=(os.environ[k] for k in ("G","R","ID","E"))
if e and g==e: sys.exit(1)
if r and g==r: sys.exit(0)
try: g=json.loads(g)
except ValueError: sys.exit(1)
def ids(x): return [str(x)] if not isinstance(x,(dict,list)) else [z for y in (x.values() if isinstance(x,dict) else x) for z in ids(y)]
if not isinstance(g,dict) or i not in ids(g): sys.exit(1)
if r:
    try: sys.exit(0 if set(g)==set(json.loads(r)) else 1)
    except (ValueError,TypeError): sys.exit(1)
sys.exit(1 if {"error","errors","message"}&set(g) else 0)'; }
foreign(){ # text, status, allowed rejections, response, response to the owner, ID, response for another object
  echo "$1: $2"; case $2 in 2*) if is_object "$4" "$5" "$6" "$7"; then echo "  GAP: object readable"; gap=1; else unclear "status $2, but not recognisable as the foreign object. Look at the response"; fi;; 403|404) ;; 401) [ "$3" = without ] || unclear "401 means: token invalid, not: tenant separated";; *) unclear "status $2 is not a clear rejection";; esac; }
own A "$2" "$OWN"
RA=""; [ -n "$OWN" ] && RA=$(body -H "Authorization: Bearer $2" "$B/$OWN")
RB=""; [ -n "$4" ] && RB=$(body -H "Authorization: Bearer $4" "$B/$3")
foreign "A reads object of B" "$(code -H "Authorization: Bearer $2" "$B/$3")" with "$(body -H "Authorization: Bearer $2" "$B/$3")" "$RB" "$3" "$RA"
if [ -n "$4" ]; then
  own B "$4" "$3"
  if [ -n "$5" ]; then foreign "B reads object of A" "$(code -H "Authorization: Bearer $4" "$B/$5")" with "$(body -H "Authorization: Bearer $4" "$B/$5")" "$RA" "$5" "$RB"; fi
else unclear "without TOKEN_B it is not proven that the object of B exists (a mistyped ID also returns 404)"; fi
foreign "without token" "$(code "$B/$3")" without "$(body "$B/$3")" "$RB" "$3" "$RA"
[ $gap = 1 ] && { echo "RESULT: gap"; exit 1; }
[ $unk = 1 ] && { echo "RESULT: unclear (not measured reliably)"; exit 2; }
echo "RESULT: ok (as far as measured)"
