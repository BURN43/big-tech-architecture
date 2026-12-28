#!/usr/bin/env python3
# Database test (only your own test server, never live). Usage: python3 db-saas.py http://127.0.0.1:PORT
#   Selftest (fixture bad/good + real local Postgres, if initdb/psql are installed): python3 db-saas.py selftest
# Checks: N+1 (queries per request, header X-Query-Count), index (plan from /_test/plan), pool wait time, not holding a connection during
# an external call, deadlock with opposite lock order. The "pgdemo" part shows the mechanisms on real Postgres.
import sys, json, time, threading, urllib.request, urllib.error, subprocess, os, tempfile, shutil, socket
def run(base):
    def call(path, method="GET"):
        t0 = time.time()
        try: r = urllib.request.urlopen(urllib.request.Request(base + path, method=method), timeout=30); code, raw, h = r.status, r.read(), r.headers
        except urllib.error.HTTPError as e: code, raw, h = e.code, e.read(), e.headers
        return code, json.loads(raw or b"{}"), time.time() - t0, h
    res = []
    def rec(name, ok, evidence): ok = bool(ok); res.append(ok); print(f"{'ok   ' if ok else 'GAP  '} | {name} | {evidence}")
    n = int(call("/orders")[3].get("X-Query-Count", -1))
    rec("N+1: at most 3 queries for a list of 50 entries", 0 <= n <= 3, f"{n} queries")
    plan = " ".join(call("/_test/plan")[1].get("plan", []))
    rec("Search by email uses an index (no full scan)", "USING INDEX" in plan or "USING COVERING INDEX" in plan, plan)
    hold = [threading.Thread(target=call, args=("/hold?sec=3",)) for _ in range(5)]; [t.start() for t in hold]; time.sleep(0.4)
    c, _, dt, _ = call("/ping"); rec("Pool full: request waits at most about 1 s and then fails fast (503)", dt < 1.5, f"response {c} after {dt:.2f}s"); [t.join() for t in hold]
    t0 = time.time(); th = [threading.Thread(target=call, args=("/report",)) for _ in range(15)]; [t.start() for t in th]; [t.join() for t in th]; tot = time.time() - t0
    rec("Connection is not held during a slow external call (15 concurrent reports)", tot < 1.2, f"total time {tot:.2f}s (pool 5, call 0.6 s)")
    out = []; a = threading.Thread(target=lambda: out.append(call("/transfer?a=1&b=2", "POST")[0])); b = threading.Thread(target=lambda: out.append(call("/transfer?a=2&b=1", "POST")[0]))
    a.start(); b.start(); a.join(); b.join()
    rec("Opposite transfers 1→2 and 2→1 run without deadlock (locks in fixed order)", sorted(out) == [200, 200], f"codes {out} (simulated with Python locks)")
    print("RESULT: ok" if all(res) else f"RESULT: gap ({res.count(False)} of {len(res)} checks)"); return all(res)
def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p
def wait_port(port):
    for _ in range(100):
        try: socket.create_connection(("127.0.0.1", port), 0.2).close(); return
        except OSError: time.sleep(0.1)
    raise SystemExit("Server does not start")
def pgdemo():
    """Real Postgres (temporary, local only, free port): deadlock, order, idle_in_transaction_session_timeout."""
    bins = [b for b in ("/opt/homebrew/opt/postgresql@16/bin", "/opt/homebrew/bin", "/usr/local/bin") if os.path.exists(b + "/initdb")]
    if not bins or not shutil.which("psql"): print("pgdemo: skipped (no local Postgres)"); return None
    B = bins[0]; d = tempfile.mkdtemp(dir="/tmp"); ENV = dict(os.environ, LC_ALL="en_US.UTF-8", LANG="en_US.UTF-8"); port = str(free_port()); psql = [B + "/psql", "-h", "127.0.0.1", "-p", port, "-U", "postgres", "-d", "postgres", "-X", "-q", "-v", "ON_ERROR_STOP=1"]
    subprocess.run([B + "/initdb", "-D", d, "-U", "postgres", "-A", "trust"], check=True, capture_output=True, env=ENV)
    pg = subprocess.Popen([B + "/postgres", "-D", d, "-p", port, "-c", "listen_addresses=127.0.0.1", "-c", "unix_socket_directories=" + d, "-c", "deadlock_timeout=300ms"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=ENV)
    try:
        wait_port(int(port)); subprocess.run(psql + ["-c", "CREATE TABLE acct(id int primary key, v int); INSERT INTO acct VALUES (1,0),(2,0);"], check=True, env=ENV)
        def tx(first, second):
            sql = f"BEGIN; UPDATE acct SET v=v+1 WHERE id={first}; SELECT pg_sleep(0.6); UPDATE acct SET v=v+1 WHERE id={second}; COMMIT;"
            return subprocess.Popen(psql + ["-c", sql], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=ENV)
        def both(o1, o2):
            p1, p2 = tx(*o1), tx(*o2); r = [p.communicate() + (p.returncode,) for p in (p1, p2)]; return r
        r = both((1, 2), (2, 1)); dead = any("deadlock detected" in x[1] for x in r)
        print(f"{'ok   ' if dead else 'GAP  '} | Postgres reports a deadlock with opposite order (mechanism proven) | return codes {[x[2] for x in r]}")
        r2 = both((1, 2), (1, 2)); fine = all(x[2] == 0 for x in r2)
        print(f"{'ok   ' if fine else 'GAP  '} | Same lock order: no deadlock | return codes {[x[2] for x in r2]}")
        p = subprocess.Popen(psql, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=ENV)
        p.stdin.write("SET idle_in_transaction_session_timeout='300ms'; BEGIN; UPDATE acct SET v=v+1 WHERE id=1;\n"); p.stdin.flush(); time.sleep(1.2)
        out, err = p.communicate("SELECT 1;\n"); killed = "idle-in-transaction" in err or "terminating connection" in err or p.returncode != 0
        print(f"{'ok   ' if killed else 'GAP  '} | Open, idle transaction is ended by idle_in_transaction_session_timeout | {err.strip().splitlines()[0] if err.strip() else 'no message'}")
        return dead and fine and killed
    finally: pg.terminate(); pg.wait(); shutil.rmtree(d, ignore_errors=True)
def selftest():
    d = os.path.dirname(os.path.abspath(__file__)); out = {}
    for mode, port in (("bad", free_port()), ("good", free_port())):
        p = subprocess.Popen([sys.executable, d + "/fixtures/db_saas_server.py", mode, str(port)])
        try: wait_port(port); print(f"--- Fixture {mode} (Port {port})"); out[mode] = run(f"http://127.0.0.1:{port}")
        finally: p.terminate()
    print("--- Real local Postgres (pgdemo)"); pgr = pgdemo()
    ok = (not out["bad"]) and out["good"] and pgr is not False
    print("SELFTEST:", "ok (bad = gap, good = ok)" if ok else "FAILED"); sys.exit(0 if ok else 1)
if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "selftest": selftest()
    elif len(sys.argv) > 1 and sys.argv[1] == "pgdemo": sys.exit(0 if pgdemo() is not False else 1)
    elif len(sys.argv) > 1: sys.exit(0 if run(sys.argv[1].rstrip("/")) else 1)
    else: print(__doc__); sys.exit(2)
