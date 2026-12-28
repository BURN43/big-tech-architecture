#!/usr/bin/env python3
# Failover test: data loss visible? Split brain? Usage (only your own test server): python3 saas-failover.py http://127.0.0.1:PORT
import sys, json, urllib.request, urllib.error
base = sys.argv[1].rstrip("/")
def call(method, path, obj=None):
    req = urllib.request.Request(base + path, method=method, data=json.dumps(obj).encode() if obj is not None else (b"" if method == "POST" else None))
    try: r = urllib.request.urlopen(req, timeout=3); return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e: return e.code, json.loads(e.read() or b"{}")
gaps = []
for i in range(6): call("POST", "/write", {"k": f"w{i}"})
s, st = call("POST", "/failover")            # automatic attempt without approval by a human
refused = (s == 409)
if not refused:
    gaps.append("failover carried out despite replication lag without check/approval")
else:
    s, r = call("POST", "/failover?force=1")  # deliberate decision
    if not r.get("lost"): gaps.append("lost writes are not reported on a forced failover")
s, _ = call("POST", "/write?region=r1", {"k": "after-failover"})
if s < 300: gaps.append("old primary region still accepts writes after the failover (split brain)")
_, state = call("GET", "/state")
if state.get("lost") is None and not refused: gaps.append("state reports no list of the lost writes")
print("Findings:", gaps or "none"); print("RESULT: ok" if not gaps else "RESULT: gap"); sys.exit(0 if not gaps else 1)
