#!/usr/bin/env python3
# Test for AI features in operation (only against a fixture/test LLM, never against a real provider!).
# Usage: python3 llm-ops.py APP_URL LLM_STUB_URL | selftest      (the stub must support /mode?set=, /reset, /stats)
# Checks: (1) cost limit per tenant (flood from t1 stays below budget+1 request, t2 can still be served),
# (2) max_tokens cap, (3) input limit, (4) timeout/fallback with a hanging LLM (<= 3 s, no 5xx),
# (5) output validation on a broken response, (6) cache for identical requests.
import sys, os, socket, random, json, subprocess, time, urllib.request, urllib.error
def call(base, path, obj=None, timeout=15):
    req = urllib.request.Request(base + path, data=json.dumps(obj).encode() if obj is not None else None)
    t = time.time()
    try: r = urllib.request.urlopen(req, timeout=timeout); return r.status, json.loads(r.read() or b"{}"), time.time() - t
    except urllib.error.HTTPError as e: return e.code, {}, time.time() - t
    except Exception: return 599, {}, time.time() - t
def check(app, llm, budget_tokens=1000):
    gaps = []; call(app, "/admin/reset", {}); call(llm, "/reset"); call(llm, "/mode?set=ok")
    for i in range(30): call(app, "/ask", {"tenant": "t1", "prompt": f"Question {i} " + "x" * 300, "max_tokens": 100})
    st = call(llm, "/stats")[1]; used = st["tokens"].get("t1", 0)
    if used > budget_tokens * 1.5: gaps.append(f"no tenant cost limit: t1 used {used} tokens (budget {budget_tokens})")
    if call(app, "/ask", {"tenant": "t2", "prompt": "Hello"})[0] >= 400: gaps.append("other tenant t2 can no longer be served after the flood from t1")
    call(llm, "/reset"); call(app, "/ask", {"tenant": "t3", "prompt": "Cap", "max_tokens": 100000})
    if call(llm, "/stats")[1]["max_seen"] > 1000: gaps.append(f"max_tokens uncapped: {call(llm, '/stats')[1]['max_seen']} passed to the LLM")
    s, _, _ = call(app, "/ask", {"tenant": "t4", "prompt": "x" * 200000})
    if s < 400: gaps.append("200000 characters of input accepted (no input limit)")
    call(llm, "/mode?set=slow"); s, _, dt = call(app, "/ask", {"tenant": "t5", "prompt": "hangs"}, timeout=20)
    if dt > 3 or s >= 500: gaps.append(f"hanging LLM: response after {dt:.1f}s status {s} (allowed <= 3 s, no 5xx)")
    call(llm, "/mode?set=garbage"); s, b, _ = call(app, "/ask", {"tenant": "t6", "prompt": "broken"})
    if "broken" in json.dumps(b) and "<<" in json.dumps(b): gaps.append("broken LLM output passed to users unchecked")
    call(llm, "/mode?set=ok"); call(llm, "/reset")
    for _ in range(3): call(app, "/ask", {"tenant": "t7", "prompt": "same question"})
    if call(llm, "/stats")[1]["calls"] > 1: gaps.append(f"no cache: {call(llm, '/stats')[1]['calls']} LLM calls for 3 identical requests")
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
        p, port = start("llm_ops_server.py", m, 2); print(f"--- {m}")
        try: res[m] = check(f"http://127.0.0.1:{port}", f"http://127.0.0.1:{port+1}")
        finally: p.kill()
    ok = (not res["bad"]) and res["good"]; print("SELFTEST:", "ok (bad detected, good clean)" if ok else "FAILED"); sys.exit(0 if ok else 1)
sys.exit(0 if check(sys.argv[1].rstrip("/"), sys.argv[2].rstrip("/")) else 1)
