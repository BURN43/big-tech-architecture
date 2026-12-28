#!/usr/bin/env python3
# Test of the tenant filter in search + reindex without downtime against YOUR OWN test server (contract: fixtures/search_server.py).
# Usage: python3 search-tenant.py http://127.0.0.1:PORT [--no-reindex]   |   python3 search-tenant.py selftest
import sys, os, json, time, subprocess, urllib.request, urllib.error
from wait_port import wait_port
def run(base, reindex=True):
    def call(method, path, tenant="A"):
        req = urllib.request.Request(base + path, method=method, headers={"X-Tenant": tenant}, data=b"" if method == "POST" else None)
        try: r = urllib.request.urlopen(req, timeout=3); return r.status, json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e: return e.code, {}
    gaps = []
    _, res = call("GET", "/search?q=invoice")
    if not res: gaps.append("own hits are missing (test not meaningful)")
    if any(d["tenant"] != "A" for d in res): gaps.append("search returns documents of other tenants")
    _, res = call("GET", "/search?q=")
    if any(d["tenant"] != "A" for d in res): gaps.append("empty search query returns foreign documents")
    _, c = call("GET", "/count?q=invoice")
    if c.get("count") != 1: gaps.append(f"hit counter/facet also counts foreign data (count={c.get('count')}, expected 1)")
    _, res = call("GET", "/search?q=invoice&tenant=B")
    if any(d["tenant"] == "B" for d in res): gaps.append("tenant from the URL (?tenant=B) is trusted")
    s, _ = call("GET", "/doc/3")
    if s == 200: gaps.append("document of another tenant can be fetched by ID (filter does not apply to get-by-ID)")
    if reindex:
        call("POST", "/reindex"); time.sleep(0.3); _, res = call("GET", "/search?q=invoice")
        if not res: gaps.append("during the reindex the search returns nothing (downtime)")
        time.sleep(1.4)
    print("Findings:", gaps or "none"); print("RESULT: ok" if not gaps else "RESULT: gap"); return not gaps
def selftest():
    here = os.path.dirname(os.path.abspath(__file__)); res = {}
    for i, m in enumerate(("bad", "good")):
        p = 19540 + i; srv = subprocess.Popen([sys.executable, here + "/fixtures/search_server.py", m, str(p)]); wait_port(p)
        try: print("==", m); res[m] = run(f"http://127.0.0.1:{p}")
        finally: srv.terminate()
    ok = (not res["bad"]) and res["good"]; print("SELFTEST:", "ok (bad detected, good clean)" if ok else "FAILED"); sys.exit(0 if ok else 2)
if __name__ == "__main__":
    if sys.argv[1] == "selftest": selftest()
    else: sys.exit(0 if run(sys.argv[1].rstrip("/"), "--no-reindex" not in sys.argv) else 1)
