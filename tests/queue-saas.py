#!/usr/bin/env python3
# Job queue test (only your own test server, never live). Usage: python3 queue-saas.py http://127.0.0.1:PORT
#   Selftest with fixture bad and good: python3 queue-saas.py selftest   (takes about 15 s)
# Checks: double delivery of a slow job (idempotency), poison message (upper limit, backoff, dead letter store),
# normal jobs blocked behind a poison message, backlog metric in /stats.
import sys, json, time, urllib.request, urllib.error, subprocess, os, socket
def run(base):
    def call(path, method="GET"):
        try: r = urllib.request.urlopen(urllib.request.Request(base + path, method=method), timeout=10); return json.loads(r.read() or b"{}")
        except urllib.error.HTTPError: return {}
    res = []
    def rec(name, ok, evidence): ok = bool(ok); res.append(ok); print(f"{'ok   ' if ok else 'GAP  '} | {name} | {evidence}")
    call("/jobs?id=s1&type=slow", "POST"); time.sleep(3.0); s = call("/jobs/s1")
    rec("Slow job (longer than the visibility timeout) takes effect exactly once", s.get("effects") == 1, f"deliveries {len(s.get('attempts', []))}, effects {s.get('effects')}")
    [call("/jobs?id=p%d&type=poison" % i, "POST") for i in (1, 2, 3)]; call("/jobs?id=o1&type=ok", "POST"); time.sleep(5.0)
    p = call("/jobs/p1"); o = call("/jobs/o1"); n = len(p.get("attempts", []))
    rec("Poison message: attempts limited (at most 10 in 5 s)", n <= 10, f"{n} attempts in 5 s")
    rec("Poison message ends up in the dead letter store", p.get("state") == "dead", f"state {p.get('state')}")
    a = p.get("attempts", []); gaps = [b - x for x, b in zip(a, a[1:])]
    # gaps[0] > 0.05: without a real wait time the gaps are close to 0 and their ratio is chance
    rec("Wait time between attempts grows (backoff)", len(gaps) >= 3 and gaps[0] > 0.05 and gaps[-1] > 1.5 * gaps[0], f"gaps {[round(g, 2) for g in gaps[:6]]}")
    rec("Normal job behind 3 poison messages (2 workers) is still processed", o.get("state") == "done", f"state {o.get('state')}")
    st = call("/stats"); rec("Backlog metric present (queue depth and age of the oldest job)", "depth" in st and "oldest_age_s" in st, f"/stats: {st}")
    print("RESULT: ok" if all(res) else f"RESULT: gap ({res.count(False)} of {len(res)} checks)"); return res
def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p
def wait_port(port):
    for _ in range(100):
        try: socket.create_connection(("127.0.0.1", port), 0.2).close(); return
        except OSError: time.sleep(0.1)
    raise SystemExit("Fixture does not start")
def selftest():
    d = os.path.dirname(os.path.abspath(__file__)); out = {}
    for mode in ("bad", "good"):
        port = free_port(); p = subprocess.Popen([sys.executable, d + "/fixtures/queue_saas_server.py", mode, str(port)])
        try: wait_port(port); print(f"--- Fixture {mode} (Port {port})"); out[mode] = run(f"http://127.0.0.1:{port}")
        finally: p.terminate()
    ok = not any(out["bad"]) and all(out["good"])   # bad must fail every single check
    print("SELFTEST:", "ok (bad fails every check, good passes all)" if ok else "FAILED"); sys.exit(0 if ok else 1)
if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "selftest": selftest()
    elif len(sys.argv) > 1: sys.exit(0 if all(run(sys.argv[1].rstrip("/"))) else 1)
    else: print(__doc__); sys.exit(2)
