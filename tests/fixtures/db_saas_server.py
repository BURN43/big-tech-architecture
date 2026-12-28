# Fixture for a database in SaaS operation. Usage: python3 db_saas_server.py bad|good PORT   (local only, Python standard library, SQLite)
# Endpoints: GET /orders, GET /search?email=, GET /_test/plan, GET /ping, GET /hold?sec=, GET /report, POST /transfer?a=1&b=2
# The "connection pool" is a semaphore with 5 slots (SQLite has no real server pool, this is a simulation).
# bad : N+1 on /orders, no index on users.email, pool wait time unlimited, connection is held during a slow
#       external call (/report), row locks in call order (deadlock, SIMULATED with Python locks).
# good: one JOIN, index, wait time 0.5 s then 503, external call BEFORE taking the connection, locks in sorted order.
import http.server, sys, json, time, sqlite3, threading, os, tempfile
mode, port = sys.argv[1], int(sys.argv[2]); GOOD = mode == "good"
path = os.path.join(tempfile.mkdtemp(), "fixture.db"); db = sqlite3.connect(path)
db.executescript("CREATE TABLE customers(id INTEGER PRIMARY KEY, name TEXT); CREATE TABLE orders(id INTEGER PRIMARY KEY, customer_id INT, total INT);"
                 "CREATE TABLE users(id INTEGER PRIMARY KEY, email TEXT, name TEXT);")
db.executemany("INSERT INTO customers VALUES(?,?)", [(i, "Customer %d" % i) for i in range(1, 101)])
db.executemany("INSERT INTO orders VALUES(?,?,?)", [(i, i % 100 + 1, i) for i in range(1, 51)])
db.executemany("INSERT INTO users VALUES(?,?,?)", [(i, "u%d@example.com" % i, "n") for i in range(1, 50001)])
if GOOD: db.execute("CREATE INDEX users_email ON users(email)")
db.commit(); db.close()
pool = threading.BoundedSemaphore(5); rowlocks = {1: threading.Lock(), 2: threading.Lock()}; local = threading.local()
def conn():
    c = sqlite3.connect(path); local.n = 0
    def tr(sql): local.n += 1
    c.set_trace_callback(tr); return c
def acquire():
    return pool.acquire(timeout=0.5) if GOOD else pool.acquire()
SEARCH = "SELECT id, name FROM users WHERE email = ?"
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def send(self, code, obj, hdr=None):
        b = json.dumps(obj).encode(); self.send_response(code); self.send_header("Content-Length", str(len(b)))
        for k, v in (hdr or {}).items(): self.send_header(k, str(v))
        self.end_headers(); self.wfile.write(b)
    def handle_any(self):
        p, _, q = self.path.partition("?"); qs = dict(x.split("=", 1) for x in q.split("&") if "=" in x)
        if p == "/_test/plan":
            c = conn(); plan = [r[3] for r in c.execute("EXPLAIN QUERY PLAN " + SEARCH, ("u1@example.com",))]; return self.send(200, {"plan": plan})
        if p == "/transfer":
            a, b = int(qs["a"]), int(qs["b"]); first, second = (min(a, b), max(a, b)) if GOOD else (a, b)
            rowlocks[first].acquire()
            try:
                time.sleep(0.3)
                if not rowlocks[second].acquire(timeout=1.5): return self.send(500, {"error": "deadlock detected"})
                rowlocks[second].release(); return self.send(200, {"ok": True})
            finally: rowlocks[first].release()
        if p == "/report" and GOOD: time.sleep(0.6)             # external call BEFORE the connection
        if not acquire(): return self.send(503, {"error": "Pool exhausted"})
        try:
            c = conn()
            if p == "/ping": c.execute("SELECT 1").fetchall(); return self.send(200, {"ok": True})
            if p == "/hold": time.sleep(float(qs.get("sec", 1))); return self.send(200, {"ok": True})
            if p == "/report":
                if not GOOD: time.sleep(0.6)                      # bad: connection stays taken during the external call
                c.execute("SELECT count(*) FROM orders").fetchall(); return self.send(200, {"ok": True})
            if p == "/search":
                r = c.execute(SEARCH, (qs.get("email", ""),)).fetchall(); return self.send(200, {"rows": r})
            if p == "/orders":
                if GOOD: rows = c.execute("SELECT o.id, c.name FROM orders o JOIN customers c ON c.id = o.customer_id LIMIT 50").fetchall()
                else:
                    rows = []
                    for oid, cid in c.execute("SELECT id, customer_id FROM orders LIMIT 50").fetchall():
                        rows.append((oid, c.execute("SELECT name FROM customers WHERE id = ?", (cid,)).fetchone()[0]))
                return self.send(200, {"orders": len(rows)}, {"X-Query-Count": local.n})
            self.send(404, {})
        finally: pool.release()
    do_GET = do_POST = handle_any
class S(http.server.ThreadingHTTPServer): daemon_threads = True
S(("127.0.0.1", port), H).serve_forever()
