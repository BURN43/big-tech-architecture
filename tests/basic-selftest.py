#!/usr/bin/env python3
# Selftest of the seven basic tests (tenants, roles, webhook, idempotency, price, timeout, rate limit). Usage: python3 basic-selftest.py
# Checks: bad -> gap (1), good -> ok (0) and above all: server down, wrong path, wrong token -> unclear (2), never ok.
import concurrent.futures, http.server, itertools, json, os, socket, subprocess, sys, threading, time
D = os.path.dirname(os.path.abspath(__file__)); bad = []
def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p
class Srv:
    def __init__(self, fx, mode): self.p = free_port(); self.pr = subprocess.Popen([sys.executable, f"{D}/fixtures/{fx}", mode, str(self.p)])
    def __enter__(self):
        for _ in range(100):
            try: socket.create_connection(("127.0.0.1", self.p), 0.2).close(); return f"http://127.0.0.1:{self.p}"
            except OSError: time.sleep(0.05)
        sys.exit("Fixture does not start")
    def __exit__(self, *a): self.pr.terminate(); self.pr.wait()
def t(name, want, script, *args, **env):
    r = subprocess.run(["bash", f"{D}/{script}", *args], capture_output=True, text=True, env={**os.environ, **env})
    word = {0: "RESULT: ok", 1: "RESULT: gap", 2: "RESULT: unclear"}[want]; ok = r.returncode == want and word in r.stdout
    print(f"{'ok    ' if ok else 'FAILED'} | {script[:-3]:17} | {name} -> {r.returncode}")
    if not ok: bad.append(f"{script} {name}"); print(r.stdout + r.stderr)
class Constant(http.server.BaseHTTPRequestHandler):
    """Always answers the same (/constant), always differently (/counter) or empty (/empty): no comparison test may report ok here. /stripe checks Stripe signatures."""
    n = itertools.count()
    def log_message(self, *a): pass
    def do_POST(self):
        import hashlib, hmac
        raw = self.rfile.read(int(self.headers.get("Content-Length", 0) or 0)); code = 200
        body = {"/constant": b'{"ok":true}', "/counter": json.dumps({"id": next(self.n)}).encode()}.get(self.path, b"")
        if self.path == "/stripe":
            h = dict(x.split("=", 1) for x in self.headers.get("Stripe-Signature", "").split(",") if "=" in x)
            code = 200 if abs(time.time() - int(h.get("t") or 0)) < 300 and hmac.compare_digest(h.get("v1", ""), hmac.new(b"test_secret", h.get("t", "").encode() + b"." + raw, hashlib.sha256).hexdigest()) else 400
        self.send_response(code); self.end_headers(); self.wfile.write(body)
