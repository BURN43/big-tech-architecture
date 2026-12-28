#!/usr/bin/env python3
# Test of API versioning per account. Usage (only your own test server): python3 saas-apiversion.py http://127.0.0.1:PORT
import sys, json, urllib.request, urllib.error
base = sys.argv[1].rstrip("/")
def call(method, path, hdr=None):
    req = urllib.request.Request(base + path, method=method, headers=hdr or {}, data=b"" if method == "POST" else None)
    try: r = urllib.request.urlopen(req, timeout=3); return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e: return e.code, {}
gaps = []
_, a0 = call("GET", "/v1/bank_account", {"X-Account": "acct_old"})
call("POST", "/admin/ship_new_default")                     # provider ships a new response shape
_, a1 = call("GET", "/v1/bank_account", {"X-Account": "acct_old"})
if a0 != a1 or "verified" not in a1: gaps.append("pinned account gets a changed response shape after a deploy (breaking change)")
_, n1 = call("GET", "/v1/bank_account", {"X-Account": "acct_new"})
if "status" not in n1: gaps.append("new account does not get the new shape")
_, h = call("GET", "/v1/bank_account", {"X-Account": "acct_old", "Stripe-Version": "2017-05-24"})
if "status" not in h: gaps.append("version header per request is ignored")
_, ev = call("GET", "/v1/events/evt_1", {"X-Account": "acct_old"})
if not ev.get("id") or "verified" not in ev.get("data", {}): gaps.append("event without a stable id or later rewritten to the new version")
print("Findings:", gaps or "none"); print("RESULT: ok" if not gaps else "RESULT: gap"); sys.exit(0 if not gaps else 1)
