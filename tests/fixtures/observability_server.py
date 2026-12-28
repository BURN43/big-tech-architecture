# Fixture: two services (A = front service on PORT, B = backend on PORT+1). Local only!
# Usage: python3 tests/fixtures/observability_server.py bad|good PORT
# bad  = A does not pass the request ID on to B (B invents its own), plain-text logs with email and card number,
#        log injection possible (line break from input), metric with label user_id (unbounded cardinality)
# good = request ID (from the header or newly generated) is passed through and returned in the response, JSON logs without PII,
#        inputs escaped as values, metric only with label route/status
# Endpoints: A: POST /checkout?user=U&email=E (Header X-Request-ID optional), GET /logs, GET /metrics ; B: POST /charge, GET /logs
import http.server, sys, json, urllib.request, uuid, re, threading, time
mode, port = sys.argv[1], int(sys.argv[2]); BPORT = port + 1
logs = {"A": [], "B": []}; series = {}
def mask(s): return re.sub(r"[\w.+-]+@[\w-]+\.[\w.]+", "[email]", re.sub(r"\b\d{13,16}\b", "[card]", s))
def log(svc, rid, msg, **kv):
    if mode == "bad": logs[svc].append(f"{time.strftime('%H:%M:%S')} {svc} {msg} " + " ".join(f"{k}={v}" for k, v in kv.items()))   # plain text, unfiltered
    else: logs[svc].append(json.dumps({"svc": svc, "request_id": rid, "msg": msg, **{k: mask(str(v)) for k, v in kv.items()}}))
def metric(route, status, user):
    key = (route, status, user) if mode == "bad" else (route, status, "")
    series[key] = series.get(key, 0) + 1
class Base(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def reply(self, code, body, hdr=None, ctype="application/json"):
        b = body.encode() if isinstance(body, str) else json.dumps(body).encode()
        self.send_response(code); self.send_header("Content-Type", ctype)
        for k, v in (hdr or {}).items(): self.send_header(k, v)
        self.end_headers(); self.wfile.write(b)
class B(Base):
    def do_GET(self):
        if self.path == "/logs": return self.reply(200, "\n".join(logs["B"]), ctype="text/plain")
        self.reply(404, {})
    def do_POST(self):
        rid = self.headers.get("X-Request-ID") or ("b-" + uuid.uuid4().hex[:8])   # bad: A sends nothing, B invents a new one
        log("B", rid, "charge", card=self.headers.get("X-Card", "")); self.reply(200, {"ok": True})
class A(Base):
    def do_GET(self):
        if self.path == "/logs": return self.reply(200, "\n".join(logs["A"]), ctype="text/plain")
        if self.path == "/metrics":
            return self.reply(200, "\n".join(f'http_requests_total{{route="{r}",status="{s}"' + (f',user_id="{u}"' if u else "") + f"}} {n}" for (r, s, u), n in series.items()), ctype="text/plain")
        self.reply(404, {})
    def do_POST(self):
        q = dict(re.findall(r"[?&](\w+)=([^&]*)", self.path)); from urllib.parse import unquote
        user, email = unquote(q.get("user", "anon")), unquote(q.get("email", ""))
        rid = self.headers.get("X-Request-ID") or uuid.uuid4().hex[:12]
        log("A", rid, "checkout", user=user, email=email)
        hdr = {"X-Card": "4111111111111111"}
        if mode == "good": hdr["X-Request-ID"] = rid
        urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{BPORT}/charge", method="POST", headers=hdr, data=b""), timeout=3).read()
        metric("/checkout", 200, user); self.reply(200, {"ok": True}, {"X-Request-ID": rid} if mode == "good" else {})
for cls, p in ((B, BPORT), (A, port)):
    threading.Thread(target=http.server.ThreadingHTTPServer(("127.0.0.1", p), cls).serve_forever, daemon=True).start()
while True: time.sleep(3600)
