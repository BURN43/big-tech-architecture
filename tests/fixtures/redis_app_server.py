# Fixture: small app with cache-aside against Redis (own RESP client, standard library only).
# Usage: python3 tests/fixtures/redis_app_server.py bad|good APP_PORT REDIS_PORT
# bad  = no socket timeout, Redis error -> 500 (unintended fail-closed, hangs when Redis is frozen)
# good = timeout 0.5 s, Redis error -> response from "database" (fail-open), header X-Cache: bypass
import http.server, socket, sys
mode, port, rport = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
def redis(*args):
    s = socket.create_connection(("127.0.0.1", rport), timeout=(0.5 if mode == "good" else None))
    if mode == "good": s.settimeout(0.5)
    try:
        s.sendall(("*%d\r\n" % len(args) + "".join("$%d\r\n%s\r\n" % (len(a), a) for a in args)).encode())
        return s.recv(4096).decode()
    finally: s.close()
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def handle(self):
        try: super().handle()
        except (BrokenPipeError, ConnectionResetError): pass
    def reply(self, code, body, cache="n/a"):
        self.send_response(code); self.send_header("X-Cache", cache); self.end_headers(); self.wfile.write(body)
    def do_GET(self):
        if self.path != "/product": return self.reply(404, b"")
        try:
            r = redis("GET", "product:1")
            if r.startswith("$") and not r.startswith("$-1"): return self.reply(200, b"from-cache", "hit")
            redis("SET", "product:1", "x", "EX", "60"); return self.reply(200, b"from-db", "miss")
        except Exception:
            if mode == "good": return self.reply(200, b"from-db", "bypass")   # fail-open for read cache
            return self.reply(500, b"redis gone")
http.server.ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