class Flawed(http.server.BaseHTTPRequestHandler):
    """Counterexamples from the review: per path exactly one behaviour that once fooled a test."""
    b = {"double": 0, "late": 0, "late2": 0, "late3": 0}; lock = threading.Lock(); pending = set(); me = {}; seen = {}; n = itertools.count(1)
    def log_message(self, *a): pass
    def handle(self):
        try: super().handle()
        except (BrokenPipeError, ConnectionResetError): pass
    def out(self, code, x, hdr=None):
        self.send_response(code)
        for k, v in (hdr or {}).items(): self.send_header(k, v)
        self.end_headers(); self.wfile.write(x if isinstance(x, bytes) else json.dumps(x).encode())
    def do_GET(self):
        p = self.path; tok = self.headers.get("Authorization", "")[7:]
        if p.startswith("/stats/"): return self.out(200, {"bookings": self.b[p[7:]]})
        if p == "/slow500": time.sleep(2); return self.out(500, {})
        if p == "/abort": time.sleep(2); return self.close_connection
        if p == "/me/lists": return self.out(200, {"role": "user", "permissions": ["a", "b"] if next(self.n) % 2 else ["b", "a"]})
        if p.startswith("/html/"): return self.out(200, b"<!doctype html><div id=root></div>")   # web app: every address returns the same page
        if p.startswith("/okjson/"): return self.out(200, {"ok": True})
        if p.startswith("/me/"): return self.out(200, {"user": {"role": "user", "isAdmin": False, **(self.me.get(p, {}) if p != "/me/token" or tok == "new" else {})}})
        if p.startswith("/adm/"): return self.out(200 if tok == "adm" else 403, {})
        if p.startswith("/inv200/"):   # secure, but answers with 200 and an error text
            i = p[8:]; return self.out(200, {"id": i, "sum": 5} if {"tokA": "1", "tokB": "2"}.get(tok) == i else {"error": "not found", "id": i})
        if p.startswith("/inv404/"): return self.out(200 if p == "/inv404/1" and tok == "tokA" else 404, {"id": "1"})
        if p.startswith("/invtime/"): return self.out(200, {"id": p[9:], "sum": 5, "time": time.time_ns()})   # open, with timestamp
        self.out(404, {})
    def do_PATCH(self):
        d = json.loads(self.rfile.read(int(self.headers["Content-Length"]))); k = self.path[4:]
        if k == "strict" or k == "required" and "name" not in d: return self.out(400, {})   # strict: rejects everything, even harmless changes
        take = {"roles": "roles", "super": "superuser", "group": "groups", "group-single": "group", "required": "role"}.get(k)
        if take in d: self.me.setdefault(self.path, {})[take] = d[take]
        if k == "nest" and "user" in d: self.me.setdefault(self.path, {}).update(d["user"])
        if self.path in ("/me/isadmin", "/me/token"): self.me.setdefault(self.path, {}).update({k: v for k, v in d.items() if k == "isAdmin"})
        self.out(200, {})
    def do_POST(self):
        import hashlib, hmac
        raw = self.rfile.read(int(self.headers.get("Content-Length", 0) or 0)); p = self.path; sig = self.headers.get("X-Signature", "")
        mac = lambda x: hmac.new(b"test_secret", x, hashlib.sha256).hexdigest()
        if p.startswith("/role/"): return self.out(403, {})
        if p.startswith("/rl-"):
            k = p + (self.headers.get("X-Forwarded-For", "") if p == "/rl-xff" else ""); self.b[k] = self.b.get(k, 0) + 1
            if p in ("/rl-405", "/rl-500"): return self.out(int(p[4:]), {})
            if p != "/rl-none" and self.b[k] > (0 if p == "/rl-always" else 80 if p.startswith("/rl-high") else 20): return self.out(429, {}, {} if p == "/rl-without" else {"Retry-After": "60"})
            return self.out(401, {})
        if p == "/emptysig": return self.out(200 if sig == mac(raw) or "X-Signature" in self.headers and not sig else 401, {})
        if p == "/shortsig": return self.out(200 if sig[:32] == mac(raw)[:32] else 401, {})
        if p == "/length": return self.out(200 if len(sig) == 64 else 401, {})
        if p == "/stripe-old":
            h = dict(x.split("=", 1) for x in self.headers.get("Stripe-Signature", "").split(",") if "=" in x); return self.out(200 if h.get("v1") == mac(h.get("t", "").encode() + b"." + raw) else 400, {})
        if p.startswith("/wh/"):
            if sig != mac(raw): return self.out(401, {})
            k = p[4:]; dup = raw in self.seen; self.seen[raw] = 1
            if k == "double": self.b[k] += 1
            elif k in ("late2", "late3") or not dup: threading.Timer((5.5 if k == "late3" else 2.4) if dup else 1.5, lambda: self.b.__setitem__(k, self.b[k] + 1)).start()
            return self.out(200, {})
        key = self.headers.get("Idempotency-Key", "")
        if p == "/idem-race":   # checks, waits, writes: correct one after another, duplicated when concurrent
            if key not in self.seen: i = next(self.n); time.sleep(0.15); self.seen[key] = i; return self.out(200, {"id": i})
            return self.out(200, {"id": self.seen[key]})
        if p in ("/idem-409", "/idem-500"):   # second concurrent call is turned away
            with self.lock: is_first = key not in self.seen and key not in self.pending; self.pending.add(key)
            if not is_first and key not in self.seen: return self.out(int(p[6:]), {})
            if is_first: time.sleep(0.3); self.seen[key] = next(self.n)
            return self.out(200, {"id": self.seen[key]})
        if p == "/idem-time": return self.out(200, {"id": self.seen.setdefault(key, next(self.n)), "time": time.time_ns()})
        if p == "/idem-echo": return self.out(200, {"key": key})
        if p == "/idem-field": return self.out(200, {"nr": self.seen.setdefault(key, next(self.n)), "time": time.time_ns()})
        if p == "/idem-field-bad": return self.out(200, {"nr": next(self.n)})
        d = json.loads(raw or b"{}"); q = d.get("qty", 1); f = {"/cart-unit": "unitPrice", "/cart-total": "total", "/cart-min": "price"}.get(p); price = d.get(f, 1999)
        if p == "/cart-ok" and q < 1 or p == "/cart-zero" and q < 0 or p in ("/cart-unit", "/cart-total", "/cart-min", "/cart-echo2", "/cart-visible2", "/cart-total2") and q < 1: return self.out(422, {})
        if p == "/cart-min" and price < 500: return self.out(422, {})
        if p == "/cart-echo2": return self.out(200, {"total": 1999 * q, "qty": q, "price": d.get("price")})
        if p == "/cart-visible2": return self.out(200, {"total": d.get("price", 1999) * q, "qty": q, "price": d.get("price", 1999)})
        if p == "/cart-total2": return self.out(200, {"total": d.get("total", 1999 * q), "qty": q})
        if p == "/cart-large":   # customer number is the largest number, unbelievable prices are noticed
            pr = d.get("price", 1999); return self.out(200 if q > 0 and 500 <= pr <= 5000 else 422, {"customer": 90000123, "qty": q, "totals": {"total": f"{pr * q}.00"}})
        if p == "/cart-order": x = [("total", 1999 * q), ("qty", q)]; return self.out(200 if q > 0 else 422, dict(x if next(self.n) % 2 else x[::-1]))
        if p == "/cart-text200": return self.out(200, {"total": 1999 * q} if q > 0 else {"error": "Invalid quantity"})
        if p == "/cart-html200": return self.out(200, {"total": 1999 * q} if q > 0 else b"<html>Error</html>")
        if p.startswith("/cart-"): return self.out(200, {"total": price * q})
        self.out(404, {})
