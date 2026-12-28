#!/usr/bin/env python3
# Observability test (local only). Usage: python3 observability.py A_URL B_LOGS_URL | selftest
# Checks: (1) request ID is carried through both services (same ID in log A and B), (2) without an incoming ID one is generated
# and returned in the response, (3) no PII (email, card number) in the log, (4) input with a line break creates no
# forged log line, (5) metric cardinality: with 60 different users at most 10 time series and no label user_id.
import sys, os, socket, random, re, json, subprocess, time, urllib.request, urllib.parse
def req(method, url, hdr=None):
    r = urllib.request.urlopen(urllib.request.Request(url, method=method, headers=hdr or {}, data=b"" if method == "POST" else None), timeout=3)
    return r.status, dict(r.headers), r.read().decode()
def check(a, b_logs):
    gaps = []
    req("POST", f"{a}/checkout?user=u1&email=max%40example.com", {"X-Request-ID": "rid-test-1"})
    _, h, _ = req("POST", f"{a}/checkout?user=u2&email=eva%40example.com")
    new_id = h.get("X-Request-ID")
    req("POST", f"{a}/checkout?user=evil%0AINFO%20FAKE%20admin%20login%20ok&email=x%40example.com", {"X-Request-ID": "rid-inj"})
    for i in range(60): req("POST", f"{a}/checkout?user=user{i}&email=u{i}%40example.com")
    la = req("GET", f"{a}/logs")[2]; lb = req("GET", b_logs)[2]
    if not ("rid-test-1" in la and "rid-test-1" in lb): gaps.append("request ID rid-test-1 not in both services (correlation breaks at the service boundary)")
    if not new_id: gaps.append("without an incoming ID none is generated/returned")
    elif new_id not in lb: gaps.append("generated ID does not reach service B")
    pii = [p for p, rx in (("email", r"[\w.+-]+@[\w-]+\.\w+"), ("card number", r"\b\d{13,16}\b")) if re.search(rx, la + lb)]
    if pii: gaps.append("PII in the log: " + ", ".join(pii))
    if any(l.startswith("INFO FAKE") or " INFO FAKE" in l[:12] or l.strip().startswith("INFO FAKE") for l in la.splitlines()): gaps.append("log injection: forged line via line break")
    m = req("GET", f"{a}/metrics")[2]; n = len([l for l in m.splitlines() if l])
    if "user_id" in m or n > 10: gaps.append(f"metric cardinality: {n} time series after 60 users, label user_id present: {'user_id' in m}")
    print("Findings:", gaps or "none"); print("RESULT: ok" if not gaps else "RESULT: gap"); return not gaps
def start(fixture, mode, n=1):
    """Start the fixture on a random free port (n consecutive ports) so that parallel runs do not collide."""
    for _ in range(10):
        port = random.randrange(20000, 48000); ports = range(port, port + n)
        if any(socket.socket().connect_ex(("127.0.0.1", p)) == 0 for p in ports): continue
        proc = subprocess.Popen([sys.executable, f"{os.path.dirname(os.path.abspath(__file__))}/fixtures/{fixture}", mode, str(port)], stderr=subprocess.DEVNULL)
        for _ in range(100):
            time.sleep(0.1)
            if proc.poll() is not None: break   # port taken in the meantime: try again
            if all(socket.socket().connect_ex(("127.0.0.1", p)) == 0 for p in ports): return proc, port
        proc.kill()
    raise SystemExit("Fixture does not start")
if sys.argv[1] == "selftest":
    res = {}
    for m in ("bad", "good"):
        p, port = start("observability_server.py", m, 2); print(f"--- {m}")
        try: res[m] = check(f"http://127.0.0.1:{port}", f"http://127.0.0.1:{port+1}/logs")
        finally: p.kill()
    ok = (not res["bad"]) and res["good"]; print("SELFTEST:", "ok (bad detected, good clean)" if ok else "FAILED"); sys.exit(0 if ok else 1)
sys.exit(0 if check(sys.argv[1].rstrip("/"), sys.argv[2]) else 1)
