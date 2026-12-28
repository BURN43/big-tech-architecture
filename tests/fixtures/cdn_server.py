# Fixture: origin + simple shared cache ("Edge"). Usage: python3 tests/fixtures/cdn_server.py bad|good EDGE_PORT
# The origin runs on EDGE_PORT+1. The edge caches like a CDN with the rules "static file extension" and "Cache-Control public":
#   - cache key = method + path (query and headers do NOT count, unless Vary names them)
#   - not cached with Cache-Control private/no-store or Set-Cookie (like the default rules of common CDNs)
#   - file extension .css/.js/.png counts as static and is cached unless the origin says private/no-store
# Paths: /account (private, Cookie sid=A|B), /account/x.css (path mapping, web Cache Deception), /home (reflects X-Forwarded-Host), /static/app.css
# bad  = private without Cache-Control, /account/x.css serves private data with public, /home reflects header without Vary
# good = private with "private, no-store", path mapping 404, no reflection, Vary where needed
import http.server, sys, threading, urllib.request, time
mode, eport = sys.argv[1], int(sys.argv[2]); oport = eport + 1
cache = {}
class Origin(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        sid = (self.headers.get("Cookie") or "").replace("sid=", "")
        h, body = {}, b"x"; self.path = self.path.split("?")[0]
        if self.path.startswith("/static/"): h, body = {"Cache-Control": "public, max-age=3600"}, b"css"
        elif self.path == "/account" or (self.path.startswith("/account/") and mode == "bad"):
            body = ("account-of-" + (sid or "anonymous")).encode()
            if mode == "good": h = {"Cache-Control": "private, no-store"}
            elif self.path.endswith(".css"): h = {"Cache-Control": "public, max-age=3600"}   # bad: "it is static, after all"
        elif self.path.startswith("/account/"): self.send_response(404); self.end_headers(); return
        elif self.path == "/home":
            fh = self.headers.get("X-Forwarded-Host", "")
            if mode == "bad": body, h = ("<script src=//%s/a.js>" % fh).encode(), {"Cache-Control": "public, max-age=60"}
            else: body, h = b"<h1>home</h1>", {"Cache-Control": "public, max-age=60", "Vary": "Accept-Encoding"}
        self.send_response(200)
        for k, v in h.items(): self.send_header(k, v)
        self.end_headers(); self.wfile.write(body)
class Edge(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        key = self.path.split("?")[0]
        if key in cache: return self.out(cache[key][0], cache[key][1], cache[key][2], "HIT")
        req = urllib.request.Request("http://127.0.0.1:%d%s" % (oport, self.path))
        for n in ("Cookie", "X-Forwarded-Host"):
            if self.headers.get(n): req.add_header(n, self.headers[n])
        try: r = urllib.request.urlopen(req); code, hdr, body = r.status, dict(r.headers), r.read()
        except urllib.error.HTTPError as e: code, hdr, body = e.code, dict(e.headers), e.read()
        cc = hdr.get("Cache-Control", "").lower(); static = key.endswith((".css", ".js", ".png"))
        if code == 200 and "private" not in cc and "no-store" not in cc and "Set-Cookie" not in hdr and (static or "public" in cc):
            cache[key] = (code, hdr, body)
        self.out(code, hdr, body, "MISS")
    def out(self, code, hdr, body, st):
        self.send_response(code)
        for k in ("Cache-Control", "Vary"):
            if k in hdr: self.send_header(k, hdr[k])
        self.send_header("X-Edge", st); self.end_headers(); self.wfile.write(body)
threading.Thread(target=http.server.ThreadingHTTPServer(("127.0.0.1", oport), Origin).serve_forever, daemon=True).start()
http.server.ThreadingHTTPServer(("127.0.0.1", eport), Edge).serve_forever()
