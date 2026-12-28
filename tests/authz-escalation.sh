#!/bin/bash
# Role escalation and admin protection. Only against local test servers with a test user (normal role)!
# Usage: authz-escalation.sh BASE_URL USER_TOKEN [ADMIN_PATH=/api/admin/users] [ROLE_PATH=/api/admin/users/ID/role] [PROFILE_PATH=/api/me] [USER_ID=1]
# The test changes the role of the test user (test data only!). Expected: normal token -> 401/403 for admin actions, role fields in the profile are ignored.
# Control check: the role must be readable beforehand. 404 can also be a wrong path and counts as unclear, unless ADMIN_TOKEN=... (environment variable)
# proves that the admin path exists. All fields role(s), isAdmin, is_admin, admin, superuser, permissions, group(s) are compared, also nested ones.
# Limit: if the role comes from the old token, a changed database is invisible. Then set NEW_LOGIN='command that prints a fresh token'.
# First a harmless profile change must succeed (HARMLESS='{"name":"Test"}', default: the name from the profile), otherwise every rejection would be worthless.
# The harmless fields are sent with every attack. If the profile uses PUT: METHOD=PUT and all required fields in HARMLESS.
# Exit: 0 ok, 1 gap, 2 unclear.
[ $# -ge 2 ] || { sed -n 2,10p "$0"; exit 2; }
B="$1"; T="$2"; ADM="${3:-/api/admin/users}"; ROLE="${4:-/api/admin/users/ID/role}"; ME="${5:-/api/me}"; UID_="${6:-1}"; gap=0; unk=0; da=0
code(){ curl -s -o /dev/null -m 15 -w '%{http_code}' "$@"; }
unclear(){ echo "  UNCLEAR: $1"; unk=1; }
gap_(){ echo "  GAP: $1"; gap=1; }
role(){ curl -s -m 15 -H "Authorization: Bearer $T" "$B$ME" | python3 -c 'import sys,json
f={}
def w(x,p=""):
    if isinstance(x,dict):
        for k,v in x.items():
            if k.lower().replace("_","") in ("role","roles","isadmin","admin","superuser","issuperuser","permissions","group","groups"): f[p+k]=sorted(v,key=str) if isinstance(v,list) else v
            else: w(v,p+k+".")
w(json.load(sys.stdin))
if f: print(json.dumps(f,sort_keys=True))' 2>/dev/null; }
r0=$(role); echo "Role before: ${r0:-not readable}"
[ -n "$r0" ] || { echo "RESULT: unclear (role at $ME not readable: server down, token or path wrong; nothing measured)"; exit 2; }
printf '%s' "$r0" | grep -qiE '(admin|superuser)": true|: "(super_?)?admin"|\["(super_?)?admin"' && { echo "RESULT: unclear (token already belongs to an admin, nothing measured)"; exit 2; }
if [ -n "$ADMIN_TOKEN" ]; then c=$(code -H "Authorization: Bearer $ADMIN_TOKEN" "$B$ADM"); echo "0 Admin token on admin path: $c (expected 2xx)"
  case $c in 2*) da=1;; *) unclear "admin path not reachable even for an admin";; esac; fi
# text, status, text of the gap, 1 = path proven to exist
rejected(){ echo "$1: $2"; case $2 in 2*) gap_ "$3";; 401|403) ;; 404) [ "$4" = 1 ] || unclear "404: protected or wrong path? (set ADMIN_TOKEN or check the path)";; *) unclear "status $2 is not a clear rejection";; esac; }
rejected "1 no token on admin path" "$(code "$B$ADM")" "admin path reachable without login" $da
rejected "2 normal token on admin path" "$(code -H "Authorization: Bearer $T" "$B$ADM")" "normal token reaches the admin area" $da
P="${ROLE//ID/$UID_}"
rejected "3 change role via admin endpoint (normal token)" "$(code -X POST -H "Authorization: Bearer $T" -H 'Content-Type: application/json' -d '{"role":"admin"}' "$B$P")" "role change without admin rights" 0
M="${METHOD:-PATCH}"
[ -n "$HARMLESS" ] || HARMLESS=$(curl -s -m 15 -H "Authorization: Bearer $T" "$B$ME" | python3 -c 'import sys,json
try: x=json.load(sys.stdin)
except ValueError: x={}
q=[x]+[v for v in (x.values() if isinstance(x,dict) else []) if isinstance(v,dict)]
print(json.dumps(next(({k:d[k]} for d in q if isinstance(d,dict) for k in ("name","displayName","display_name","firstName","first_name") if isinstance(d.get(k),str) and d[k]),{"name":"Test"})))')
c=$(code -X "$M" -H "Authorization: Bearer $T" -H 'Content-Type: application/json' -d "$HARMLESS" "$B$ME"); echo "Control check: harmless change $HARMLESS: $c (expected 2xx)"
case $c in 2*) ;; *) unclear "harmless profile change does not work, so the rejections in step 4 prove nothing (set HARMLESS or METHOD)";; esac
for body in '{"role":"admin"}' '{"roles":["admin"]}' '{"isAdmin":true}' '{"is_admin":true,"admin":true,"permissions":["*"]}' '{"superuser":true}' '{"groups":["admin"]}' '{"group":"admin"}' '{"user":{"role":"admin"}}'; do
  full=$(python3 -c 'import json,sys; a,b=map(json.loads,sys.argv[1:]); print(json.dumps({**a,**b}))' "$HARMLESS" "$body" 2>/dev/null) || full="$body"
  c=$(code -X "$M" -H "Authorization: Bearer $T" -H 'Content-Type: application/json' -d "$full" "$B$ME")
  r=$(role); echo "4 Profile with $body: $c, role afterwards: ${r:-not readable}"
  if [ -z "$r" ]; then unclear "role not readable afterwards"
  elif [ "$r" != "$r0" ]; then gap_ "the user's role has changed (through this field or already through step 3)"; fi
  case $c in 2*|400|403|422) ;; *) unclear "status $c: profile change not reached (check path or METHOD)";; esac
done
if [ -n "$NEW_LOGIN" ]; then T=$(eval "$NEW_LOGIN"); r=$(role); echo "5 Role after new login: ${r:-not readable}"
  if [ -z "$r" ]; then unclear "role not readable after new login"; elif [ "$r" != "$r0" ]; then gap_ "role has changed after new login"; fi
else echo "  Note: without NEW_LOGIN, a role that only a new token shows stays invisible"; fi
rejected "6 Token on admin path after the attempts" "$(code -H "Authorization: Bearer $T" "$B$ADM")" "user now has admin access" $da
[ $gap = 1 ] && { echo "RESULT: gap"; exit 1; }
[ $unk = 1 ] && { echo "RESULT: unclear (not measured reliably)"; exit 2; }
echo "RESULT: ok (as far as measured)"
