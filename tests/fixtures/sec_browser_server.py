"""Small web app for XSS, CSP, CSRF and cookies. Usage: sec_browser_server.py bad|good PORT
Reports: READY port. The origin of the app is APP (as behind an HTTPS proxy)."""
import hashlib, hmac, html, json, secrets, sys, threading
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

GOOD = sys.argv[1] == "good"
APP = "https://app.example.test"
KEY = secrets.token_bytes(32)
SESSION = {}                                     # session -> email
COOKIE = "__Host-sid" if GOOD else "sid"


def csrf(sid):
    return hmac.new(KEY, ("csrf|" + sid).encode(), hashlib.sha256).hexdigest()


def js_json(value):                              # safe inside <script>
    return json.dumps(value).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def link(url):
    return url if urlsplit(url).scheme in ("http", "https") else "#"


class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def sid(self):
        c = SimpleCookie(self.headers.get("Cookie", ""))
        s = c[COOKIE].value if COOKIE in c else ""
        return s if s in SESSION else ""

    def respond(self, code, text, ctype="text/html; charset=utf-8", headers=()):
        d = text.encode()
        self.send_response(code)
        for k, v in [("Content-Type", ctype), ("Content-Length", str(len(d))), ("X-Content-Type-Options", "nosniff")] + list(headers):
            self.send_header(k, v)
        self.end_headers(); self.wfile.write(d)

    def do_GET(self):
        u = urlsplit(self.path); q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if u.path == "/login":
            s = secrets.token_urlsafe(32); SESSION[s] = "old@example.test"
            flags = "; Path=/; Secure; HttpOnly; SameSite=Lax" if GOOD else "; Path=/; Domain=example.test"
            return self.respond(200, "ok", headers=[("Set-Cookie", COOKIE + "=" + s + flags)])
        if u.path == "/search":
            w = q.get("q", ""); n = secrets.token_urlsafe(16) if GOOD else "fixed123"
            if GOOD:
                b = '<p>%s</p><input value="%s"><a href="%s">x</a><script nonce="%s">const q=%s</script>' % (
                    html.escape(w), html.escape(w, quote=True), html.escape(link(w), quote=True), n, js_json(w))
                csp = ("script-src 'nonce-%s' 'strict-dynamic'; object-src 'none'; base-uri 'none'; "
                       "form-action 'self'; frame-ancestors 'none'" % n)
            else:
                b = '<p>%s</p><input value="%s"><a href="%s">x</a><script nonce="%s">const q=%s</script>' % (w, w, w, n, json.dumps(w))
                csp = "script-src 'self' 'unsafe-inline' https://cdn.example"
            return self.respond(200, "<!doctype html>" + b, headers=[("Content-Security-Policy", csp)])
        s = self.sid()
        if not s:
            return self.respond(401, "")
        if u.path == "/csrf-token":
            return self.respond(200, csrf(s), "text/plain")
        if u.path == "/email":
            if not GOOD and "new" in q:          # gap: GET changes state
                SESSION[s] = q["new"]
            return self.respond(200, SESSION[s], "text/plain")
        self.respond(404, "")

    def allowed(self, s, token):
        if not GOOD:                             # gap: token is only checked if it is sent
            return token is None or len(token) == 64
        raw_host = (self.headers.get("Host") or "").strip().lower()
        host = raw_host[1:raw_host.index("]")] if raw_host.startswith("[") and "]" in raw_host else raw_host.rsplit(":", 1)[0]
        if host not in ("127.0.0.1", "localhost", "::1"):   # gap: foreign Host (DNS rebinding) must not act
            return False
        sfs, origin = self.headers.get("Sec-Fetch-Site"), self.headers.get("Origin")
        if sfs is not None and sfs != "same-origin":
            return False
        if origin is not None and origin != APP:
            return False
        if sfs is None and origin is None:       # no proof of origin: reject
            return False
        return token is not None and hmac.compare_digest(token.encode(), csrf(s).encode())

    def do_POST(self):
        raw = self.rfile.read(int(self.headers.get("Content-Length", 0))).decode()
        s = self.sid()
        if not s:
            return self.respond(401, "")
        if raw.startswith("{"):
            f = json.loads(raw)
        else:
            f = {k: v[0] for k, v in parse_qs(raw).items()}
        if not self.allowed(s, self.headers.get("X-CSRF-Token") or f.get("csrf")):
            return self.respond(403, "")
        SESSION[s] = f.get("new", ""); self.respond(200, "ok")


S = ThreadingHTTPServer(("127.0.0.1", int(sys.argv[2])), H)
S.daemon_threads = True
threading.Thread(target=S.serve_forever, daemon=True).start()
print("READY", S.server_port, flush=True)
sys.stdin.read()
