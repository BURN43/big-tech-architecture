#!/usr/bin/env python3
# Noisy neighbor test: tenant A floods, tenant B sends normal requests meanwhile.
# Usage (only your own test server, endpoint /work, header X-Tenant): python3 saas-quota.py http://127.0.0.1:PORT [/work]
import sys, threading, time, urllib.request, urllib.error
base = sys.argv[1].rstrip("/"); path = sys.argv[2] if len(sys.argv) > 2 else "/work"
def hit(t):
    try: return urllib.request.urlopen(urllib.request.Request(base + path, headers={"X-Tenant": t}), timeout=5).status
    except urllib.error.HTTPError as e: return e.code
    except Exception: return 0
a_codes = []; stop = time.time() + 2.5
def flood():
    while time.time() < stop: a_codes.append(hit("A")); time.sleep(0.01)
th = [threading.Thread(target=flood) for _ in range(12)]; [x.start() for x in th]
time.sleep(0.5)
b_codes = []; b_lat = []
for _ in range(5):
    t0 = time.time(); b_codes.append(hit("B")); b_lat.append(time.time() - t0); time.sleep(0.2)
[x.join() for x in th]
a_limited = a_codes.count(429)
print(f"A: {len(a_codes)} requests, of which 429: {a_limited}; B: codes {b_codes}, max latency {max(b_lat):.2f}s")
slow = max(b_lat) > 0.6   # normal latency about 0.3 s
if b_codes.count(200) == len(b_codes) and not slow and a_limited > 0: print("RESULT: ok (A is limited, B stays fast)"); sys.exit(0)
if b_codes.count(200) == len(b_codes) and not slow: print("RESULT: unclear (B stayed fast, but A was never limited: capacity possibly not exhausted)"); sys.exit(2)
print("RESULT: gap (B suffers from A, no limit per tenant)"); sys.exit(1)