off = f"http://127.0.0.1:{free_port()}"
def pair(mode, want):
    with Srv("server.py", mode) as u:
        t(mode, want, "tenant-isolation.sh", u + "/api/invoices", "tokA", "2", "tokB", "1"); t(mode + " short form", 1 if want else 2, "tenant-isolation.sh", u + "/api/invoices", "tokA", "2", OWN_ID="1")
        t(mode, want, "webhook-forgery.sh", u + "/webhook", "test_secret", u + "/stats"); t(mode, want, "idempotency.sh", u + "/order")
        t(mode, want, "price-tampering.sh", u + "/cart"); t(mode, want, "timeout.sh", u + "/slow"); t(mode, want, "ratelimit.sh", u + "/login")
        t(mode + ", wrong token", 2, "tenant-isolation.sh", u + "/api/invoices", "wrong", "2", "wrong", "1"); t(mode + ", wrong path", 2, "tenant-isolation.sh", u + "/api/nope", "tokA", "2", "tokB", "1")
        t(mode + ", wrong path", 2, "webhook-forgery.sh", u + "/nope", "test_secret"); t(mode + ", wrong path", 2, "idempotency.sh", u + "/nope")
        t(mode + ", wrong path", 2, "price-tampering.sh", u + "/nope"); t(mode + ", wrong path", 2, "timeout.sh", u + "/nope"); t(mode + ", wrong path", 2, "ratelimit.sh", u + "/nope")
        if mode == "good":
            t("without own ID", 2, "tenant-isolation.sh", u + "/api/invoices", "tokA", "2"); t("without secret", 2, "webhook-forgery.sh", u + "/webhook"); t("wrong secret", 2, "webhook-forgery.sh", u + "/webhook", "wrong")
            t("second run", 0, "webhook-forgery.sh", u + "/webhook", "test_secret", u + "/stats"); t("without STATS-URL", 0, "webhook-forgery.sh", u + "/webhook", "test_secret")
    with Srv("authz_server.py", mode) as u: t(mode + ", wrong token", 2, "authz-escalation.sh", u, "wrong"); t(mode + ", admin token", 2, "authz-escalation.sh", u, "tok_admin"); t(mode, want, "authz-escalation.sh", u, "tok_user", ADMIN_TOKEN="tok_admin")
def singles():
    with Srv("authz_server.py", "good") as u: t("wrong admin path", 2, "authz-escalation.sh", u, "tok_user", "/nope"); t("wrong role path", 2, "authz-escalation.sh", u, "tok_user", "/admin", "/nope/ID")
    k = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Constant); threading.Thread(target=k.serve_forever, daemon=True).start(); u = f"http://127.0.0.1:{k.server_port}"
    for p in ("/constant", "/empty"): t(p, 2, "idempotency.sh", u + p); t(p, 2, "price-tampering.sh", u + p)
    t("/counter", 2, "price-tampering.sh", u + "/counter")
    t("Stripe format", 0, "webhook-forgery.sh", u + "/stripe", "test_secret", SIGFORMAT="stripe")
    for s, a in (("tenant-isolation.sh", ["/x", "tokA", "2", "tokB", "1"]), ("authz-escalation.sh", ["", "tok_user"]), ("webhook-forgery.sh", ["/webhook", "test_secret"]), ("idempotency.sh", ["/order"]), ("price-tampering.sh", ["/cart"]), ("timeout.sh", ["/slow"]), ("ratelimit.sh", ["/login"])):
        t("server down", 2, s, off + a[0], *a[1:])
