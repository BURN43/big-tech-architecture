# Local test server for the SSO/OAuth client flow, sessions and audit log. Usage: python3 tests/fixtures/sso_audit_server.py bad|good PORT
# Plays identity provider (/idp/authorize) and app (/login, /callback, /logout, /api/*) in one. Registered redirect_uri: http://app.test/cb
# Tokens for the API: tok_user (user uli), tok_admin (user ada, may read the audit log). bad = built-in bugs, good = control check.
import http.server, sys, json, secrets, time, urllib.parse as up
mode, port = sys.argv[1], int(sys.argv[2])
REG = "http://app.test/cb"; SESS = {}; AUDIT = []; TOK = {"tok_user": "uli", "tok_admin": "ada"}
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def reply(self, code, obj=None, hdr=None):
        self.send_response(code)
        for k, v in (hdr or []): self.send_header(k, v)
        self.send_header("Content-Type", "application/json"); self.end_headers()
        self.wfile.write(json.dumps(obj if obj is not None else {}).encode())
    def cookie(self, name):
        for p in self.headers.get("Cookie", "").split(";"):
            k, _, v = p.strip().partition("=")
            if k == name: return v
    def actor(self): return TOK.get(self.headers.get("Authorization", "").replace("Bearer ", ""))
    def audit(self, actor, action, detail):
        AUDIT.append({"id": len(AUDIT) + 1, "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "actor": actor, "action": action, "detail": detail})
    def do_GET(self):
        u = up.urlparse(self.path); q = dict(up.parse_qsl(u.query))
        if u.path == "/idp/authorize":
            ru = q.get("redirect_uri", "")
            ok = (ru == REG) if mode == "good" else ru.startswith("http://app.test")   # bad: prefix comparison
            if not ok: return self.reply(400, {"error": "invalid redirect_uri"})
            return self.reply(302, hdr=[("Location", ru + "?code=c1&state=" + q.get("state", ""))])
        if u.path == "/login":
            st = secrets.token_urlsafe(16) if mode == "good" else "12345"            # bad: fixed state
            return self.reply(302, hdr=[("Location", "/idp/authorize?client_id=app&redirect_uri=" + up.quote(REG, safe="") + "&state=" + st),
                                         ("Set-Cookie", "oauth_state=" + st + "; Path=/; HttpOnly; SameSite=Lax")])
        if u.path == "/callback":
            if mode == "good" and (not q.get("state") or q.get("state") != self.cookie("oauth_state")):   # bad: state is not checked
                return self.reply(400, {"error": "state mismatch"})
            if q.get("code") != "c1": return self.reply(400)
            sid = (self.cookie("sid") or secrets.token_urlsafe(16)) if mode == "bad" else secrets.token_urlsafe(16)   # bad: session fixation
            SESS[sid] = "uli"
            flags = "" if mode == "bad" else "; HttpOnly; Secure; SameSite=Lax"
            return self.reply(200, {"login": "ok"}, [("Set-Cookie", "sid=" + sid + "; Path=/" + flags)])
        if u.path == "/api/me":
            s = SESS.get(self.cookie("sid"))
            return self.reply(200, {"user": s}) if s else self.reply(401)
        if u.path == "/api/audit":
            if self.actor() != "ada": return self.reply(403)
            return self.reply(200, AUDIT)
        self.reply(404)
    def do_POST(self):
        raw = self.rfile.read(int(self.headers.get("Content-Length", 0) or 0))
        if self.path == "/logout":
            sid = self.cookie("sid")
            if mode == "good": SESS.pop(sid, None)    # bad: only the cookie is deleted, the session stays valid on the server
            return self.reply(200, hdr=[("Set-Cookie", "sid=; Path=/; Max-Age=0")])
        if self.path == "/api/settings":
            a = self.actor()
            try: d = json.loads(raw or b"{}")
            except ValueError: d = {}
            if not a:
                if mode == "good": self.audit("anonymous", "settings.denied", {})
                return self.reply(401)
            detail = d if mode == "bad" else {"fields": sorted(d.keys())}                # bad: raw body including password in the log
            if mode == "bad": detail = dict(detail, authorization=self.headers.get("Authorization"))
            self.audit(a, "settings.update", detail)
            return self.reply(200, {"saved": True})
        self.reply(404)
    def do_DELETE(self):
        if self.path.startswith("/api/audit/") and self.actor() == "ada":
            if mode == "good": return self.reply(405)
            i = int(self.path.rsplit("/", 1)[1]); AUDIT[:] = [e for e in AUDIT if e["id"] != i]; return self.reply(200)   # bad: log entries can be deleted
        self.reply(403)
http.server.ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
