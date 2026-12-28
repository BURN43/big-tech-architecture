# Fixture: app with secret management. Local only! All "secrets" are invented test values.
# Usage: python3 tests/fixtures/secrets_server.py bad|good PORT
# bad  = secret in the client bundle (inlining), plain-text secrets/connection URL/bearer token in the log, /.env reachable,
#        rotation makes the old key invalid at once (running callers fail), integration key may also use /admin
# good = only a public value in the bundle, log masked, /.env 404, rotation with overlap until /revoke-old, integration key only /read
import http.server, sys, json
mode, port = sys.argv[1], int(sys.argv[2])
# Split on purpose, so that secret scanners do not report these invented values.
FAKE_SK = "sk_" + "live_51Nq8ZxK2mP4vR7tYb3Wc9LdE"
FAKE_GH = "gh" + "p_aB3dE6gH9jK2mN5pQ8sT1vW4yZ7cF0hJ3kLm"
FAKE_DB = "postgres://app:Sup3rS3cretPw@db.internal:5432/app"
FAKE_JWT = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjMifQ.abcdefghijklmnopqrstuvwxyz0123456789ABCD"
keys = {"key-v1": "integration"}   # key -> role (role "integration" should only be allowed to read)
state = {"rotated": False}
BUNDLE_BAD = f'var cfg={{stripe:"{FAKE_SK}",gh:"{FAKE_GH}",analytics:"A-123"}};'
BUNDLE_GOOD = 'var cfg={stripe_publishable:"pk_live_publicOnlyValue123",analytics:"A-123"};'
LOG_BAD = f"2026-01-01 INFO connect {FAKE_DB}\n2026-01-01 INFO Authorization: Bearer {FAKE_JWT}\n2026-01-01 INFO charge ok key={FAKE_SK}\n"
LOG_GOOD = "2026-01-01 INFO connect postgres://app:[REDACTED]@db.internal:5432/app\n2026-01-01 INFO Authorization: Bearer [REDACTED]\n2026-01-01 INFO charge ok key=[REDACTED]\n"
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def send(self, code, body="", ctype="text/plain"):
        b = body.encode() if isinstance(body, str) else json.dumps(body).encode()
        self.send_response(code); self.send_header("Content-Type", ctype); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        p = self.path
        if p == "/static/app.js": return self.send(200, BUNDLE_BAD if mode == "bad" else BUNDLE_GOOD, "application/javascript")
        if p == "/app.log": return self.send(200, LOG_BAD if mode == "bad" else LOG_GOOD)
        if p == "/.env": return self.send(200, f"STRIPE_KEY={FAKE_SK}\n") if mode == "bad" else self.send(404)
        if p in ("/read", "/admin"):
            role = keys.get(self.headers.get("X-Key", ""))
            if role is None: return self.send(401, {"error": "bad key"})
            if p == "/admin" and role == "integration" and mode == "good": return self.send(403, {"error": "scope"})
            return self.send(200, {"ok": True})
        self.send(404)
    def do_POST(self):
        if self.path == "/rotate":
            if mode == "bad": keys.clear()
            keys["key-v2"] = "integration"; state["rotated"] = True; return self.send(200, {"new": "key-v2"})
        if self.path == "/revoke-old": keys.pop("key-v1", None); return self.send(200, {})
        self.send(404)
http.server.ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