def counterexamples():   # independent of each other (own path per case), so six at a time
    g = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Flawed); threading.Thread(target=g.serve_forever, daemon=True).start(); u = f"http://127.0.0.1:{g.server_port}"
    with concurrent.futures.ThreadPoolExecutor(6) as pool:
        fs = []; start = lambda *a, **k: fs.append(pool.submit(t, *a, **k))
        for k, want in (("ok", 0), ("isadmin", 1), ("token", 0), ("roles", 1), ("super", 1), ("group", 1), ("group-single", 1), ("nest", 1), ("required", 1), ("strict", 2), ("lists", 0)): start(f"profile {k}", want, "authz-escalation.sh", u, "tok", f"/adm/{k}", "/role/ID", f"/me/{k}")
        start("role only in the new token", 1, "authz-escalation.sh", u, "tok", "/adm/token", "/role/ID", "/me/token", NEW_LOGIN="echo new")
        for k, want in (("ok", 0), ("negative", 1), ("zero", 2), ("unit", 1), ("total", 1), ("min", 1), ("echo2", 2), ("visible2", 1), ("total2", 1), ("large", 1), ("order", 0), ("text200", 0), ("html200", 2)): start(f"cart {k}", want, "price-tampering.sh", f"{u}/cart-{k}")
        start("200 with error text", 2, "tenant-isolation.sh", u + "/inv200", "tokA", "2", "tokB", "1"); start("short form, 200 with error text", 2, "tenant-isolation.sh", u + "/inv200", "tokA", "2", OWN_ID="1"); start("open, with timestamp", 1, "tenant-isolation.sh", u + "/invtime", "tokA", "2", "tokB", "1"); start("short form, mistyped ID", 2, "tenant-isolation.sh", u + "/inv404", "tokA", "99", OWN_ID="1")
        for k in ("html", "okjson"): start(f"always the same response {k}", 2, "tenant-isolation.sh", f"{u}/{k}", "tokA", "2", "tokB", "1")
        for k, want in (("none", 1), ("without", 1), ("ok", 0), ("xff", 2), ("always", 2), ("405", 2), ("500", 2), ("high", 1)): start(f"limit {k}", want, "ratelimit.sh", f"{u}/rl-{k}")
        start("limit high2, more requests", 0, "ratelimit.sh", f"{u}/rl-high2", COUNT="90")
        start("empty signature", 1, "webhook-forgery.sh", u + "/emptysig"); start("signature only half compared", 1, "webhook-forgery.sh", u + "/shortsig", "test_secret")
        start("signature only by length", 1, "webhook-forgery.sh", u + "/length", "test_secret"); start("length, without secret", 1, "webhook-forgery.sh", u + "/length"); start("old timestamp", 1, "webhook-forgery.sh", u + "/stripe-old", "test_secret", SIGFORMAT="stripe")
        for k, want in (("double", 1), ("late", 0), ("late2", 1), ("late3", 1)): start(f"booking {k}", want, "webhook-forgery.sh", f"{u}/wh/{k}", "test_secret", f"{u}/stats/{k}")
        for k, want in (("time", 0), ("echo", 2), ("field", 2), ("field-bad", 2), ("race", 1), ("409", 0), ("500", 2)): start(f"response {k}", want, "idempotency.sh", f"{u}/idem-{k}")
        start("FIELD set", 0, "idempotency.sh", u + "/idem-field", FIELD="nr"); start("FIELD set, double", 1, "idempotency.sh", u + "/idem-field-bad", FIELD="nr")
        for k in ("slow500", "abort"): start(k, 1, "timeout.sh", f"{u}/{k}", "1")
    for f in fs: f.result()
with concurrent.futures.ThreadPoolExecutor(4) as groups:   # own server per group
    for f in [groups.submit(pair, "bad", 1), groups.submit(pair, "good", 0), groups.submit(singles), groups.submit(counterexamples)]: f.result()
print("SELFTEST:", "FAILED " + "; ".join(bad) if bad else "ok"); sys.exit(1 if bad else 0)
