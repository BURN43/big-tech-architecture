#!/bin/bash
# Same idempotency key twice -> same response? Only local/your own test servers! Creates three test records (more if there is a gap).
# Usage: ./idempotency.sh http://127.0.0.1:3000/api/orders ['{"json":"body"}']   (optional environment variable TOKEN=... for the login,
# FIELD=... = name of the ID field, also data.id; needed if the response contains timestamps and the ID is not called id, orderId, order_id, order or uuid)
# Control check: all calls must return 2xx with content, and a different key must give a different response. Otherwise "same" would prove nothing.
# Then five concurrent calls with a new key: all 2xx responses must carry the same ID, 409 or 425 for the others is fine.
# Limit: a very short race can go undetected (check the code for a unique constraint on the key); compares responses, does not count the records. Exit: 0 ok, 1 gap, 2 unclear.
[ $# -ge 1 ] || { sed -n 2,7p "$0"; exit 2; }
URL="$1"; BODY="$2"; [ -n "$BODY" ] || BODY='{}'; K="test-$(date +%s)-$$"; A=(); [ -n "$TOKEN" ] && A=(-H "Authorization: Bearer $TOKEN")
post(){ curl -s -m 15 -w '\n%{http_code}' -X POST -H 'Content-Type: application/json' ${A[@]+"${A[@]}"} -H "Idempotency-Key: $1" -d "$BODY" "$URL"; }
a=$(post "$K"); sleep 0.01; b=$(post "$K"); sleep 0.01; c=$(post "$K-other")
i=0; for x in "$a" "$b" "$c"; do i=$((i+1)); s="${x##*$'\n'}"; t="${x%$'\n'*}"; echo "$i: HTTP $s ${t:0:200}"
  case $s in 2*) ;; *) echo "RESULT: unclear (call $i without 2xx, nothing measured)"; exit 2;; esac
  [ -n "$t" ] || { echo "RESULT: unclear (call $i with an empty response, not comparable)"; exit 2; }; done
D=$(mktemp -d); trap 'rm -rf "$D"' EXIT; for i in 1 2 3 4 5; do post "$K-par" >"$D/$i" & done; wait
A1="${a%$'\n'*}" B1="${b%$'\n'*}" C1="${c%$'\n'*}" K="$K" FIELD="$FIELD" D="$D" python3 -c 'import json,os,sys
K=os.environ["K"]; norm=lambda t: t.replace(K+"-other","KEY").replace(K+"-par","KEY").replace(K,"KEY"); a,b,c=(norm(os.environ[x]) for x in ("A1","B1","C1"))
par=[norm(open(os.environ["D"]+"/"+str(i),errors="replace").read()).rpartition("\n") for i in range(1,6)]; st=[p[2] for p in par]; good=[p[0] for p in par if p[2][:1]=="2"]
def finish(n,t): print("RESULT: "+t); sys.exit(n)
def get(t,path):
    try:
        x=json.loads(t)
        for p in path.split("."): x=x[p]
        return None if isinstance(x,(dict,list)) else x
    except (ValueError,KeyError,TypeError): return None
def find(t): return next((p+n for p in ("","data.","order.","result.") for n in ("id","orderId","order_id","order","uuid") if get(t,p+n) is not None),"")
def concurrent(field):
    print("five concurrent calls:",*st); ids={get(t,field) for t in good} if field else set(good)
    if not good: finish(2,"unclear (ok one after another, but no concurrent call with 2xx)")
    if None in ids: finish(2,"unclear (field "+field+" is missing in a concurrent response)")
    if len(ids)>1: finish(1,"gap (concurrent calls with the same key return different responses: "+", ".join(sorted(map(str,ids)))[:200]+")")
    if [s for s in st if s[:1]!="2" and s not in ("409","425")]: finish(2,"unclear (concurrent calls: status "+" ".join(st)+", expected 2xx or 409)")
field=os.environ["FIELD"]
if not field:
    if a==b:
        if a==c: finish(2,"unclear (a different key also returns the same response, count the records in the database)")
        concurrent(find(a)); finish(0,"ok (as far as measured)")
    field=find(a)
    if not field: finish(2,"unclear (responses differ, no ID field recognised: set FIELD=name)")
x,y,z=(get(t,field) for t in (a,b,c)); print("Comparison via field",field+":",x,y,z)
if None in (x,y,z): finish(2,"unclear (field "+field+" is missing in a response)")
if x!=y: finish(1,"gap (second call with the same key returns a different value in field "+field+"; if that does not identify the record, set FIELD=name)")
if x==z: finish(2,"unclear (a different key also returns the same ID)")
concurrent(field); finish(0,"ok (same ID, as far as measured)")'
