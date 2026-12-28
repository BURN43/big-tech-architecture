#!/usr/bin/env python3
# Metering test: double counting on retry, invalid quantities, correction without loss of history. Usage (local only): python3 saas-metering.py http://127.0.0.1:PORT
import sys, json, urllib.request, urllib.error
base = sys.argv[1].rstrip("/")
def call(method, path, obj=None):
    req = urllib.request.Request(base + path, method=method, data=json.dumps(obj).encode() if obj is not None else None)
    try: r = urllib.request.urlopen(req, timeout=3); return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e: return e.code, {}
gaps = []
ev = {"id": "evt-1", "customer": "c1", "qty": 25, "ts": 1700000000}
call("POST", "/events", ev); call("POST", "/events", ev); call("POST", "/events", ev)   # delivered three times (retry)
_, u = call("GET", "/usage?customer=c1")
if u.get("total") != 25: gaps.append(f"retry counts several times: sum {u.get('total')} instead of 25")
s, _ = call("POST", "/events", {"id": "evt-2", "customer": "c2", "qty": -50, "ts": 1700000001})
if s < 300: gaps.append("negative quantity accepted")
s, _ = call("POST", "/events", {"id": "evt-3", "customer": "c2", "qty": "abc", "ts": 1700000002})
if s < 300: gaps.append("quantity that is not a number accepted")
call("POST", "/events/correct", {"customer": "c1", "qty": -5, "reason": "customer double counting"})
_, u2 = call("GET", "/usage?customer=c1")
if u2.get("events", 0) < 2: gaps.append("correction overwrites instead of appending an event (history gone)")
print("Findings:", gaps or "none"); print("RESULT: ok" if not gaps else "RESULT: gap"); sys.exit(0 if not gaps else 1)
