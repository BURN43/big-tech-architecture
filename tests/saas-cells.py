#!/usr/bin/env python3
# Blast radius test: if one cell fails, do tenants of other cells stay reachable?
# Usage (only your own test server with admin hook POST /admin/fail?cell=N): python3 saas-cells.py http://127.0.0.1:PORT
import sys, urllib.request, urllib.error
base = sys.argv[1].rstrip("/")
def get(p): 
    try: return urllib.request.urlopen(base + p, timeout=3).status
    except urllib.error.HTTPError as e: return e.code
def post(p): return urllib.request.urlopen(urllib.request.Request(base + p, method="POST", data=b""), timeout=3).status
before = (get("/t/a1"), get("/t/b1"))
post("/admin/fail?cell=2")
a, b = get("/t/a1"), get("/t/b1")
print(f"before a1/b1: {before}; after failure of cell 2: a1={a} (cell 1), b1={b} (cell 2)")
if before != (200, 200): print("RESULT: unclear (initial state not healthy)"); sys.exit(2)
if a == 200 and b != 200: print("RESULT: ok (failure stays in the cell)"); sys.exit(0)
print("RESULT: gap (tenant in a healthy cell is also affected or failure not reproduced)"); sys.exit(1)
