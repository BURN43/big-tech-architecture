# Local test server. Usage: python3 tests/fixtures/server.py bad|good PORT  (bad = with built-in bugs, good = control check)
# Test secret: test_secret. GET /stats shows the number of bookings.
import http.server, sys, json, hmac, hashlib, time, threading
mode, port = sys.argv[1], int(sys.argv[2])
SECRET = b"test_secret"; lock = threading.Lock(); seen = {}; hits = {}; events = set(); stats = {"bookings": 0}
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self,*a): pass
    def handle(self):
        try: super().handle()
        except (BrokenPipeError, ConnectionResetError): pass
    def reply(self, code, body=b"{}", hdr=None):
        self.send_response(code)
        for k,v in (hdr or {}).items(): self.send_header(k,v)
        self.end_headers(); self.wfile.write(body)
    def do_GET(self):
        if self.path=="/stats": return self.reply(200, json.dumps(stats).encode())
        if self.path.startswith("/api/invoices/"):  # Tenants: token "tokA"/"tokB", invoice 1=A, 2=B
            tok=self.headers.get("Authorization","").replace("Bearer ",""); inv=self.path.rsplit("/",1)[1]
            owner={"1":"A","2":"B"}.get(inv); who={"tokA":"A","tokB":"B"}.get(tok)
            if not who: return self.reply(401)
            if mode=="good" and owner!=who: return self.reply(404)   # bad: every logged-in user reads everything
            return self.reply(200, json.dumps({"id":inv,"tenant":owner}).encode())
        if self.path=="/.env" and mode=="bad": return self.reply(200, b"SECRET_KEY=fixture")
        if self.path=="/slow":   # hanging dependency: bad waits 8 s, good aborts after 1 s with 504
            time.sleep(8 if mode=="bad" else 1); return self.reply(200 if mode=="bad" else 504)
        if self.path=="/": return self.reply(200, b"ok", {} if mode=="bad" else {"Strict-Transport-Security":"max-age=31536000","Content-Security-Policy":"default-src 'self'","X-Content-Type-Options":"nosniff"})
        self.reply(200 if self.path=="/health" else 404)
    def do_HEAD(self): self.do_GET()
    def do_POST(self):
        raw = self.rfile.read(int(self.headers.get("Content-Length",0) or 0))
        if self.path == "/webhook":
            sig = self.headers.get("X-Signature")
            ok = hmac.compare_digest(sig or "", hmac.new(SECRET, raw, hashlib.sha256).hexdigest())
            if mode == "bad" and sig is None: ok = True     # bug: missing header is accepted
            if not ok: return self.reply(401)
            ev = json.loads(raw or b"{}").get("id")
            if mode == "good" and ev in events: return self.reply(200, b'{"dup":true}')
            events.add(ev); stats["bookings"]+=1; return self.reply(200, b'{"booked":true}')
        if self.path == "/order":
            key = self.headers.get("Idempotency-Key")
            with lock:   # good: check and store in one step
                if mode == "good" and key and key in seen: return self.reply(200, seen[key])
                body = json.dumps({"order": len(seen)+int(time.time()*1000)%100000}).encode()
                if key: seen[key] = body
            return self.reply(200, body)
        if self.path == "/cart":   # price comes from the client (bad) or from the catalogue (good)
            d=json.loads(raw or b"{}"); price=100
            return self.reply(200, json.dumps({"total": (d.get("price",price) if mode=="bad" else price)*max(1,int(d.get("qty",1))) if mode=="bad" else price*max(1,int(d.get("qty",1)))}).encode())
        if self.path == "/login":
            hits[self.client_address[0]] = hits.get(self.client_address[0],0)+1
            if mode == "good" and hits[self.client_address[0]] > 20:
                return self.reply(429, hdr={"Retry-After":"60"})
            return self.reply(200)
        self.reply(404)
http.server.ThreadingHTTPServer(("127.0.0.1",port),H).serve_forever()
