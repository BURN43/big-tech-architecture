# Fixture: API with (good) and without (bad) operating limits. Local only!
# Usage: python3 tests/fixtures/api_limits_server.py bad|good PORT
# Endpoints: GET /items?limit=&cursor=&sort=  POST /upload  POST /bulk  POST /items (JSON validation)
# bad  = limit unbounded, sorting by any field, body without size limit, bulk unbounded, inconsistent errors (text/HTML)
# good = limit capped at 100 (default 50), sorting only via allowlist, body max 1 MB (413), bulk max 100, errors as application/problem+json
import http.server, sys, json
mode, port = sys.argv[1], int(sys.argv[2]); MAXLIM, MAXBODY, MAXBULK, TOTAL = 100, 1_000_000, 100, 5_000_000
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def handle(self):
        try: super().handle()
        except (BrokenPipeError, ConnectionResetError): pass
    def send(self, code, obj, ctype="application/json", close=False):
        b = obj if isinstance(obj, bytes) else json.dumps(obj).encode()
        self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(b)))
        if close: self.send_header("Connection", "close"); self.close_connection = True
        self.end_headers(); self.wfile.write(b)
    def problem(self, code, title, detail=""):
        if mode == "good": return self.send(code, {"type": "https://example.test/probs/" + title.lower().replace(" ", "-"), "title": title, "status": code, "detail": detail}, "application/problem+json")
        self.send(code, ("<html>Error: " + title + "</html>").encode() if code >= 500 else (title).encode(), "text/html")   # bad: format differs per case
    def do_GET(self):
        if not self.path.startswith("/items"): return self.send(404, {})
        q = dict(p.split("=", 1) for p in self.path.split("?", 1)[-1].split("&") if "=" in p)
        sort = q.get("sort", "id")
        if mode == "good" and sort not in ("id", "created_at"): return self.problem(400, "Invalid sort", "allowed: id, created_at")
        if mode == "bad" and sort not in ("id", "created_at"): return self.problem(500, "Internal error", "unknown column " + sort)  # bug: raw DB error
        try: limit = int(q.get("limit", 50))
        except ValueError: return self.problem(400, "Invalid limit")
        if limit < 1: return self.problem(400, "Invalid limit")
        if mode == "good": limit = min(limit, MAXLIM)
        start = int(q.get("cursor", 0) or 0); n = min(limit, max(0, TOTAL - start), 2_000_000)
        items = [{"id": i} for i in range(start, start + n)]
        nxt = str(start + n) if start + n < TOTAL else ""
        self.send(200, {"items": items, "next_cursor": nxt})
    def do_POST(self):
        cl = int(self.headers.get("Content-Length", 0) or 0)
        if mode == "good" and cl > MAXBODY:
            left = cl
            while left > 0:                      # discard without storing, then 413
                c = self.rfile.read(min(65536, left))
                if not c: break
                left -= len(c)
            return self.problem(413, "Payload too large", f"max {MAXBODY} bytes")
        raw = self.rfile.read(cl)
        if self.path == "/upload": return self.send(200, {"bytes": len(raw)})
        try: d = json.loads(raw or b"{}")
        except ValueError: return self.problem(400 if mode == "good" else 500, "Invalid JSON")
        if self.path == "/bulk":
            n = len(d.get("items", []))
            if mode == "good" and n > MAXBULK: return self.problem(422, "Too many items", f"max {MAXBULK}")
            return self.send(200, {"accepted": n})
        if self.path == "/items":
            if not isinstance(d.get("name"), str) or len(d.get("name", "")) > 100:
                if mode == "good": return self.problem(422, "Validation failed", "name: string, max 100")
            return self.send(201, {"id": 1})
        self.send(404, {})
http.server.ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
