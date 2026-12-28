# Local test server for permissions. Usage: python3 tests/fixtures/authz_server.py bad|good PORT
# Tokens: tok_user (role user, id 1), tok_admin (role admin, id 2). bad = built-in bugs, good = control check.
import http.server, sys, json
mode, port = sys.argv[1], int(sys.argv[2])
USERS = {"1": {"id": "1", "name": "Uli", "role": "user"}, "2": {"id": "2", "name": "Ada", "role": "admin"}}
TOK = {"tok_user": "1", "tok_admin": "2"}
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def who(self):
        return TOK.get(self.headers.get("Authorization", "").replace("Bearer ", ""))
    def reply(self, code, obj=None):
        self.send_response(code); self.send_header("Content-Type", "application/json"); self.end_headers()
        self.wfile.write(json.dumps(obj if obj is not None else {}).encode())
    def body(self):
        raw = self.rfile.read(int(self.headers.get("Content-Length", 0) or 0))
        try: return json.loads(raw or b"{}")
        except ValueError: return {}
    def need_admin(self, uid):
        if not uid: self.reply(401); return False
        if mode == "good" and USERS[uid]["role"] != "admin":   # bad: only "logged in" is checked
            self.reply(403); return False
        return True
    def do_GET(self):
        uid = self.who()
        if self.path == "/api/me": return self.reply(200, USERS[uid]) if uid else self.reply(401)
        if self.path in ("/api/admin/users", "/admin"):
            if self.need_admin(uid): return self.reply(200, list(USERS.values()))
            return
        self.reply(404)
    def do_PATCH(self):
        uid = self.who(); d = self.body()
        if self.path == "/api/me" and uid:
            allowed = ("name",) if mode == "good" else tuple(d.keys())   # bad: mass assignment, everything is accepted
            for k in allowed:
                if k in d: USERS[uid][k] = d[k]
            return self.reply(200, USERS[uid])
        self.reply(401 if not uid else 404)
    def do_POST(self):
        uid = self.who(); d = self.body()
        if self.path.startswith("/api/admin/users/") and self.path.endswith("/role"):
            if not self.need_admin(uid): return
            t = self.path.split("/")[4]
            if t in USERS: USERS[t]["role"] = d.get("role", "user"); return self.reply(200, USERS[t])
        self.reply(404)
    do_PUT = do_PATCH
http.server.ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
