#!/usr/bin/env python3
# Ledger test: debit=credit, immutability, duplicate booking. Usage (local only): python3 saas-ledger.py http://127.0.0.1:PORT
import sys, json, urllib.request, urllib.error
base = sys.argv[1].rstrip("/")
def call(method, path, obj=None):
    req = urllib.request.Request(base + path, method=method, data=json.dumps(obj).encode() if obj is not None else None)
    try: r = urllib.request.urlopen(req, timeout=3); return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e: return e.code, {}
gaps = []
s, _ = call("POST", "/journal", {"id": "j1", "lines": [{"account": "pending", "amount": 10000}, {"account": "payments", "amount": -10000}]})
if s not in (200, 201): print("RESULT: unclear (valid booking rejected)"); sys.exit(2)
call("POST", "/journal", {"id": "j1", "lines": [{"account": "pending", "amount": 10000}, {"account": "payments", "amount": -10000}]})  # repeat (retry)
s, t = call("GET", "/trial")
if t.get("entries") != 1 or t.get("balances", {}).get("pending") != 10000: gaps.append("repeated booking id is booked twice")
s, _ = call("POST", "/journal", {"id": "j2", "lines": [{"account": "pending", "amount": 5000}, {"account": "payments", "amount": -4000}]})
if s < 300: gaps.append("unbalanced booking (sum 1000 cents) accepted")
s, t = call("GET", "/trial")
if t.get("sum") != 0: gaps.append(f"sum of all lines is {t.get('sum')} instead of 0")
s, _ = call("PUT", "/journal/j1", {"lines": [{"account": "pending", "amount": 1}, {"account": "payments", "amount": -1}]})
if s < 300: gaps.append("booking can be changed afterwards via PUT")
s, _ = call("DELETE", "/journal/j1")
if s < 300: gaps.append("booking can be deleted via DELETE")
print("Findings:", gaps or "none")
print("RESULT: ok" if not gaps else "RESULT: gap"); sys.exit(0 if not gaps else 1)
