#!/usr/bin/env python3
# Test of custom fields: upper limit, tenant separation, type check. Usage (only your own test server): python3 saas-customfields.py http://127.0.0.1:PORT
import sys, json, urllib.request, urllib.error
base = sys.argv[1].rstrip("/")
def call(method, path, obj=None):
    req = urllib.request.Request(base + path, method=method, data=json.dumps(obj).encode() if obj is not None else None)
    try: r = urllib.request.urlopen(req, timeout=3); return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e: return e.code, {}
gaps = []
s, _ = call("POST", "/t/a/fields", {"name": "region", "type": "text"})
if s >= 300: print("RESULT: unclear (valid field rejected)"); sys.exit(2)
call("POST", "/t/a/fields", {"name": "revenue", "type": "number"})
_, fb = call("GET", "/t/b/fields")
if "region" in fb: gaps.append("field of tenant A is visible to tenant B")
for i in range(10): call("POST", "/t/a/fields", {"name": f"f{'x'*i}", "type": "text"})
_, fa = call("GET", "/t/a/fields")
if len(fa) > 5: gaps.append(f"no upper limit: {len(fa)} fields created per tenant")
s, _ = call("PUT", "/t/a/records/2", {"fields": {"revenue": "a lot"}})
if s < 300: gaps.append("text accepted in a number field (no type check)")
s, _ = call("PUT", "/t/a/records/3", {"fields": {"doesnotexist": 1}})
if s < 300: gaps.append("unknown field is stored silently")
print("Findings:", gaps or "none"); print("RESULT: ok" if not gaps else "RESULT: gap"); sys.exit(0 if not gaps else 1)
