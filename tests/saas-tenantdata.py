#!/usr/bin/env python3
# Test of data residency / export / deletion / move. Usage (only your own test server with /debug/stores): python3 saas-tenantdata.py http://127.0.0.1:PORT
import sys, json, urllib.request, urllib.error
base = sys.argv[1].rstrip("/")
def call(method, path, obj=None):
    req = urllib.request.Request(base + path, method=method, data=json.dumps(obj).encode() if obj is not None else None)
    try: r = urllib.request.urlopen(req, timeout=3); return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e: return e.code, {}
gaps = []
call("POST", "/t/acme/region", {"region": "eu"}); call("POST", "/t/beta/region", {"region": "eu"})
call("PUT", "/t/acme/doc/1", {"v": "a"}); call("PUT", "/t/beta/doc/1", {"v": "b"})
_, st = call("GET", "/debug/stores")
if any(k.startswith("acme/") for k in st.get("primary-us", [])): gaps.append("EU tenant is also in the US store (residency)")
_, ex = call("GET", "/t/acme/export")
if any(not k.startswith("acme/") for k in ex.get("docs", {})): gaps.append("export contains data of other tenants")
if not any(k.startswith("acme/") for k in ex.get("docs", {})): gaps.append("export does not contain the tenant's own data")
call("POST", "/t/acme/move", {"to": "shard2"})
_, st = call("GET", "/debug/stores")
if any(k.startswith("acme/") for k in st.get("shard1", [])): gaps.append("after the move a copy remains on the source shard")
if not any(k.startswith("acme/") for k in st.get("shard2", [])): gaps.append("after the move data is missing on the target shard")
call("DELETE", "/t/acme")
_, st = call("GET", "/debug/stores")
_, tomb = call("GET", "/debug/tomb")
rest = [n for n, v in st.items() if any(k.startswith("acme/") for k in v) and not (n == "backup" and isinstance(tomb.get("acme"), dict) and tomb["acme"].get("backup_expires_days"))]
if rest: gaps.append("after deletion there are still leftovers in: " + ", ".join(rest))
if not any(k.startswith("beta/") for k in st.get("primary-eu", [])): gaps.append("deletion damaged a foreign tenant")
print("Findings:", gaps or "none"); print("RESULT: ok" if not gaps else "RESULT: gap"); sys.exit(0 if not gaps else 1)
